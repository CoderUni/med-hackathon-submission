#!/usr/bin/env python3
"""Offline data-cleaning, 70/15/15 chronological evaluation, and CUDA GPU XGBoost training.

Trains and scientifically evaluates three compact regression models on a unified 15-feature schema:
  - Model 0  (checkin_to_verify, 40 -> 70):   ALL pathways (compounded + uncompounded, 1..180 min)
  - Model 1B (checkin_to_compound, 40 -> 63): ALL pathways (IN_HOUSE + EXTERNAL/BOTH, 1..120 min)
  - Model 2  (compound_to_verify, 63 -> 70):  ALL pathways (IN_HOUSE + EXTERNAL/BOTH, 1..120 min)

Exports:
  - backend/models/model_checkin_to_verify.json
  - backend/models/model_checkin_to_compound.json
  - backend/models/model_compound_to_verify.json
  - backend/models/feature_metadata.json (v2.0.0)
  - backend/models/drug_catalog.json
  - backend/ml/eval_outputs/EVALUATION_SUMMARY.md
  - backend/ml/eval_outputs/evaluation_report.json
"""

from __future__ import annotations

import argparse
import itertools
import json
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import pandas as pd
import xgboost as xgb
from sklearn.metrics import (
    mean_absolute_error,
    median_absolute_error,
    r2_score,
    root_mean_squared_error,
)

# Ensure backend/ is importable regardless of current working directory
SCRIPT_DIR = Path(__file__).resolve().parent
BACKEND_DIR = SCRIPT_DIR.parent
REPO_ROOT = BACKEND_DIR.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from ml.features import (  # noqa: E402
    DEFAULT_CLIP_RANGE,
    SHANGHAI_TZ,
    STAGE_CLIP_RANGES,
    UNIFIED_FEATURES,
    extract_drug_features,
    extract_time_features,
)

DEFAULT_DATASET_PATH = Path("backend") / "data" / "hospital_dataset.xls"
FALLBACK_DATASET_FILENAMES = (
    "hospital_dataset.xls",
    "日间化疗操作时间节点(2).xls",
    "日间化疗操作时间节点.xls",
)
SMOOTHING_M = 20.0
MAX_FINAL_TREES = 350
MAX_TREES_BY_DEPTH: Dict[int, int] = {
    4: 350,
    5: 280,
    6: 190,
}
MIN_FINAL_TREES = 50
TARGET_MIN_MINS = 1.0
TARGET_MAX_MINS_STAGE = 120.0
TARGET_MAX_MINS_E2E = 180.0
METADATA_VERSION = "2.0.0"
BENCHMARK_WARMUP_RUNS = 50
BENCHMARK_TIMED_RUNS = 1000
RECENCY_HALF_LIFE_DAYS = 90.0


def resolve_input_path(raw_input: str) -> Path:
    """Resolve dataset path, checking explicit path, backend/data/, and repo root."""
    candidate = Path(raw_input)
    if candidate.is_file():
        return candidate

    fallbacks: List[Path] = [REPO_ROOT / raw_input]
    for name in FALLBACK_DATASET_FILENAMES:
        fallbacks.append(BACKEND_DIR / "data" / name)
        fallbacks.append(REPO_ROOT / name)

    for path in fallbacks:
        if path.is_file():
            return path

    data_dir = BACKEND_DIR / "data"
    if data_dir.is_dir():
        xls_files = sorted(data_dir.glob("*.xls")) + sorted(data_dir.glob("*.xlsx"))
        if len(xls_files) == 1:
            return xls_files[0]

    searched = ", ".join(str(p) for p in [candidate, *fallbacks])
    raise FileNotFoundError(
        f"Dataset file not found. Searched: {searched}. "
        f"Place 'hospital_dataset.xls' in backend/data/ or pass --data <path>."
    )


def resolve_repo_path(raw_path: str) -> Path:
    """Resolve relative output paths consistently whether run from repo root or backend/."""
    path = Path(raw_path)
    if path.is_absolute():
        return path
    if (REPO_ROOT / "backend").is_dir() and str(path).startswith("backend"):
        return REPO_ROOT / path
    return Path.cwd() / path


def detect_training_device(requested_device: str) -> str:
    """Detect CUDA support for XGBoost hist when requested_device == 'auto'."""
    if requested_device == "cpu":
        print("[device] Using CPU as explicitly requested (--device cpu).")
        return "cpu"

    if requested_device in ("auto", "cuda"):
        try:
            probe_x = np.arange(16, dtype=np.float32).reshape(8, 2)
            probe_y = np.linspace(1.0, 8.0, 8, dtype=np.float32)
            probe_model = xgb.XGBRegressor(
                n_estimators=1,
                max_depth=2,
                tree_method="hist",
                device="cuda",
                objective="reg:absoluteerror",
            )
            probe_model.fit(probe_x, probe_y, verbose=False)
            print("[device] CUDA GPU probe succeeded -> using device='cuda'.")
            return "cuda"
        except Exception as exc:
            if requested_device == "cuda":
                raise RuntimeError(
                    f"Explicitly requested --device cuda, but CUDA probe failed: {exc}"
                ) from exc
            print(
                f"[device] CUDA probe failed ({exc}); falling back gracefully to device='cpu'."
            )
            return "cpu"

    raise ValueError(f"Unsupported device option: {requested_device}")


def _to_epoch_seconds(series: pd.Series) -> np.ndarray:
    """Convert a pandas datetime64 Series (without NaT) to int64 epoch seconds."""
    return (
        pd.to_datetime(series)
        .astype("datetime64[s]")
        .astype(np.int64)
        .to_numpy(dtype=np.int64)
    )


def load_and_aggregate_visits(input_path: Path) -> Tuple[pd.DataFrame, Dict[str, Any]]:
    """Load sheet '明细', clean rows, and aggregate to prescription-visit level."""
    print(f"\n=== 1. Loading & Cleaning Dataset: {input_path} ===")
    df = pd.read_excel(input_path, sheet_name="明细")
    df.columns = [str(col).strip() for col in df.columns]
    raw_rows = len(df)
    print(f"[funnel] Raw rows loaded from sheet '明细': {raw_rows:,}")

    required_cols = {"处方号", "用药日期", "药品", "报道时间", "配置时间", "复核时间"}
    missing_cols = required_cols - set(df.columns)
    if missing_cols:
        raise ValueError(
            f"Missing required columns in sheet '明细': {sorted(missing_cols)}. "
            f"Found columns: {list(df.columns)}"
        )

    df = df.drop_duplicates().copy()
    after_dedup = len(df)
    print(
        f"[funnel] After drop_duplicates(): {after_dedup:,} "
        f"(dropped {raw_rows - after_dedup:,} exact duplicates)"
    )

    presc_str = df["处方号"].map(lambda v: str(v).strip() if pd.notna(v) else None)
    df["处方号"] = presc_str.where(presc_str.notna() & (presc_str != ""), None)

    df["medication_date"] = pd.to_datetime(df["用药日期"], errors="coerce").dt.date
    df["checkin_time"] = pd.to_datetime(df["报道时间"], errors="coerce")
    df["compounding_time"] = pd.to_datetime(df["配置时间"], errors="coerce")
    df["verification_time"] = pd.to_datetime(df["复核时间"], errors="coerce")

    df = df.dropna(subset=["处方号", "checkin_time"]).copy()
    after_null_drop = len(df)
    print(
        f"[funnel] After dropping null 处方号 or 报道时间: {after_null_drop:,} "
        f"(dropped {after_dedup - after_null_drop:,} rows)"
    )

    # Strictly restrict compounded verification_time to rows where compounding_time is non-null
    df["comp_verify_time"] = df["verification_time"].where(df["compounding_time"].notna())

    null_med_dates = int(df["medication_date"].isna().sum())
    if null_med_dates:
        print(
            f"[funnel] Note: {null_med_dates:,} rows have null 用药日期; retaining in group key."
        )

    grouped = df.groupby(
        ["处方号", "medication_date", "checkin_time"], dropna=False, sort=False
    )

    agg_df = grouped.agg(
        compounding_time=("compounding_time", "min"),
        verification_time=("comp_verify_time", "max"),
        all_verify_max=("verification_time", "max"),
        drug_names=(
            "药品",
            lambda s: [str(x).strip() for x in s if pd.notna(x) and str(x).strip()],
        ),
    ).reset_index()

    agg_df = agg_df.rename(columns={"处方号": "prescription_no"})
    total_visits = len(agg_df)
    print(
        f"[funnel] Aggregated prescription-visits by (处方号, 用药日期, 报道时间): {total_visits:,}"
    )

    drug_records = [extract_drug_features(names) for names in agg_df["drug_names"]]
    drug_feat_df = pd.DataFrame(drug_records)
    visits = pd.concat([agg_df.drop(columns=["drug_names"]), drug_feat_df], axis=1)

    in_house_count = int((visits["has_ext"] == 0).sum())
    ext_count = int((visits["has_ext"] == 1).sum())
    print(
        f"[funnel] Visit pathway breakdown: IN_HOUSE={in_house_count:,}, "
        f"EXTERNAL/BOTH={ext_count:,}"
    )

    funnel = {
        "dataset_file": input_path.name,
        "raw_rows": raw_rows,
        "after_drop_duplicates": after_dedup,
        "exact_duplicates_dropped": raw_rows - after_dedup,
        "after_drop_null_key": after_null_drop,
        "aggregated_visits": total_visits,
        "in_house_visits": in_house_count,
        "external_or_both_visits": ext_count,
    }
    return visits, funnel


