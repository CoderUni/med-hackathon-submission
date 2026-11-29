#!/usr/bin/env python3
"""Operational concept-drift analysis and visualization for hospital chemo wait times.

Computes monthly statistics (2025-08 through 2026-11), same-season YoY reductions
(Aug-Oct 2025 vs Aug-Oct 2026), and 70/15/15 split distribution shifts across:
  1. Model 0  (40 -> 70, ALL Pathways Check-In -> Verification, 1..180 min)
  2. Model 1B (40 -> 63, ALL Pathways Check-In -> Compounding, 1..120 min)
  3. Model 2  (63 -> 70, ALL Pathways Compounding -> Verification, 1..120 min)

Exports:
  - backend/ml/eval_outputs/monthly_wait_stats.csv
  - backend/ml/eval_outputs/monthly_wait_time_drift.png
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Any, Dict, Optional

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

SCRIPT_DIR = Path(__file__).resolve().parent
BACKEND_DIR = SCRIPT_DIR.parent
REPO_ROOT = BACKEND_DIR.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

E2E_MIN_MINS = 1.0
E2E_MAX_MINS = 180.0
PARTIAL_MONTHS = {"2026-11"}
YOY_2025_MONTHS = {"2025-08", "2025-09", "2025-10"}
YOY_2026_MONTHS = {"2026-08", "2026-09", "2026-10"}


def build_e2e_dataset(visits: pd.DataFrame) -> pd.DataFrame:
    """Build clean End-to-End (40 -> 70, ALL pathways, same-day, 1..180 min) dataset."""
    verify_col = "all_verify_max" if "all_verify_max" in visits.columns else "verification_time"
    e2e = visits[visits[verify_col].notna()].copy()
    e2e = e2e[
        (e2e[verify_col] > e2e["checkin_time"])
        & (e2e[verify_col].dt.date == e2e["checkin_time"].dt.date)
    ].copy()
    e2e["target_mins"] = (
        (e2e[verify_col] - e2e["checkin_time"]).dt.total_seconds() / 60.0
    )
    e2e = e2e[
        (e2e["target_mins"] >= E2E_MIN_MINS) & (e2e["target_mins"] <= E2E_MAX_MINS)
    ].copy()
    e2e = e2e.sort_values(["checkin_time", "prescription_no"], kind="mergesort").reset_index(
        drop=True
    )
    return e2e


def _monthly_series_stats(
    df: pd.DataFrame, time_col: str, prefix: str
) -> pd.DataFrame:
    """Aggregate monthly count, mean, median, std, min, max for a series."""
    work = df[[time_col, "target_mins"]].copy()
    work["month"] = work[time_col].dt.to_period("M").astype(str)
    grouped = work.groupby("month")["target_mins"].agg(
        count="count",
        mean="mean",
        median="median",
        std="std",
        min="min",
        max="max",
    )
    grouped = grouped.rename(
        columns={
            "count": f"{prefix}_count",
            "mean": f"{prefix}_mean",
            "median": f"{prefix}_median",
            "std": f"{prefix}_std",
            "min": f"{prefix}_min",
            "max": f"{prefix}_max",
        }
    )
    for col in grouped.columns:
        if col.endswith("_count"):
            grouped[col] = grouped[col].astype(int)
        else:
            grouped[col] = grouped[col].round(3)
    return grouped


def _compute_yoy_window(
    df: pd.DataFrame, time_col: str, label: str
) -> Dict[str, Any]:
    """Compute Aug-Oct 2025 vs Aug-Oct 2026 mean and median % reduction."""
    months = df[time_col].dt.to_period("M").astype(str)
    s_2025 = df.loc[months.isin(YOY_2025_MONTHS), "target_mins"]
    s_2026 = df.loc[months.isin(YOY_2026_MONTHS), "target_mins"]

    mean_2025 = float(s_2025.mean())
    mean_2026 = float(s_2026.mean())
    med_2025 = float(s_2025.median())
    med_2026 = float(s_2026.median())

    mean_pct_change = ((mean_2026 - mean_2025) / mean_2025) * 100.0
    med_pct_change = ((med_2026 - med_2025) / med_2025) * 100.0

    return {
        "series": label,
        "aug_oct_2025_count": int(len(s_2025)),
        "aug_oct_2026_count": int(len(s_2026)),
        "aug_oct_2025_mean": round(mean_2025, 2),
        "aug_oct_2026_mean": round(mean_2026, 2),
        "mean_change_pct": round(mean_pct_change, 2),
        "mean_reduction_pct": round(-mean_pct_change, 2),
        "aug_oct_2025_median": round(med_2025, 2),
        "aug_oct_2026_median": round(med_2026, 2),
        "median_change_pct": round(med_pct_change, 2),
        "median_reduction_pct": round(-med_pct_change, 2),
    }


def _compute_split_shift(df: pd.DataFrame, label: str) -> Dict[str, Any]:
    """Compute Train (70%) -> Val (15%) -> Test (15%) target distribution shift."""
    n = len(df)
    train_end = int(n * 0.70)
    val_end = int(n * 0.85)
    y_train = df["target_mins"].iloc[:train_end]
    y_val = df["target_mins"].iloc[train_end:val_end]
    y_test = df["target_mins"].iloc[val_end:]

    tr_mean, va_mean, te_mean = float(y_train.mean()), float(y_val.mean()), float(y_test.mean())
    tr_med, va_med, te_med = float(y_train.median()), float(y_val.median()), float(y_test.median())

    return {
        "series": label,
        "train_mean": round(tr_mean, 2),
        "val_mean": round(va_mean, 2),
        "test_mean": round(te_mean, 2),
        "train_to_test_mean_shift_pct": round(((te_mean - tr_mean) / tr_mean) * 100.0, 2),
        "train_median": round(tr_med, 2),
        "val_median": round(va_med, 2),
        "test_median": round(te_med, 2),
        "train_to_test_median_shift_pct": round(((te_med - tr_med) / tr_med) * 100.0, 2),
    }


def _plot_monthly_drift_chart(
    monthly_df: pd.DataFrame,
    dataset_ref: pd.DataFrame,
    output_png: Path,
) -> None:
    """Render 2-panel high-DPI English matplotlib chart of operational wait-time speedup."""
    full_df = monthly_df[~monthly_df["is_partial_month"]].copy().reset_index(drop=True)
    months = full_df["month"].tolist()
    x = np.arange(len(months))

    # Determine chronological 70 / 15 / 15 split boundary months from reference dataset
    n_ref = len(dataset_ref)
    train_end_month = dataset_ref["checkin_time"].iloc[int(n_ref * 0.70) - 1].strftime("%Y-%m")
    val_end_month = dataset_ref["checkin_time"].iloc[int(n_ref * 0.85) - 1].strftime("%Y-%m")

    train_end_idx = months.index(train_end_month) if train_end_month in months else int(len(months) * 0.7)
    val_end_idx = months.index(val_end_month) if val_end_month in months else int(len(months) * 0.85)

    plt.rcParams.update(
        {
            "font.family": "DejaVu Sans",
            "axes.edgecolor": "#cbd5e1",
            "axes.linewidth": 0.8,
        }
    )

    fig, (ax_top, ax_bot) = plt.subplots(
        2,
        1,
        figsize=(12.5, 7.6),
        sharex=True,
        gridspec_kw={"height_ratios": [1.55, 1.0], "hspace": 0.14},
    )

    # Shaded split spans on top panel
    ax_top.axvspan(-0.5, train_end_idx + 0.5, color="#e2e8f0", alpha=0.45, zorder=0)
    ax_top.axvspan(train_end_idx + 0.5, val_end_idx + 0.5, color="#fef3c7", alpha=0.55, zorder=0)
    ax_top.axvspan(val_end_idx + 0.5, len(months) - 0.5, color="#dcfce7", alpha=0.55, zorder=0)

    ax_top.axvline(train_end_idx + 0.5, color="#94a3b8", linestyle=":", linewidth=1.1, zorder=1)
    ax_top.axvline(val_end_idx + 0.5, color="#94a3b8", linestyle=":", linewidth=1.1, zorder=1)

    # Lines
    ax_top.plot(
        x,
        full_df["e2e_mean"],
        color="#1d4ed8",
        marker="o",
        linewidth=2.3,
        markersize=5.5,
        label="Model 0 Mean (40->70, All Pathways Check-In->Verify)",
        zorder=4,
    )
    ax_top.plot(
        x,
        full_df["m2_mean"],
        color="#0f766e",
        marker="s",
        linewidth=2.1,
        markersize=5.0,
        label="Model 2 Mean (63->70, All Pathways Compound->Verify)",
        zorder=4,
    )
    ax_top.plot(
        x,
        full_df["m1b_mean"],
        color="#ea580c",
        marker="^",
        linewidth=2.1,
        markersize=5.5,
        label="Model 1B Mean (40->63, All Pathways Check-In->Compound)",
        zorder=4,
    )
    ax_top.plot(
        x,
        full_df["m1b_median"],
        color="#ea580c",
        linestyle="--",
        linewidth=1.7,
        alpha=0.85,
        label="Model 1B Median (40->63, All Pathways)",
        zorder=3,
    )

    # Start / end annotations
    for col, color, dy_start, dy_end in [
        ("e2e_mean", "#1d4ed8", 1.5, 1.5),
        ("m2_mean", "#0f766e", 1.5, 1.5),
        ("m1b_mean", "#ea580c", -2.3, 1.3),
        ("m1b_median", "#c2410c", -2.5, -2.5),
    ]:
        v_start = float(full_df[col].iloc[0])
        v_end = float(full_df[col].iloc[-1])
        ax_top.annotate(
            f"{v_start:.1f}m",
            xy=(0, v_start),
            xytext=(0, v_start + dy_start),
            fontsize=8.5,
            fontweight="bold",
            color=color,
            ha="center",
        )
        ax_top.annotate(
            f"{v_end:.1f}m",
            xy=(len(months) - 1, v_end),
            xytext=(len(months) - 1, v_end + dy_end),
            fontsize=8.5,
            fontweight="bold",
            color=color,
            ha="center",
        )

    y_top_max = float(full_df["e2e_mean"].max()) * 1.18
    ax_top.set_ylim(0, max(44.0, y_top_max))
    ax_top.set_ylabel("Wait Time (minutes)", fontsize=10.5, fontweight="bold", color="#1e293b")
    ax_top.grid(axis="y", linestyle="--", alpha=0.45, color="#cbd5e1")

    # Region labels inside top of chart
    label_y = ax_top.get_ylim()[1] * 0.93
    ax_top.text(
        train_end_idx / 2.0,
        label_y,
        "Train Window (70%)",
        ha="center",
        va="center",
        fontsize=9,
        fontweight="bold",
        color="#475569",
    )
    ax_top.text(
        (train_end_idx + 0.5 + val_end_idx + 0.5) / 2.0,
        label_y,
        "Val (15%)",
        ha="center",
        va="center",
        fontsize=9,
        fontweight="bold",
        color="#92400e",
    )
    ax_top.text(
        (val_end_idx + 0.5 + len(months) - 0.5) / 2.0,
        label_y,
        "Test (15%)",
        ha="center",
        va="center",
        fontsize=9,
        fontweight="bold",
        color="#166534",
    )

    ax_top.set_title(
        "Hospital PIVAS Operational Speedup & Concept Drift (Full Months: 2025-08 to 2026-10)",
        fontsize=12.5,
        fontweight="bold",
        color="#0f172a",
        pad=34,
    )
    ax_top.legend(
        loc="upper center",
        bbox_to_anchor=(0.5, 1.15),
        ncol=2,
        frameon=False,
        fontsize=8.8,
    )

    # Bottom panel: side-by-side volume bars
    bar_width = 0.38
    ax_bot.axvspan(-0.5, train_end_idx + 0.5, color="#e2e8f0", alpha=0.30, zorder=0)
    ax_bot.axvspan(train_end_idx + 0.5, val_end_idx + 0.5, color="#fef3c7", alpha=0.35, zorder=0)
    ax_bot.axvspan(val_end_idx + 0.5, len(months) - 0.5, color="#dcfce7", alpha=0.35, zorder=0)

    bars_total = ax_bot.bar(
        x - bar_width / 2,
        full_df["total_valid_prescriptions"],
        width=bar_width,
        color="#64748b",
        alpha=0.88,
        label="Total Valid Prescriptions (Model 0 / All Visits)",
        zorder=3,
    )
    bars_comp = ax_bot.bar(
        x + bar_width / 2,
        full_df["m1b_count"],
        width=bar_width,
        color="#0ea5e9",
        alpha=0.90,
        label="Compounded Prescriptions (Model 1B, All Pathways)",
        zorder=3,
    )

    for rect in bars_total:
        h = rect.get_height()
        ax_bot.text(
            rect.get_x() + rect.get_width() / 2.0,
            h + 45,
            f"{int(h):,}",
            ha="center",
            va="bottom",
            fontsize=7.0,
            color="#334155",
            rotation=45,
        )
    for rect in bars_comp:
        h = rect.get_height()
        ax_bot.text(
            rect.get_x() + rect.get_width() / 2.0,
            h + 45,
            f"{int(h):,}",
            ha="center",
            va="bottom",
            fontsize=7.0,
            color="#0369a1",
            rotation=45,
        )

    ax_bot.set_ylim(0, float(full_df["total_valid_prescriptions"].max()) * 1.32)
    ax_bot.set_ylabel("Monthly Volume", fontsize=10.5, fontweight="bold", color="#1e293b")
    ax_bot.set_xticks(x)
    ax_bot.set_xticklabels(months, rotation=30, ha="right", fontsize=9)
    ax_bot.grid(axis="y", linestyle="--", alpha=0.45, color="#cbd5e1")
    ax_bot.legend(
        loc="upper center",
        bbox_to_anchor=(0.5, 1.01),
        ncol=2,
        frameon=True,
        facecolor="white",
        framealpha=0.92,
        fontsize=8.5,
    )

    for ax in (ax_top, ax_bot):
        ax.spines["top"].set_visible(False)
        ax.spines["right"].set_visible(False)

    fig.subplots_adjust(top=0.88, bottom=0.10, left=0.07, right=0.98)
    output_png.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(output_png, dpi=160)
    plt.close(fig)


def run_drift_analysis(
    visits: pd.DataFrame,
    dataset_1b: pd.DataFrame,
    dataset_2: pd.DataFrame,
    eval_dir: Path,
    dataset_0: Optional[pd.DataFrame] = None,
) -> Dict[str, Any]:
    """Compute monthly wait-time stats, YoY reductions, split shifts, CSV, and PNG."""
    print("\n=== Operational Speedup & Concept Drift Analysis (2025-08 -> 2026-11) ===")
    eval_dir.mkdir(parents=True, exist_ok=True)

    dataset_e2e = dataset_0 if dataset_0 is not None else build_e2e_dataset(visits)

    # Monthly total valid prescription visits by check-in month
    visits_work = visits[["checkin_time"]].copy()
    visits_work["month"] = visits_work["checkin_time"].dt.to_period("M").astype(str)
    vol_series = visits_work.groupby("month").size().rename("total_valid_prescriptions")

    m1b_monthly = _monthly_series_stats(dataset_1b, "checkin_time", "m1b")
    m2_monthly = _monthly_series_stats(dataset_2, "compounding_time", "m2")
    e2e_monthly = _monthly_series_stats(dataset_e2e, "checkin_time", "e2e")

    monthly_df = (
        pd.concat([vol_series, m1b_monthly, m2_monthly, e2e_monthly], axis=1)
        .sort_index()
        .reset_index()
        .rename(columns={"index": "month"})
    )
    monthly_df["is_partial_month"] = monthly_df["month"].isin(PARTIAL_MONTHS)

    csv_path = eval_dir / "monthly_wait_stats.csv"
    monthly_df.to_csv(csv_path, index=False, encoding="utf-8")

    png_path = eval_dir / "monthly_wait_time_drift.png"
    _plot_monthly_drift_chart(monthly_df, dataset_e2e, png_path)

    yoy_m0 = _compute_yoy_window(dataset_e2e, "checkin_time", "Model 0 (40 -> 70, ALL)")
    yoy_m1b = _compute_yoy_window(dataset_1b, "checkin_time", "Model 1B (40 -> 63, ALL)")
    yoy_m2 = _compute_yoy_window(dataset_2, "compounding_time", "Model 2 (63 -> 70, ALL)")

    shift_m0 = _compute_split_shift(dataset_e2e, "Model 0 (checkin_to_verify)")
    shift_m1b = _compute_split_shift(dataset_1b, "Model 1B (checkin_to_compound)")
    shift_m2 = _compute_split_shift(dataset_2, "Model 2 (compound_to_verify)")

    for yoy in (yoy_m0, yoy_m1b, yoy_m2):
        print(
            f"[drift YoY] {yoy['series']}: "
            f"Aug-Oct 2025 mean={yoy['aug_oct_2025_mean']:.2f}m (med={yoy['aug_oct_2025_median']:.2f}m) -> "
            f"Aug-Oct 2026 mean={yoy['aug_oct_2026_mean']:.2f}m (med={yoy['aug_oct_2026_median']:.2f}m) | "
            f"mean -{yoy['mean_reduction_pct']:.1f}%, median -{yoy['median_reduction_pct']:.1f}%"
        )

    for sh in (shift_m0, shift_m1b, shift_m2):
        print(
            f"[drift split] {sh['series']}: "
            f"Train(70%) mean={sh['train_mean']:.2f}m/med={sh['train_median']:.2f}m -> "
            f"Val(15%) mean={sh['val_mean']:.2f}m/med={sh['val_median']:.2f}m -> "
            f"Test(15%) mean={sh['test_mean']:.2f}m/med={sh['test_median']:.2f}m "
            f"(Train->Test mean {sh['train_to_test_mean_shift_pct']:+.2f}%, med {sh['train_to_test_median_shift_pct']:+.2f}%)"
        )

    print(f"[drift] Saved CSV: {csv_path}")
    print(f"[drift] Saved PNG: {png_path}")

    return {
        "e2e_clean_rows": int(len(dataset_e2e)),
        "partial_months": sorted(PARTIAL_MONTHS),
        "monthly_stats": monthly_df.to_dict(orient="records"),
        "yoy_aug_oct": {
            "checkin_to_verify": yoy_m0,
            "checkin_to_compound": yoy_m1b,
            "compound_to_verify": yoy_m2,
            "end_to_end": yoy_m0,
        },
        "split_distribution_shift": {
            "checkin_to_verify": shift_m0,
            "checkin_to_compound": shift_m1b,
            "compound_to_verify": shift_m2,
        },
        "csv_file": csv_path.name,
        "chart_file": png_path.name,
    }


def main() -> None:
    from ml.train_models import (
        DEFAULT_DATASET_PATH,
        build_datasets,
        load_and_aggregate_visits,
        resolve_input_path,
        resolve_repo_path,
    )

    parser = argparse.ArgumentParser(description="Analyze operational wait-time concept drift.")
    parser.add_argument("--data", default=str(DEFAULT_DATASET_PATH))
    parser.add_argument("--eval-dir", default=str(Path("backend") / "ml" / "eval_outputs"))
    args = parser.parse_args()

    input_path = resolve_input_path(args.data)
    eval_dir = resolve_repo_path(args.eval_dir)
    visits, raw_funnel = load_and_aggregate_visits(input_path)
    d0, d1, d2, _ = build_datasets(visits, raw_funnel)
    run_drift_analysis(visits, d1, d2, eval_dir, dataset_0=d0)


if __name__ == "__main__":
    main()