def compute_historical_queue_features(
    visits: pd.DataFrame,
    query_indices: np.ndarray,
    query_times: pd.Series,
) -> pd.DataFrame:
    """Compute exact historical queue features at query_times using np.searchsorted.

    Uses ALL valid compounded orders across all pathways where checkin_dt <= t < compound_min
    for pivas_waiting_queue (matching live PostgreSQL COUNT(*) WHERE progress_id = 40),
    and excludes self (query_indices) from all queue counts.
    """
    n_visits = len(visits)
    checkin_sec = _to_epoch_seconds(visits["checkin_time"])

    has_comp = visits["compounding_time"].notna().to_numpy()
    has_ver = visits["verification_time"].notna().to_numpy()

    comp_sec = np.full(n_visits, -1, dtype=np.int64)
    if has_comp.any():
        comp_sec[has_comp] = _to_epoch_seconds(visits.loc[has_comp, "compounding_time"])

    ver_sec = np.full(n_visits, -1, dtype=np.int64)
    if has_ver.any():
        ver_sec[has_ver] = _to_epoch_seconds(visits.loc[has_ver, "verification_time"])

    checkin_dates = visits["checkin_time"].dt.date.to_numpy()
    comp_dates = np.full(n_visits, None, dtype=object)
    if has_comp.any():
        comp_dates[has_comp] = visits.loc[has_comp, "compounding_time"].dt.date.to_numpy()
    ver_dates = np.full(n_visits, None, dtype=object)
    if has_ver.any():
        ver_dates[has_ver] = visits.loc[has_ver, "verification_time"].dt.date.to_numpy()

    # ALL pathways valid compounded orders waiting between check-in and compounding start
    valid_wait_mask = (
        has_comp
        & (comp_sec > checkin_sec)
        & (comp_dates == checkin_dates)
    )
    wait_starts = np.sort(checkin_sec[valid_wait_mask])
    wait_ends = np.sort(comp_sec[valid_wait_mask])

    valid_comp_mask = (
        has_comp
        & has_ver
        & (ver_sec > comp_sec)
        & (ver_dates == comp_dates)
    )
    comp_starts = np.sort(comp_sec[valid_comp_mask])
    comp_ends = np.sort(ver_sec[valid_comp_mask])

    all_checkins_sorted = np.sort(checkin_sec)
    q_sec = _to_epoch_seconds(query_times)

    waiting_incl = (
        np.searchsorted(wait_starts, q_sec, side="right")
        - np.searchsorted(wait_ends, q_sec, side="right")
    )
    self_in_waiting = (
        valid_wait_mask[query_indices]
        & (checkin_sec[query_indices] <= q_sec)
        & (q_sec < comp_sec[query_indices])
    )
    pivas_waiting_queue = np.maximum(0, waiting_incl - self_in_waiting.astype(np.int64))

    comp_incl = (
        np.searchsorted(comp_starts, q_sec, side="right")
        - np.searchsorted(comp_ends, q_sec, side="right")
    )
    self_in_comp = (
        valid_comp_mask[query_indices]
        & (comp_sec[query_indices] <= q_sec)
        & (q_sec < ver_sec[query_indices])
    )
    pivas_compounding_queue = np.maximum(0, comp_incl - self_in_comp.astype(np.int64))

    active_queue_depth = pivas_waiting_queue + pivas_compounding_queue

    window_start = q_sec - 15 * 60
    recent_incl = (
        np.searchsorted(all_checkins_sorted, q_sec, side="right")
        - np.searchsorted(all_checkins_sorted, window_start, side="left")
    )
    self_in_recent = (
        (checkin_sec[query_indices] >= window_start)
        & (checkin_sec[query_indices] <= q_sec)
    )
    recent_15m_checkins = np.maximum(0, recent_incl - self_in_recent.astype(np.int64))

    return pd.DataFrame(
        {
            "pivas_waiting_queue": pivas_waiting_queue.astype(np.float32),
            "pivas_compounding_queue": pivas_compounding_queue.astype(np.float32),
            "active_queue_depth": active_queue_depth.astype(np.float32),
            "recent_15m_checkins": recent_15m_checkins.astype(np.float32),
        },
        index=query_indices,
    )


def _attach_time_features(df: pd.DataFrame, time_col: str) -> pd.DataFrame:
    """Compute time features via shared features.extract_time_features."""
    records = [
        extract_time_features(ts.to_pydatetime(), med_date)
        for ts, med_date in zip(df[time_col], df["medication_date"])
    ]
    time_df = pd.DataFrame(records, index=df.index)
    return pd.concat([df, time_df], axis=1)


def build_datasets(
    visits: pd.DataFrame, funnel: Dict[str, Any]
) -> Tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame, Dict[str, Any]]:
    """Apply strict exclusion funnels and build Model 0, Model 1B, and Model 2 datasets."""
    print("\n=== 2. Building Model 0 Dataset (checkin_to_verify, 40 -> 70, ALL Pathways) ===")
    d0 = visits.copy()
    print(f"[Model 0] Starting visits (ALL pathways): {len(d0):,}")

    d0 = d0[d0["all_verify_max"].notna()].copy()
    m0_has_ver = len(d0)
    print(f"[Model 0] Drop missing all_verify_max (复核时间): {m0_has_ver:,}")

    d0 = d0[
        (d0["all_verify_max"] > d0["checkin_time"])
        & (d0["all_verify_max"].dt.date == d0["checkin_time"].dt.date)
    ].copy()
    m0_same_day = len(d0)
    print(
        f"[Model 0] Keep positive same-day (all_verify_max > checkin, same date): {m0_same_day:,}"
    )

    d0["target_mins"] = (
        (d0["all_verify_max"] - d0["checkin_time"]).dt.total_seconds() / 60.0
    )
    d0 = d0[
        (d0["target_mins"] >= TARGET_MIN_MINS) & (d0["target_mins"] <= TARGET_MAX_MINS_E2E)
    ].copy()
    m0_clean = len(d0)
    print(
        f"[Model 0] Keep {TARGET_MIN_MINS:.1f} <= target_mins <= {TARGET_MAX_MINS_E2E:.1f}: "
        f"{m0_clean:,} (median={d0['target_mins'].median():.2f}m, mean={d0['target_mins'].mean():.2f}m)"
    )

    q0 = compute_historical_queue_features(
        visits=visits,
        query_indices=d0.index.to_numpy(),
        query_times=d0["checkin_time"],
    )
    d0 = pd.concat([d0, q0], axis=1)
    d0 = _attach_time_features(d0, "checkin_time")
    d0 = d0.sort_values(["checkin_time", "prescription_no"], kind="mergesort").reset_index(
        drop=True
    )

    print("\n=== 3. Building Model 1B Dataset (checkin_to_compound, 40 -> 63, ALL Pathways) ===")
    d1 = visits.copy()
    print(f"[Model 1B] Starting visits (ALL pathways): {len(d1):,}")

    d1 = d1[d1["compounding_time"].notna()].copy()
    m1_has_comp = len(d1)
    print(f"[Model 1B] Drop missing compounding_time: {m1_has_comp:,}")

    d1 = d1[
        (d1["compounding_time"] > d1["checkin_time"])
        & (d1["compounding_time"].dt.date == d1["checkin_time"].dt.date)
    ].copy()
    m1_same_day = len(d1)
    print(
        f"[Model 1B] Keep positive same-day (compounding > checkin, same date): {m1_same_day:,}"
    )

    d1["target_mins"] = (
        (d1["compounding_time"] - d1["checkin_time"]).dt.total_seconds() / 60.0
    )
    d1 = d1[
        (d1["target_mins"] >= TARGET_MIN_MINS) & (d1["target_mins"] <= TARGET_MAX_MINS_STAGE)
    ].copy()
    m1_clean = len(d1)
    print(
        f"[Model 1B] Keep {TARGET_MIN_MINS:.1f} <= target_mins <= {TARGET_MAX_MINS_STAGE:.1f}: "
        f"{m1_clean:,} (median={d1['target_mins'].median():.2f}m, mean={d1['target_mins'].mean():.2f}m)"
    )

    q1 = compute_historical_queue_features(
        visits=visits,
        query_indices=d1.index.to_numpy(),
        query_times=d1["checkin_time"],
    )
    d1 = pd.concat([d1, q1], axis=1)
    d1 = _attach_time_features(d1, "checkin_time")
    d1 = d1.sort_values(["checkin_time", "prescription_no"], kind="mergesort").reset_index(
        drop=True
    )

    print("\n=== 4. Building Model 2 Dataset (compound_to_verify, 63 -> 70, ALL Pathways) ===")
    d2 = visits.copy()
    print(f"[Model 2] Starting visits (ALL pathways): {len(d2):,}")

    d2 = d2[d2["compounding_time"].notna() & d2["verification_time"].notna()].copy()
    m2_has_ts = len(d2)
    print(f"[Model 2] Drop missing compounding_time or verification_time: {m2_has_ts:,}")

    d2 = d2[
        (d2["verification_time"] > d2["compounding_time"])
        & (d2["verification_time"].dt.date == d2["compounding_time"].dt.date)
    ].copy()
    m2_same_day = len(d2)
    print(
        f"[Model 2] Keep positive same-day (verification > compounding, same date): {m2_same_day:,}"
    )

    d2["target_mins"] = (
        (d2["verification_time"] - d2["compounding_time"]).dt.total_seconds() / 60.0
    )
    d2 = d2[
        (d2["target_mins"] >= TARGET_MIN_MINS) & (d2["target_mins"] <= TARGET_MAX_MINS_STAGE)
    ].copy()
    m2_clean = len(d2)
    print(
        f"[Model 2] Keep {TARGET_MIN_MINS:.1f} <= target_mins <= {TARGET_MAX_MINS_STAGE:.1f}: "
        f"{m2_clean:,} (median={d2['target_mins'].median():.2f}m, mean={d2['target_mins'].mean():.2f}m)"
    )

    q2 = compute_historical_queue_features(
        visits=visits,
        query_indices=d2.index.to_numpy(),
        query_times=d2["compounding_time"],
    )
    d2 = pd.concat([d2, q2], axis=1)
    d2 = _attach_time_features(d2, "compounding_time")
    d2 = d2.sort_values(
        ["compounding_time", "prescription_no"], kind="mergesort"
    ).reset_index(drop=True)

    funnel_out = {
        **funnel,
        "checkin_to_verify": {
            "all_visits": len(visits),
            "with_verification_time": m0_has_ver,
            "positive_same_day": m0_same_day,
            "clean_rows": m0_clean,
            "target_range_mins": [TARGET_MIN_MINS, TARGET_MAX_MINS_E2E],
            "target_median_mins": round(float(d0["target_mins"].median()), 2),
            "target_mean_mins": round(float(d0["target_mins"].mean()), 2),
        },
        "checkin_to_compound": {
            "all_visits": len(visits),
            "with_compounding_time": m1_has_comp,
            "positive_same_day": m1_same_day,
            "clean_rows": m1_clean,
            "target_range_mins": [TARGET_MIN_MINS, TARGET_MAX_MINS_STAGE],
            "target_median_mins": round(float(d1["target_mins"].median()), 2),
            "target_mean_mins": round(float(d1["target_mins"].mean()), 2),
        },
        "compound_to_verify": {
            "all_visits": len(visits),
            "with_compounding_and_verification": m2_has_ts,
            "positive_same_day": m2_same_day,
            "clean_rows": m2_clean,
            "target_range_mins": [TARGET_MIN_MINS, TARGET_MAX_MINS_STAGE],
            "target_median_mins": round(float(d2["target_mins"].median()), 2),
            "target_mean_mins": round(float(d2["target_mins"].mean()), 2),
        },
    }

    return d0, d1, d2, funnel_out


def fit_smoothed_target_encoding(
    primary_drugs: pd.Series,
    targets: pd.Series,
    smoothing_m: float = SMOOTHING_M,
) -> Tuple[Dict[str, float], float]:
    """Compute leak-free smoothed target encoding TE(d) = (n_d*mean_d + m*global_mean)/(n_d + m)."""
    global_mean = float(targets.mean())
    stats = (
        pd.DataFrame({"drug": primary_drugs, "y": targets})
        .groupby("drug")["y"]
        .agg(["count", "mean"])
    )
    te_series = (stats["count"] * stats["mean"] + smoothing_m * global_mean) / (
        stats["count"] + smoothing_m
    )
    te_map = {str(drug): float(val) for drug, val in te_series.items()}
    return te_map, global_mean


def compute_scientific_metrics(
    y_true: np.ndarray, y_pred: np.ndarray
) -> Dict[str, float]:
    """Compute regression, clinical tolerance, and 1.5x alert calibration metrics."""
    y_true_arr = np.asarray(y_true, dtype=np.float64)
    y_pred_arr = np.asarray(y_pred, dtype=np.float64)
    abs_err = np.abs(y_true_arr - y_pred_arr)
    return {
        "mae": round(float(mean_absolute_error(y_true_arr, y_pred_arr)), 3),
        "medae": round(float(median_absolute_error(y_true_arr, y_pred_arr)), 3),
        "rmse": round(float(root_mean_squared_error(y_true_arr, y_pred_arr)), 3),
        "r2": round(float(r2_score(y_true_arr, y_pred_arr)), 4),
        "within_5m_pct": round(float(np.mean(abs_err <= 5.0) * 100.0), 2),
        "within_10m_pct": round(float(np.mean(abs_err <= 10.0) * 100.0), 2),
        "within_15m_pct": round(float(np.mean(abs_err <= 15.0) * 100.0), 2),
        "exceed_1_5x_pct": round(
            float(np.mean(y_true_arr > y_pred_arr * 1.5) * 100.0), 2
        ),
    }


def _compute_exponential_recency_weights(
    timestamps: pd.Series, half_life_days: float = RECENCY_HALF_LIFE_DAYS
) -> np.ndarray:
    """Compute exponential decay sample weights with the specified half-life in days."""
    max_ts = timestamps.max()
    age_days = np.maximum(
        0.0, (max_ts - timestamps).dt.total_seconds().to_numpy(dtype=np.float64) / 86400.0
    )
    weights = np.power(0.5, age_days / half_life_days)
    return weights.astype(np.float32)


def _compute_bias_and_drift_metrics(
    y_true: np.ndarray, y_pred: np.ndarray
) -> Dict[str, float]:
    """Compute MAE, MedAE, Mean/Median Bias (pred - y), and ±5m/±10m clinical tolerances."""
    y_true_arr = np.asarray(y_true, dtype=np.float64)
    y_pred_arr = np.asarray(y_pred, dtype=np.float64)
    err = y_pred_arr - y_true_arr
    abs_err = np.abs(err)
    return {
        "mae": round(float(mean_absolute_error(y_true_arr, y_pred_arr)), 3),
        "medae": round(float(median_absolute_error(y_true_arr, y_pred_arr)), 3),
        "mean_bias": round(float(np.mean(err)), 3),
        "median_bias": round(float(np.median(err)), 3),
        "within_5m_pct": round(float(np.mean(abs_err <= 5.0) * 100.0), 2),
        "within_10m_pct": round(float(np.mean(abs_err <= 10.0) * 100.0), 2),
    }


def _run_drift_mitigation_benchmark(
    stage_name: str,
    train_df: pd.DataFrame,
    val_df: pd.DataFrame,
    test_df: pd.DataFrame,
    X_train: np.ndarray,
    y_train: np.ndarray,
    X_test: np.ndarray,
    y_test: np.ndarray,
    unweighted_test_preds: np.ndarray,
    time_col: str,
    feature_names: List[str],
    best_entry: Dict[str, Any],
    clip_range: Tuple[float, float],
    device: str,
) -> Dict[str, Any]:
    """Evaluate Unweighted (70%), Recency-Weighted (70%, 90d), and Periodic Retrain (85%, 90d) on untouched Test."""
    clip_low, clip_high = clip_range
    n_trees = int(best_entry["optimal_trees"])

    common_params = {
        "objective": "reg:absoluteerror",
        "eval_metric": "mae",
        "tree_method": "hist",
        "device": device,
        "max_depth": best_entry["max_depth"],
        "min_child_weight": best_entry["min_child_weight"],
        "learning_rate": best_entry["learning_rate"],
        "subsample": 0.8,
        "colsample_bytree": 0.8,
        "reg_alpha": 1.0,
        "reg_lambda": 5.0,
        "n_estimators": n_trees,
        "random_state": 42,
    }

    # 1. Unweighted XGBoost (70% Train)
    m_unweighted = _compute_bias_and_drift_metrics(y_test, unweighted_test_preds)

    # 2. Recency-Weighted XGBoost (70% Train, 90-day half-life)
    w_train = _compute_exponential_recency_weights(
        train_df[time_col], half_life_days=RECENCY_HALF_LIFE_DAYS
    )
    rw_model = xgb.XGBRegressor(**common_params)
    rw_model.fit(X_train, y_train, sample_weight=w_train, verbose=False)
    rw_preds = np.clip(_predict_booster_cpu(rw_model, X_test), clip_low, clip_high)
    m_recency_70 = _compute_bias_and_drift_metrics(y_test, rw_preds)

    # 3. Simulated Periodic Retraining (Train+Val 85% with 90-day half-life, no Test leakage)
    trainval_df = pd.concat([train_df, val_df], axis=0).copy()
    tv_te_map, tv_global_mean = fit_smoothed_target_encoding(
        trainval_df["primary_drug"], trainval_df["target_mins"], smoothing_m=SMOOTHING_M
    )
    trainval_df["primary_drug_te"] = (
        trainval_df["primary_drug"].map(tv_te_map).fillna(tv_global_mean)
    )
    test_tv_df = test_df.copy()
    test_tv_df["primary_drug_te"] = (
        test_tv_df["primary_drug"].map(tv_te_map).fillna(tv_global_mean)
    )

    X_tv = trainval_df[feature_names].to_numpy(dtype=np.float32)
    y_tv = trainval_df["target_mins"].to_numpy(dtype=np.float32)
    X_test_tv = test_tv_df[feature_names].to_numpy(dtype=np.float32)
    w_tv = _compute_exponential_recency_weights(
        trainval_df[time_col], half_life_days=RECENCY_HALF_LIFE_DAYS
    )

    retrain_model = xgb.XGBRegressor(**common_params)
    retrain_model.fit(X_tv, y_tv, sample_weight=w_tv, verbose=False)
    retrain_preds = np.clip(
        _predict_booster_cpu(retrain_model, X_test_tv), clip_low, clip_high
    )
    m_retrain_85 = _compute_bias_and_drift_metrics(y_test, retrain_preds)

    print(
        f"[{stage_name}] Drift Mitigation on Untouched Test (15%, n={len(y_test):,}):\n"
        f"  1) Unweighted (70% Train):          MAE={m_unweighted['mae']:.3f}m, MedAE={m_unweighted['medae']:.3f}m, "
        f"Bias={m_unweighted['mean_bias']:+.3f}m (med {m_unweighted['median_bias']:+.3f}m), ±5m={m_unweighted['within_5m_pct']:.1f}%\n"
        f"  2) Recency-Weighted (70%, 90d HL):  MAE={m_recency_70['mae']:.3f}m, MedAE={m_recency_70['medae']:.3f}m, "
        f"Bias={m_recency_70['mean_bias']:+.3f}m (med {m_recency_70['median_bias']:+.3f}m), ±5m={m_recency_70['within_5m_pct']:.1f}%\n"
        f"  3) Periodic Retrain (85%, 90d HL):  MAE={m_retrain_85['mae']:.3f}m, MedAE={m_retrain_85['medae']:.3f}m, "
        f"Bias={m_retrain_85['mean_bias']:+.3f}m (med {m_retrain_85['median_bias']:+.3f}m), ±5m={m_retrain_85['within_5m_pct']:.1f}%"
    )

    return {
        "half_life_days": RECENCY_HALF_LIFE_DAYS,
        "test_rows": int(len(y_test)),
        "unweighted_train_70": m_unweighted,
        "recency_weighted_train_70": m_recency_70,
        "periodic_retrain_85": m_retrain_85,
    }


def _relative_mae_improvement(baseline_mae: float, model_mae: float) -> float:
    if baseline_mae <= 0:
        return 0.0
    return round(((baseline_mae - model_mae) / baseline_mae) * 100.0, 2)


def _split_date_summary(
    df: pd.DataFrame, time_col: str, total_rows: int
) -> Dict[str, Any]:
    start_dt = df[time_col].iloc[0]
    end_dt = df[time_col].iloc[-1]
    return {
        "rows": int(len(df)),
        "pct": round(len(df) / total_rows * 100.0, 2),
        "start_date": start_dt.strftime("%Y-%m-%d"),
        "end_date": end_dt.strftime("%Y-%m-%d"),
    }


def _predict_booster_cpu(
    model: xgb.XGBRegressor,
    X: np.ndarray,
    iteration_limit: Optional[int] = None,
) -> np.ndarray:
    """Predict on CPU numpy array cleanly without CUDA/CPU mismatch warnings."""
    booster = model.get_booster()
    dmat = xgb.DMatrix(X)
    if iteration_limit is not None:
        return booster.predict(dmat, iteration_range=(0, iteration_limit))
    return booster.predict(dmat)


def extract_top_gain_features(
    booster: xgb.Booster,
    feature_names: List[str],
    top_k: int = 6,
) -> List[Dict[str, Any]]:
    """Extract top-K features by gain importance, normalized to % summing to 100%."""
    booster.feature_names = feature_names
    raw_scores = booster.get_score(importance_type="gain")
    score_map: Dict[str, float] = {name: 0.0 for name in feature_names}
    for key, val in raw_scores.items():
        if key in score_map:
            score_map[key] = float(val)
        elif key.startswith("f") and key[1:].isdigit():
            idx = int(key[1:])
            if 0 <= idx < len(feature_names):
                score_map[feature_names[idx]] = float(val)

    total_gain = sum(score_map.values())
    ranked = sorted(score_map.items(), key=lambda kv: kv[1], reverse=True)
    results: List[Dict[str, Any]] = []
    for rank, (feat, raw_gain) in enumerate(ranked[:top_k], start=1):
        gain_pct = (raw_gain / total_gain * 100.0) if total_gain > 0 else 0.0
        results.append(
            {
                "rank": rank,
                "feature": feat,
                "gain_pct": round(gain_pct, 2),
                "raw_gain": round(raw_gain, 4),
            }
        )
    return results


def benchmark_cpu_inference(
    model_path: Path,
    n_features: int,
    max_depth: int,
    warmup_runs: int = BENCHMARK_WARMUP_RUNS,
    timed_runs: int = BENCHMARK_TIMED_RUNS,
) -> Dict[str, Any]:
    """Benchmark single-row CPU inference latency (Mean/P50/P95/P99 & throughput)."""
    booster = xgb.Booster()
    booster.load_model(str(model_path))
    booster.set_param({"device": "cpu", "nthread": 1})

    sample = np.zeros((1, n_features), dtype=np.float32)
    for _ in range(warmup_runs):
        booster.inplace_predict(sample)

    latencies_ms = np.empty(timed_runs, dtype=np.float64)
    for idx in range(timed_runs):
        t0 = time.perf_counter()
        booster.inplace_predict(sample)
        latencies_ms[idx] = (time.perf_counter() - t0) * 1000.0

    mean_ms = float(np.mean(latencies_ms))
    p50_ms = float(np.percentile(latencies_ms, 50))
    p95_ms = float(np.percentile(latencies_ms, 95))
    p99_ms = float(np.percentile(latencies_ms, 99))
    throughput = (1000.0 / mean_ms) if mean_ms > 0 else 0.0
    model_size_kb = round(model_path.stat().st_size / 1024.0, 2)
    num_trees = int(booster.num_boosted_rounds())

    return {
        "warmup_runs": warmup_runs,
        "timed_runs": timed_runs,
        "mean_ms": round(mean_ms, 4),
        "p50_ms": round(p50_ms, 4),
        "p95_ms": round(p95_ms, 4),
        "p99_ms": round(p99_ms, 4),
        "throughput_preds_per_sec": round(throughput, 1),
        "model_size_kb": model_size_kb,
        "num_trees": num_trees,
        "max_depth": int(max_depth),
    }


def train_evaluate_and_export_model(
    stage_name: str,
    df: pd.DataFrame,
    time_col: str,
    feature_names: List[str],
    output_path: Path,
    clip_range: Tuple[float, float],
    device: str,
) -> Dict[str, Any]:
    """Run strict 70/15/15 chronological evaluation, refit on 100%, and export JSON."""
    n_total = len(df)
    clip_low, clip_high = clip_range
    print(
        f"\n=== Training & 70/15/15 Evaluation: {stage_name} "
        f"({n_total:,} clean rows, {len(feature_names)} features, clip=[{clip_low:.1f}, {clip_high:.1f}]) ==="
    )
    if n_total < 200:
        raise RuntimeError(f"Too few clean rows ({n_total}) to evaluate {stage_name}.")

    # Strict chronological 70 / 15 / 15 split without shuffling
    train_end = int(n_total * 0.70)
    val_end = int(n_total * 0.85)
    train_df = df.iloc[:train_end].copy()
    val_df = df.iloc[train_end:val_end].copy()
    test_df = df.iloc[val_end:].copy()

    splits_info = {
        "train": _split_date_summary(train_df, time_col, n_total),
        "val": _split_date_summary(val_df, time_col, n_total),
        "test": _split_date_summary(test_df, time_col, n_total),
    }
    print(
        f"[{stage_name}] Chronological 70/15/15 split:\n"
        f"  Train (70%): {splits_info['train']['rows']:,} rows "
        f"({splits_info['train']['start_date']} -> {splits_info['train']['end_date']})\n"
        f"  Val   (15%): {splits_info['val']['rows']:,} rows "
        f"({splits_info['val']['start_date']} -> {splits_info['val']['end_date']})\n"
        f"  Test  (15%): {splits_info['test']['rows']:,} rows "
        f"({splits_info['test']['start_date']} -> {splits_info['test']['end_date']})"
    )

    # Leak-free smoothed target encoding fitted STRICTLY on 70% Train
    train_te_map, train_global_mean = fit_smoothed_target_encoding(
        train_df["primary_drug"], train_df["target_mins"], smoothing_m=SMOOTHING_M
    )
    for split_df in (train_df, val_df, test_df):
        split_df["primary_drug_te"] = (
            split_df["primary_drug"].map(train_te_map).fillna(train_global_mean)
        )

    X_train = train_df[feature_names].to_numpy(dtype=np.float32)
    y_train = train_df["target_mins"].to_numpy(dtype=np.float32)
    X_val = val_df[feature_names].to_numpy(dtype=np.float32)
    y_val = val_df["target_mins"].to_numpy(dtype=np.float32)
    X_test = test_df[feature_names].to_numpy(dtype=np.float32)
    y_test = test_df["target_mins"].to_numpy(dtype=np.float32)

    # Baseline 1: Global Median Baseline (fit strictly on 70% Train)
    train_global_median = float(np.median(y_train))
    global_val_preds = np.clip(
        np.full_like(y_val, train_global_median, dtype=np.float64), clip_low, clip_high
    )
    global_test_preds = np.clip(
        np.full_like(y_test, train_global_median, dtype=np.float64), clip_low, clip_high
    )
    global_val_metrics = compute_scientific_metrics(y_val, global_val_preds)
    global_test_metrics = compute_scientific_metrics(y_test, global_test_preds)

    # Baseline 2: Hour-of-Day Median Baseline (fit strictly on 70% Train)
    train_hours = np.floor(train_df["hour_of_day"].to_numpy()).astype(int)
    hour_medians: Dict[int, float] = (
        pd.DataFrame({"hour": train_hours, "y": y_train})
        .groupby("hour")["y"]
        .median()
        .to_dict()
    )
    val_hours = np.floor(val_df["hour_of_day"].to_numpy()).astype(int)
    test_hours = np.floor(test_df["hour_of_day"].to_numpy()).astype(int)
    hour_val_preds = np.clip(
        np.array([hour_medians.get(int(h), train_global_median) for h in val_hours]),
        clip_low,
        clip_high,
    )
    hour_test_preds = np.clip(
        np.array([hour_medians.get(int(h), train_global_median) for h in test_hours]),
        clip_low,
        clip_high,
    )
    hour_val_metrics = compute_scientific_metrics(y_val, hour_val_preds)
    hour_test_metrics = compute_scientific_metrics(y_test, hour_test_preds)

    print(
        f"[{stage_name}] Test Baselines:\n"
        f"  Global Median ({train_global_median:.2f}m): "
        f"MAE={global_test_metrics['mae']:.3f}m, MedAE={global_test_metrics['medae']:.3f}m, "
        f"RMSE={global_test_metrics['rmse']:.3f}m, R2={global_test_metrics['r2']:.4f}\n"
        f"  Hour-of-Day Median: "
        f"MAE={hour_test_metrics['mae']:.3f}m, MedAE={hour_test_metrics['medae']:.3f}m, "
        f"RMSE={hour_test_metrics['rmse']:.3f}m, R2={hour_test_metrics['r2']:.4f}"
    )

    # Compact hyperparameter grid search strictly on Train (70%) -> Validation (15%)
    param_grid = list(
        itertools.product(
            [4, 5, 6],      # max_depth <= 6
            [5, 15],        # min_child_weight
            [0.03, 0.05],   # learning_rate
        )
    )

    best_entry: Optional[Dict[str, Any]] = None
    best_eval_model: Optional[xgb.XGBRegressor] = None

    for max_depth, min_child_weight, learning_rate in param_grid:
        depth_max_trees = MAX_TREES_BY_DEPTH.get(max_depth, MAX_FINAL_TREES)
        model = xgb.XGBRegressor(
            objective="reg:absoluteerror",
            eval_metric="mae",
            tree_method="hist",
            device=device,
            max_depth=max_depth,
            min_child_weight=min_child_weight,
            learning_rate=learning_rate,
            subsample=0.8,
            colsample_bytree=0.8,
            reg_alpha=1.0,
            reg_lambda=5.0,
            n_estimators=depth_max_trees,
            early_stopping_rounds=30,
            random_state=42,
        )
        model.fit(
            X_train,
            y_train,
            eval_set=[(X_val, y_val)],
            verbose=False,
        )

        best_iter = getattr(model, "best_iteration", None)
        if best_iter is None:
            best_iter = depth_max_trees - 1
        optimal_trees = int(best_iter) + 1
        refit_trees = min(depth_max_trees, max(MIN_FINAL_TREES, optimal_trees))

        val_preds = np.clip(
            _predict_booster_cpu(model, X_val, iteration_limit=optimal_trees),
            clip_low,
            clip_high,
        )
        val_metrics = compute_scientific_metrics(y_val, val_preds)

        print(
            f"  grid(depth={max_depth}, mcw={min_child_weight:2d}, lr={learning_rate:.2f}) "
            f"-> best_iter={best_iter:3d} (trees={optimal_trees:3d}), "
            f"val_MAE={val_metrics['mae']:.3f}m, val_MedAE={val_metrics['medae']:.3f}m, "
            f"val_RMSE={val_metrics['rmse']:.3f}m, val_R2={val_metrics['r2']:.4f}"
        )

        if best_entry is None or val_metrics["mae"] < best_entry["val_metrics"]["mae"]:
            best_entry = {
                "max_depth": max_depth,
                "min_child_weight": min_child_weight,
                "learning_rate": learning_rate,
                "best_iteration": int(best_iter),
                "optimal_trees": optimal_trees,
                "n_estimators": refit_trees,
                "val_metrics": val_metrics,
            }
            best_eval_model = model

    assert best_entry is not None and best_eval_model is not None

    # Unbiased evaluation on completely untouched newest 15% Test set
    test_preds = np.clip(
        _predict_booster_cpu(
            best_eval_model, X_test, iteration_limit=best_entry["optimal_trees"]
        ),
        clip_low,
        clip_high,
    )
    val_metrics = best_entry["val_metrics"]
    test_metrics = compute_scientific_metrics(y_test, test_preds)

    imp_vs_global_val = _relative_mae_improvement(
        global_val_metrics["mae"], val_metrics["mae"]
    )
    imp_vs_hour_val = _relative_mae_improvement(
        hour_val_metrics["mae"], val_metrics["mae"]
    )
    imp_vs_global_test = _relative_mae_improvement(
        global_test_metrics["mae"], test_metrics["mae"]
    )
    imp_vs_hour_test = _relative_mae_improvement(
        hour_test_metrics["mae"], test_metrics["mae"]
    )

    print(
        f"[{stage_name}] Winner selected on Val: depth={best_entry['max_depth']}, "
        f"mcw={best_entry['min_child_weight']}, lr={best_entry['learning_rate']}, "
        f"optimal_trees={best_entry['optimal_trees']} (refit_trees={best_entry['n_estimators']})"
    )
    print(
        f"[{stage_name}] Validation (15%): "
        f"MAE={val_metrics['mae']:.3f}m, MedAE={val_metrics['medae']:.3f}m, "
        f"RMSE={val_metrics['rmse']:.3f}m, R2={val_metrics['r2']:.4f}, "
        f"±5m={val_metrics['within_5m_pct']:.1f}%, ±10m={val_metrics['within_10m_pct']:.1f}%, "
        f"±15m={val_metrics['within_15m_pct']:.1f}%, >1.5x={val_metrics['exceed_1_5x_pct']:.1f}%"
    )
    print(
        f"[{stage_name}] Untouched Test (15%): "
        f"MAE={test_metrics['mae']:.3f}m (vs Global {imp_vs_global_test:+.2f}%, "
        f"vs Hour-of-Day {imp_vs_hour_test:+.2f}%), "
        f"MedAE={test_metrics['medae']:.3f}m, RMSE={test_metrics['rmse']:.3f}m, "
        f"R2={test_metrics['r2']:.4f}, "
        f"±5m={test_metrics['within_5m_pct']:.1f}%, ±10m={test_metrics['within_10m_pct']:.1f}%, "
        f"±15m={test_metrics['within_15m_pct']:.1f}%, >1.5x={test_metrics['exceed_1_5x_pct']:.1f}%"
    )

    drift_mitigation = _run_drift_mitigation_benchmark(
        stage_name=stage_name,
        train_df=train_df,
        val_df=val_df,
        test_df=test_df,
        X_train=X_train,
        y_train=y_train,
        X_test=X_test,
        y_test=y_test,
        unweighted_test_preds=test_preds,
        time_col=time_col,
        feature_names=feature_names,
        best_entry=best_entry,
        clip_range=clip_range,
        device=device,
    )

    # Final production refit on 100% of clean data with gentle linear recency weights
    full_te_map, full_global_mean = fit_smoothed_target_encoding(
        df["primary_drug"], df["target_mins"], smoothing_m=SMOOTHING_M
    )
    full_df = df.copy()
    full_df["primary_drug_te"] = (
        full_df["primary_drug"].map(full_te_map).fillna(full_global_mean)
    )
    X_full = full_df[feature_names].to_numpy(dtype=np.float32)
    y_full = full_df["target_mins"].to_numpy(dtype=np.float32)
    recency_weights = np.linspace(0.6, 1.0, len(full_df), dtype=np.float32)

    final_model = xgb.XGBRegressor(
        objective="reg:absoluteerror",
        eval_metric="mae",
        tree_method="hist",
        device=device,
        max_depth=best_entry["max_depth"],
        min_child_weight=best_entry["min_child_weight"],
        learning_rate=best_entry["learning_rate"],
        subsample=0.8,
        colsample_bytree=0.8,
        reg_alpha=1.0,
        reg_lambda=5.0,
        n_estimators=best_entry["n_estimators"],
        random_state=42,
    )
    final_model.fit(X_full, y_full, sample_weight=recency_weights, verbose=False)

    output_path.parent.mkdir(parents=True, exist_ok=True)
    booster = final_model.get_booster()
    booster.feature_names = feature_names
    booster.save_model(str(output_path))

    top_6_gain = extract_top_gain_features(booster, feature_names, top_k=6)
    cpu_bench = benchmark_cpu_inference(
        model_path=output_path,
        n_features=len(feature_names),
        max_depth=best_entry["max_depth"],
        warmup_runs=BENCHMARK_WARMUP_RUNS,
        timed_runs=BENCHMARK_TIMED_RUNS,
    )

    print(
        f"[{stage_name}] Production model saved ({output_path.name}): "
        f"{cpu_bench['model_size_kb']:.2f} KB, {cpu_bench['num_trees']} trees (depth={cpu_bench['max_depth']}), "
        f"CPU Mean={cpu_bench['mean_ms']:.4f}ms | P50={cpu_bench['p50_ms']:.4f}ms | "
        f"P95={cpu_bench['p95_ms']:.4f}ms | P99={cpu_bench['p99_ms']:.4f}ms | "
        f"{cpu_bench['throughput_preds_per_sec']:,.1f} preds/sec"
    )

    split_block = {
        "splits": splits_info,
        "validation_metrics": val_metrics,
        "test_metrics": test_metrics,
        "baselines": {
            "global_median": {
                "train_median_mins": round(train_global_median, 3),
                "val": global_val_metrics,
                "test": global_test_metrics,
                "val_mae_improvement_pct": imp_vs_global_val,
                "test_mae_improvement_pct": imp_vs_global_test,
            },
            "hour_of_day_median": {
                "val": hour_val_metrics,
                "test": hour_test_metrics,
                "val_mae_improvement_pct": imp_vs_hour_val,
                "test_mae_improvement_pct": imp_vs_hour_test,
            },
        },
        "top_6_gain_features": top_6_gain,
        "cpu_benchmark": cpu_bench,
        "drift_mitigation": drift_mitigation,
    }

    # Backward-compatible metrics summary block for GET /api/health & frontend
    compat_metrics = {
        "mae": test_metrics["mae"],
        "medae": test_metrics["medae"],
        "rmse": test_metrics["rmse"],
        "r2": test_metrics["r2"],
        "within_5m_pct": test_metrics["within_5m_pct"],
        "within_10m_pct": test_metrics["within_10m_pct"],
        "within_15m_pct": test_metrics["within_15m_pct"],
        "exceed_1_5x_pct": test_metrics["exceed_1_5x_pct"],
        "val_mae": val_metrics["mae"],
        "baseline_mae": global_test_metrics["mae"],
        "baseline_rmse": global_test_metrics["rmse"],
        "hour_baseline_mae": hour_test_metrics["mae"],
        "mae_improvement_pct": imp_vs_global_test,
        "mae_improvement_vs_hour_pct": imp_vs_hour_test,
    }

    return {
        "model_file": output_path.name,
        "features": feature_names,
        "clip_range": [clip_low, clip_high],
        "primary_drug_te": {k: round(v, 4) for k, v in sorted(full_te_map.items())},
        "global_mean": round(full_global_mean, 4),
        "smoothing_m": SMOOTHING_M,
        "train_rows": splits_info["train"]["rows"],
        "val_rows": splits_info["val"]["rows"],
        "test_rows": splits_info["test"]["rows"],
        "total_rows": n_total,
        "tree_count": cpu_bench["num_trees"],
        "best_params": {
            "max_depth": best_entry["max_depth"],
            "min_child_weight": best_entry["min_child_weight"],
            "learning_rate": best_entry["learning_rate"],
            "n_estimators": best_entry["n_estimators"],
            "best_iteration": best_entry["best_iteration"],
            "subsample": 0.8,
            "colsample_bytree": 0.8,
            "reg_alpha": 1.0,
            "reg_lambda": 5.0,
        },
        "model_size_kb": cpu_bench["model_size_kb"],
        "cpu_latency_ms": cpu_bench["mean_ms"],
        "metrics": compat_metrics,
        "split_70_15_15": split_block,
    }


def _render_model_perf_section(title: str, s: Dict[str, Any]) -> List[str]:
    return [
        f"### {title}",
        "",
        "| Split / Model | MAE (min) | MedAE (min) | RMSE (min) | $R^2$ | Within ±5m | Within ±10m | Within ±15m | >1.5x Alert Rate | MAE Gain vs. Baseline |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
        f"| **XGBoost (Val 15%)** | **{s['validation_metrics']['mae']:.3f}** | {s['validation_metrics']['medae']:.3f} | {s['validation_metrics']['rmse']:.3f} | {s['validation_metrics']['r2']:.4f} | {s['validation_metrics']['within_5m_pct']:.1f}% | {s['validation_metrics']['within_10m_pct']:.1f}% | {s['validation_metrics']['within_15m_pct']:.1f}% | {s['validation_metrics']['exceed_1_5x_pct']:.1f}% | `+{s['baselines']['global_median']['val_mae_improvement_pct']:.2f}%` vs Global |",
        f"| **XGBoost (Test 15%)** | **{s['test_metrics']['mae']:.3f}** | **{s['test_metrics']['medae']:.3f}** | **{s['test_metrics']['rmse']:.3f}** | **{s['test_metrics']['r2']:.4f}** | **{s['test_metrics']['within_5m_pct']:.1f}%** | **{s['test_metrics']['within_10m_pct']:.1f}%** | **{s['test_metrics']['within_15m_pct']:.1f}%** | **{s['test_metrics']['exceed_1_5x_pct']:.1f}%** | **`+{s['baselines']['global_median']['test_mae_improvement_pct']:.2f}%`** / **`+{s['baselines']['hour_of_day_median']['test_mae_improvement_pct']:.2f}%`** |",
        f"| Global Median Baseline (Test 15%) | {s['baselines']['global_median']['test']['mae']:.3f} | {s['baselines']['global_median']['test']['medae']:.3f} | {s['baselines']['global_median']['test']['rmse']:.3f} | {s['baselines']['global_median']['test']['r2']:.4f} | {s['baselines']['global_median']['test']['within_5m_pct']:.1f}% | {s['baselines']['global_median']['test']['within_10m_pct']:.1f}% | {s['baselines']['global_median']['test']['within_15m_pct']:.1f}% | {s['baselines']['global_median']['test']['exceed_1_5x_pct']:.1f}% | — |",
        f"| Hour-of-Day Median Baseline (Test 15%) | {s['baselines']['hour_of_day_median']['test']['mae']:.3f} | {s['baselines']['hour_of_day_median']['test']['medae']:.3f} | {s['baselines']['hour_of_day_median']['test']['rmse']:.3f} | {s['baselines']['hour_of_day_median']['test']['r2']:.4f} | {s['baselines']['hour_of_day_median']['test']['within_5m_pct']:.1f}% | {s['baselines']['hour_of_day_median']['test']['within_10m_pct']:.1f}% | {s['baselines']['hour_of_day_median']['test']['within_15m_pct']:.1f}% | {s['baselines']['hour_of_day_median']['test']['exceed_1_5x_pct']:.1f}% | — |",
        "",
    ]


def render_evaluation_markdown(report: Dict[str, Any]) -> str:
    """Render concise, slide-ready Markdown summary tables for all 3 models."""
    funnel = report["cleaning_funnel"]
    m0 = report["models"]["checkin_to_verify"]
    m1 = report["models"]["checkin_to_compound"]
    m2 = report["models"]["compound_to_verify"]
    s0 = m0["split_70_15_15"]
    s1 = m1["split_70_15_15"]
    s2 = m2["split_70_15_15"]

    lines: List[str] = [
        "# XGBoost Wait-Time Prediction (3-Model v2.0.0) — Scientific Evaluation Summary (70 / 15 / 15 Chronological Split)",
        "",
        f"- **Evaluated At:** `{report['trained_at']}`",
        f"- **Metadata Version:** `{report['version']}` (Unified 15-feature schema across all 3 models)",
        f"- **Training Hardware:** `device='{report['device_used']}'` (XGBoost `{report['xgboost_version']}`, `objective='reg:absoluteerror'`, `tree_method='hist'`)",
        f"- **Source Dataset:** `{funnel['dataset_file']}` (sheet `明细`, `{funnel['raw_rows']:,}` raw rows → `{funnel['after_drop_duplicates']:,}` deduplicated rows → `{funnel['aggregated_visits']:,}` prescription-visits)",
        "- **Leakage Controls:** Strict chronological 70/15/15 split without shuffling; smoothed `primary_drug_te` ($m = 20$) and baselines fitted strictly on 70% Train; hyperparameters and early stopping chosen strictly on 15% Val; newest 15% Test held out untouched; predictions clipped to `[2.0, 180.0]` min (Model 0) and `[2.0, 120.0]` min (Models 1B & 2).",
        "",
        "---",
        "",
        "## 1. Dataset Cleaning & 70 / 15 / 15 Chronological Split Summary",
        "",
        "| Stage / Subset | Model 0: `checkin_to_verify` (40 → 70, ALL Pathways) | Model 1B: `checkin_to_compound` (40 → 63, ALL Pathways) | Model 2: `compound_to_verify` (63 → 70, ALL Pathways) |",
        "| --- | --- | --- | --- |",
        f"| Eligible visits after timestamp filter | `{funnel['checkin_to_verify']['with_verification_time']:,}` (from `{funnel['checkin_to_verify']['all_visits']:,}` visits) | `{funnel['checkin_to_compound']['with_compounding_time']:,}` (from `{funnel['checkin_to_compound']['all_visits']:,}` visits) | `{funnel['compound_to_verify']['with_compounding_and_verification']:,}` (from `{funnel['compound_to_verify']['all_visits']:,}` visits) |",
        f"| Clean rows (same-day target bounds) | **`{m0['total_rows']:,}`** (`1–180m`, median `{funnel['checkin_to_verify']['target_median_mins']:.2f}` min) | **`{m1['total_rows']:,}`** (`1–120m`, median `{funnel['checkin_to_compound']['target_median_mins']:.2f}` min) | **`{m2['total_rows']:,}`** (`1–120m`, median `{funnel['compound_to_verify']['target_median_mins']:.2f}` min) |",
        f"| **Train (70%)** | `{s0['splits']['train']['rows']:,}` rows (`{s0['splits']['train']['start_date']}` → `{s0['splits']['train']['end_date']}`) | `{s1['splits']['train']['rows']:,}` rows (`{s1['splits']['train']['start_date']}` → `{s1['splits']['train']['end_date']}`) | `{s2['splits']['train']['rows']:,}` rows (`{s2['splits']['train']['start_date']}` → `{s2['splits']['train']['end_date']}`) |",
        f"| **Validation (15%)** | `{s0['splits']['val']['rows']:,}` rows (`{s0['splits']['val']['start_date']}` → `{s0['splits']['val']['end_date']}`) | `{s1['splits']['val']['rows']:,}` rows (`{s1['splits']['val']['start_date']}` → `{s1['splits']['val']['end_date']}`) | `{s2['splits']['val']['rows']:,}` rows (`{s2['splits']['val']['start_date']}` → `{s2['splits']['val']['end_date']}`) |",
        f"| **Test (15%, Untouched)** | `{s0['splits']['test']['rows']:,}` rows (`{s0['splits']['test']['start_date']}` → `{s0['splits']['test']['end_date']}`) | `{s1['splits']['test']['rows']:,}` rows (`{s1['splits']['test']['start_date']}` → `{s1['splits']['test']['end_date']}`) | `{s2['splits']['test']['rows']:,}` rows (`{s2['splits']['test']['start_date']}` → `{s2['splits']['test']['end_date']}`) |",
        "",
        "---",
        "",
        "## 2. Validation vs. Test Performance & Baseline Comparisons",
        "",
    ]

    lines.extend(_render_model_perf_section("Model 0: `checkin_to_verify` (Stage 40 → 70, ALL Pathways, End-to-End)", s0))
    lines.extend(_render_model_perf_section("Model 1B: `checkin_to_compound` (Stage 40 → 63, ALL Pathways)", s1))
    lines.extend(_render_model_perf_section("Model 2: `compound_to_verify` (Stage 63 → 70, ALL Pathways)", s2))

    lines.extend(
        [
            "*Note: MAE Gain on Test shows improvement over Global Median Baseline / Hour-of-Day Median Baseline respectively.*",
            "",
            "---",
            "",
            "## 3. Top 6 Feature Importances (Normalized Gain %)",
            "",
            "| Rank | Model 0 (`checkin_to_verify`) Feature | Gain (%) | Model 1B (`checkin_to_compound`) Feature | Gain (%) | Model 2 (`compound_to_verify`) Feature | Gain (%) |",
            "| :---: | --- | ---: | --- | ---: | --- | ---: |",
        ]
    )

    top0 = s0["top_6_gain_features"]
    top1 = s1["top_6_gain_features"]
    top2 = s2["top_6_gain_features"]
    for idx in range(6):
        f0 = top0[idx] if idx < len(top0) else {"feature": "—", "gain_pct": 0.0}
        f1 = top1[idx] if idx < len(top1) else {"feature": "—", "gain_pct": 0.0}
        f2 = top2[idx] if idx < len(top2) else {"feature": "—", "gain_pct": 0.0}
        lines.append(
            f"| {idx + 1} | `{f0['feature']}` | {f0['gain_pct']:.2f}% | "
            f"`{f1['feature']}` | {f1['gain_pct']:.2f}% | "
            f"`{f2['feature']}` | {f2['gain_pct']:.2f}% |"
        )

    b0 = s0["cpu_benchmark"]
    b1 = s1["cpu_benchmark"]
    b2 = s2["cpu_benchmark"]
    lines.extend(
        [
            "",
            "---",
            "",
            "## 4. Production Model Footprint & Single-Thread CPU Latency (`nthread=1`, 50 Warm-Up + 1,000 Timed Runs)",
            "",
            "| Model Artifact | JSON Size (KB) | Trees | Max Depth | Mean (ms) | P50 (ms) | P95 (ms) | P99 (ms) | Throughput (preds/sec) |",
            "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
            f"| `model_checkin_to_verify.json` | {b0['model_size_kb']:.2f} | {b0['num_trees']} | {b0['max_depth']} | {b0['mean_ms']:.4f} | {b0['p50_ms']:.4f} | {b0['p95_ms']:.4f} | {b0['p99_ms']:.4f} | {b0['throughput_preds_per_sec']:,.1f} |",
            f"| `model_checkin_to_compound.json` | {b1['model_size_kb']:.2f} | {b1['num_trees']} | {b1['max_depth']} | {b1['mean_ms']:.4f} | {b1['p50_ms']:.4f} | {b1['p95_ms']:.4f} | {b1['p99_ms']:.4f} | {b1['throughput_preds_per_sec']:,.1f} |",
            f"| `model_compound_to_verify.json` | {b2['model_size_kb']:.2f} | {b2['num_trees']} | {b2['max_depth']} | {b2['mean_ms']:.4f} | {b2['p50_ms']:.4f} | {b2['p95_ms']:.4f} | {b2['p99_ms']:.4f} | {b2['throughput_preds_per_sec']:,.1f} |",
            "",
        ]
    )

    drift = report.get("drift_analysis")
    if drift:
        yoy = drift["yoy_aug_oct"]
        shifts = drift["split_distribution_shift"]
        monthly_rows = drift["monthly_stats"]
        dm0 = s0["drift_mitigation"]
        dm1 = s1["drift_mitigation"]
        dm2 = s2["drift_mitigation"]

        lines.extend(
            [
                "---",
                "",
                "## 5. Operational Speedup & Concept Drift Analysis (2025–2026)",
                "",
                f"- **Chart & CSV Exports:** `backend/ml/eval_outputs/{drift['chart_file']}` and `backend/ml/eval_outputs/{drift['csv_file']}`",
                f"- **Note on Partial Month:** `{', '.join(drift['partial_months'])}` is a partial month (through mid-month) and is excluded from trend plots.",
                "",
                "### 5.1 Same-Season Year-over-Year Speedup (Aug–Oct 2025 vs. Aug–Oct 2026)",
                "",
                "| Operational Stage | Aug–Oct 2025 Mean / Median | Aug–Oct 2026 Mean / Median | Mean Speedup | Median Speedup |",
                "| --- | ---: | ---: | ---: | ---: |",
            ]
        )
        for key in ("checkin_to_verify", "checkin_to_compound", "compound_to_verify"):
            item = yoy[key]
            lines.append(
                f"| {item['series']} | {item['aug_oct_2025_mean']:.2f}m / {item['aug_oct_2025_median']:.2f}m | "
                f"{item['aug_oct_2026_mean']:.2f}m / {item['aug_oct_2026_median']:.2f}m | "
                f"**-{item['mean_reduction_pct']:.1f}%** | **-{item['median_reduction_pct']:.1f}%** |"
            )

        lines.extend(
            [
                "",
                "### 5.2 Chronological 70 / 15 / 15 Split Distribution Shift",
                "",
                "| Model | Train (70%) Mean / Median | Val (15%) Mean / Median | Test (15%) Mean / Median | Train → Test Shift (Mean / Median) |",
                "| --- | ---: | ---: | ---: | ---: |",
            ]
        )
        for key in ("checkin_to_verify", "checkin_to_compound", "compound_to_verify"):
            sh = shifts[key]
            lines.append(
                f"| {sh['series']} | {sh['train_mean']:.2f}m / {sh['train_median']:.2f}m | "
                f"{sh['val_mean']:.2f}m / {sh['val_median']:.2f}m | "
                f"{sh['test_mean']:.2f}m / {sh['test_median']:.2f}m | "
                f"`{sh['train_to_test_mean_shift_pct']:+.2f}%` / `{sh['train_to_test_median_shift_pct']:+.2f}%` |"
            )

        lines.extend(
            [
                "",
                "### 5.3 Monthly Wait-Time & Volume Trajectory (`2025-08` → `2026-11`)",
                "",
                "| Month | Total Visits | M1B Count (`40→63`) | M0 (`40→70`) Mean / Median (min) | M1B (`40→63`) Mean / Median (min) | M2 (`63→70`) Mean / Median (min) |",
                "| --- | ---: | ---: | ---: | ---: | ---: |",
            ]
        )
        for row in monthly_rows:
            m_label = f"{row['month']} *" if row.get("is_partial_month") else row["month"]
            lines.append(
                f"| {m_label} | {int(row['total_valid_prescriptions']):,} | {int(row['m1b_count']):,} | "
                f"{row['e2e_mean']:.2f} / {row['e2e_median']:.2f} | "
                f"{row['m1b_mean']:.2f} / {row['m1b_median']:.2f} | "
                f"{row['m2_mean']:.2f} / {row['m2_median']:.2f} |"
            )
        lines.append("")
        lines.append("*\\* Partial month (`2026-11`).*")

        lines.extend(
            [
                "",
                "### 5.4 Drift Mitigation Comparison on Untouched 15% Test Set (90-Day Half-Life)",
                "",
                "| Model | Training Strategy | MAE (min) | MedAE (min) | Mean Bias (`pred - y`) | Median Bias (`pred - y`) | Within ±5m | Within ±10m |",
                "| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |",
            ]
        )
        for model_label, dm in [
            ("Model 0 (`checkin_to_verify`)", dm0),
            ("Model 1B (`checkin_to_compound`)", dm1),
            ("Model 2 (`compound_to_verify`)", dm2),
        ]:
            for strat_label, key in [
                ("Unweighted XGBoost (70% Train)", "unweighted_train_70"),
                ("Recency-Weighted XGBoost (70% Train, 90d HL)", "recency_weighted_train_70"),
                ("Simulated Periodic Retrain (85% Train+Val, 90d HL)", "periodic_retrain_85"),
            ]:
                m = dm[key]
                lines.append(
                    f"| {model_label} | {strat_label} | **{m['mae']:.3f}** | {m['medae']:.3f} | "
                    f"`{m['mean_bias']:+.3f}m` | `{m['median_bias']:+.3f}m` | "
                    f"{m['within_5m_pct']:.1f}% | {m['within_10m_pct']:.1f}% |"
                )
        lines.append("")

    return "\n".join(lines)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Clean hospital infusion logs, run 70/15/15 chronological evaluation, and train compact 3-model XGBoost wait-time predictors."
    )
    parser.add_argument(
        "--data",
        "--input",
        dest="data",
        default=str(DEFAULT_DATASET_PATH),
        help=f"Path to raw Excel dataset (default: {DEFAULT_DATASET_PATH})",
    )
    parser.add_argument(
        "--output-dir",
        default=str(Path("backend") / "models"),
        help="Output directory for trained JSON models and feature_metadata.json (default: backend/models)",
    )
    parser.add_argument(
        "--eval-dir",
        default=str(Path("backend") / "ml" / "eval_outputs"),
        help="Output directory for presentation reports (default: backend/ml/eval_outputs)",
    )
    parser.add_argument(
        "--device",
        choices=["auto", "cuda", "cpu"],
        default="auto",
        help="Training device for XGBoost hist (default: auto)",
    )
    return parser.parse_args()


def main() -> None:
    t0 = time.perf_counter()
    args = parse_args()

    input_path = resolve_input_path(args.data)
    output_dir = resolve_repo_path(args.output_dir)
    eval_dir = resolve_repo_path(args.eval_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    eval_dir.mkdir(parents=True, exist_ok=True)

    active_device = detect_training_device(args.device)
    visits, raw_funnel = load_and_aggregate_visits(input_path)
    dataset_0, dataset_1b, dataset_2, cleaning_funnel = build_datasets(visits, raw_funnel)

    from ml.analyze_drift import run_drift_analysis

    drift_analysis = run_drift_analysis(
        visits=visits,
        dataset_1b=dataset_1b,
        dataset_2=dataset_2,
        eval_dir=eval_dir,
        dataset_0=dataset_0,
    )

    meta_0 = train_evaluate_and_export_model(
        stage_name="checkin_to_verify",
        df=dataset_0,
        time_col="checkin_time",
        feature_names=UNIFIED_FEATURES,
        output_path=output_dir / "model_checkin_to_verify.json",
        clip_range=STAGE_CLIP_RANGES["checkin_to_verify"],
        device=active_device,
    )
    meta_1b = train_evaluate_and_export_model(
        stage_name="checkin_to_compound",
        df=dataset_1b,
        time_col="checkin_time",
        feature_names=UNIFIED_FEATURES,
        output_path=output_dir / "model_checkin_to_compound.json",
        clip_range=STAGE_CLIP_RANGES["checkin_to_compound"],
        device=active_device,
    )
    meta_2 = train_evaluate_and_export_model(
        stage_name="compound_to_verify",
        df=dataset_2,
        time_col="compounding_time",
        feature_names=UNIFIED_FEATURES,
        output_path=output_dir / "model_compound_to_verify.json",
        clip_range=STAGE_CLIP_RANGES["compound_to_verify"],
        device=active_device,
    )

    trained_at = datetime.now(SHANGHAI_TZ).isoformat()
    xgb_version = getattr(xgb, "__version__", "unknown")
    stage_clip_ranges_json = {k: list(v) for k, v in STAGE_CLIP_RANGES.items()}

    metadata = {
        "version": METADATA_VERSION,
        "trained_at": trained_at,
        "xgboost_version": xgb_version,
        "device_used": active_device,
        "unified_features": list(UNIFIED_FEATURES),
        "clip_range": list(DEFAULT_CLIP_RANGE),
        "stage_clip_ranges": stage_clip_ranges_json,
        "split_70_15_15": {
            "cleaning_funnel": cleaning_funnel,
            "checkin_to_verify": meta_0["split_70_15_15"],
            "checkin_to_compound": meta_1b["split_70_15_15"],
            "compound_to_verify": meta_2["split_70_15_15"],
        },
        "models": {
            "checkin_to_verify": meta_0,
            "checkin_to_compound": meta_1b,
            "compound_to_verify": meta_2,
        },
    }

    metadata_path = output_dir / "feature_metadata.json"
    with metadata_path.open("w", encoding="utf-8") as fh:
        json.dump(metadata, fh, ensure_ascii=False, indent=2)

    # Export slide-ready evaluation artifacts outside backend/models/
    eval_report = {
        "version": METADATA_VERSION,
        "trained_at": trained_at,
        "xgboost_version": xgb_version,
        "device_used": active_device,
        "unified_features": list(UNIFIED_FEATURES),
        "clip_range": list(DEFAULT_CLIP_RANGE),
        "stage_clip_ranges": stage_clip_ranges_json,
        "cleaning_funnel": cleaning_funnel,
        "drift_analysis": drift_analysis,
        "models": {
            "checkin_to_verify": {
                "model_file": meta_0["model_file"],
                "clip_range": meta_0["clip_range"],
                "total_rows": meta_0["total_rows"],
                "best_params": meta_0["best_params"],
                "split_70_15_15": meta_0["split_70_15_15"],
            },
            "checkin_to_compound": {
                "model_file": meta_1b["model_file"],
                "clip_range": meta_1b["clip_range"],
                "total_rows": meta_1b["total_rows"],
                "best_params": meta_1b["best_params"],
                "split_70_15_15": meta_1b["split_70_15_15"],
            },
            "compound_to_verify": {
                "model_file": meta_2["model_file"],
                "clip_range": meta_2["clip_range"],
                "total_rows": meta_2["total_rows"],
                "best_params": meta_2["best_params"],
                "split_70_15_15": meta_2["split_70_15_15"],
            },
        },
    }
    eval_json_path = eval_dir / "evaluation_report.json"
    with eval_json_path.open("w", encoding="utf-8") as fh:
        json.dump(eval_report, fh, ensure_ascii=False, indent=2)

    eval_md_path = eval_dir / "EVALUATION_SUMMARY.md"
    eval_md_path.write_text(render_evaluation_markdown(eval_report), encoding="utf-8")

    from ml.build_drug_catalog import build_drug_catalog

    catalog_path = output_dir / "drug_catalog.json"
    catalog = build_drug_catalog(input_path, catalog_path)

    elapsed_s = time.perf_counter() - t0
    print(f"\n=== Training & 70/15/15 Evaluation Complete in {elapsed_s:.2f}s ===")
    print(f"Production models: {output_dir}")
    print(f"  - model_checkin_to_verify.json:   {meta_0['model_size_kb']:.2f} KB")
    print(f"  - model_checkin_to_compound.json: {meta_1b['model_size_kb']:.2f} KB")
    print(f"  - model_compound_to_verify.json:  {meta_2['model_size_kb']:.2f} KB")
    print(f"  - feature_metadata.json:          {metadata_path.stat().st_size / 1024.0:.2f} KB")
    print(
        f"  - drug_catalog.json:              {catalog_path.stat().st_size / 1024.0:.2f} KB "
        f"({catalog['total_entries']} entries)"
    )
    print(f"Evaluation artifacts: {eval_dir}")
    print(f"  - {eval_md_path.name}")
    print(f"  - {eval_json_path.name}")


if __name__ == "__main__":
    main()
