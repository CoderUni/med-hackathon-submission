import json
import os
from datetime import date, datetime
from typing import Any, Dict, List, Optional, Sequence

import numpy as np
import xgboost as xgb

from ml.features import (
    DEFAULT_CLIP_RANGE,
    SHANGHAI_TZ,
    STAGE_CLIP_RANGES,
    STAGE_FEATURES,
    build_feature_vector,
    extract_drug_features,
    extract_time_features,
)


class WaitTimePredictor:
    """Lightweight CPU XGBoost wait-time predictor with deterministic stub fallback."""

    STAGE_MODEL_FILES: Dict[str, str] = {
        "checkin_to_verify": "model_checkin_to_verify.json",
        "checkin_to_compound": "model_checkin_to_compound.json",
        "compound_to_verify": "model_compound_to_verify.json",
    }
    METADATA_FILENAME = "feature_metadata.json"

    DEFAULT_GLOBAL_MEANS: Dict[str, float] = {
        "checkin_to_verify": 35.0,
        "checkin_to_compound": 18.0,
        "compound_to_verify": 22.0,
    }

    def __init__(self, models_dir: str = "/app/models") -> None:
        self.models_dir = models_dir
        self._boosters: Dict[str, Optional[xgb.Booster]] = {}
        self._model_sizes_kb: Dict[str, float] = {}
        self._metadata: Dict[str, Any] = {}
        self._load_models()

    def _load_models(self) -> None:
        metadata_path = os.path.join(self.models_dir, self.METADATA_FILENAME)
        if os.path.isfile(metadata_path):
            try:
                with open(metadata_path, "r", encoding="utf-8") as fh:
                    self._metadata = json.load(fh)
            except Exception:
                self._metadata = {}
        else:
            self._metadata = {}

        self._boosters = {}
        self._model_sizes_kb = {}

        for stage, filename in self.STAGE_MODEL_FILES.items():
            path = os.path.join(self.models_dir, filename)
            if os.path.isfile(path):
                try:
                    booster = xgb.Booster()
                    booster.load_model(path)
                    booster.set_param({"device": "cpu", "nthread": 1})
                    self._boosters[stage] = booster
                    self._model_sizes_kb[stage] = round(
                        os.path.getsize(path) / 1024.0, 2
                    )
                except Exception:
                    self._boosters[stage] = None
            else:
                self._boosters[stage] = None

    def _get_stage_metadata(self, stage: str) -> Dict[str, Any]:
        models_meta = self._metadata.get("models")
        if isinstance(models_meta, dict) and isinstance(models_meta.get(stage), dict):
            return models_meta[stage]
        return {}

    def _get_clip_range(self, stage: str) -> tuple[float, float]:
        stage_meta = self._get_stage_metadata(stage)
        stage_clip = stage_meta.get("clip_range")
        if isinstance(stage_clip, (list, tuple)) and len(stage_clip) == 2:
            try:
                return float(stage_clip[0]), float(stage_clip[1])
            except (TypeError, ValueError):
                pass

        stage_clips = self._metadata.get("stage_clip_ranges")
        if isinstance(stage_clips, dict):
            clip = stage_clips.get(stage)
            if isinstance(clip, (list, tuple)) and len(clip) == 2:
                try:
                    return float(clip[0]), float(clip[1])
                except (TypeError, ValueError):
                    pass

        if stage in STAGE_CLIP_RANGES:
            return STAGE_CLIP_RANGES[stage]

        clip = self._metadata.get("clip_range")
        if isinstance(clip, (list, tuple)) and len(clip) == 2:
            try:
                return float(clip[0]), float(clip[1])
            except (TypeError, ValueError):
                pass
        return DEFAULT_CLIP_RANGE

    def status(self) -> Dict[str, Any]:
        models_loaded = [
            stage
            for stage in self.STAGE_MODEL_FILES
            if self._boosters.get(stage) is not None
        ]
        all_loaded = len(models_loaded) == len(self.STAGE_MODEL_FILES)
        model_source = "xgboost" if all_loaded else "stub"
        stages = {
            stage: ("xgboost" if self._boosters.get(stage) is not None else "stub")
            for stage in self.STAGE_MODEL_FILES
        }

        metrics: Dict[str, Any] = {}
        for stage in self.STAGE_MODEL_FILES:
            stage_meta = self._get_stage_metadata(stage)
            if "metrics" in stage_meta:
                metrics[stage] = stage_meta["metrics"]

        return {
            "xgboost_available": True,
            "xgboost_version": getattr(xgb, "__version__", "unknown"),
            "models_dir": self.models_dir,
            "model_source": model_source,
            "models_loaded": models_loaded,
            "model_files": dict(self.STAGE_MODEL_FILES),
            "model_sizes_kb": dict(self._model_sizes_kb),
            "metrics": metrics,
            "stages": stages,
            "metadata_version": self._metadata.get("version"),
            "trained_at": self._metadata.get("trained_at"),
            "device_used": self._metadata.get("device_used"),
        }

    def predict(
        self,
        stage: str,
        drug_names: Optional[Sequence[str]] = None,
        pathway: Optional[str] = None,
        medication_date: Optional[date] = None,
        timestamp: Optional[datetime] = None,
        pivas_waiting_queue: int = 0,
        pivas_compounding_queue: int = 0,
        active_queue_depth: Optional[int] = None,
        recent_15m_checkins: int = 0,
        drug_count_override: Optional[int] = None,
        is_scheduled_later_override: Optional[bool] = None,
        is_rescheduled: bool = False,
        has_ext_override: Optional[bool] = None,
    ) -> Dict[str, Any]:
        if stage not in self.STAGE_MODEL_FILES:
            raise ValueError(
                f"Unsupported prediction stage: {stage}. "
                f"Expected one of: {', '.join(self.STAGE_MODEL_FILES.keys())}"
            )

        ts = timestamp or datetime.now(SHANGHAI_TZ)
        drug_feats = extract_drug_features(
            drug_names or [],
            pathway=pathway,
            has_ext_override=has_ext_override,
        )
        if not drug_names and drug_count_override is not None:
            overridden_count = max(1, int(drug_count_override))
            drug_feats["drug_count"] = overridden_count
            drug_feats["n_non_base"] = (
                max(1, overridden_count - 1) if overridden_count >= 2 else 1
            )

        time_feats = extract_time_features(
            ts,
            medication_date=medication_date,
            is_rescheduled=is_rescheduled,
        )
        if is_scheduled_later_override is not None:
            time_feats["is_scheduled_later"] = (
                1 if (is_scheduled_later_override or is_rescheduled) else 0
            )

        waiting_q = max(0, int(pivas_waiting_queue))
        compounding_q = max(0, int(pivas_compounding_queue))
        queue_depth = (
            max(0, int(active_queue_depth))
            if active_queue_depth is not None
            else waiting_q + compounding_q
        )
        recent_15m = max(0, int(recent_15m_checkins))

        stage_meta = self._get_stage_metadata(stage)
        feature_order: List[str] = stage_meta.get("features") or STAGE_FEATURES[stage]
        te_map = stage_meta.get("primary_drug_te") or {}
        global_mean = float(
            stage_meta.get("global_mean", self.DEFAULT_GLOBAL_MEANS[stage])
        )
        primary_drug_te = float(te_map.get(drug_feats["primary_drug"], global_mean))

        feature_map: Dict[str, Any] = {
            "pivas_waiting_queue": waiting_q,
            "pivas_compounding_queue": compounding_q,
            "active_queue_depth": queue_depth,
            "recent_15m_checkins": recent_15m,
            "hour_of_day": time_feats["hour_of_day"],
            "mins_to_session_open": time_feats["mins_to_session_open"],
            "day_of_week": time_feats["day_of_week"],
            "drug_count": drug_feats["drug_count"],
            "n_non_base": drug_feats["n_non_base"],
            "has_powder": drug_feats["has_powder"],
            "has_mab": drug_feats["has_mab"],
            "has_sterile_water": drug_feats["has_sterile_water"],
            "is_scheduled_later": time_feats["is_scheduled_later"],
            "has_ext": drug_feats["has_ext"],
            "primary_drug_te": primary_drug_te,
        }

        booster = self._boosters.get(stage)
        if booster is not None:
            vec = np.array(
                [build_feature_vector(feature_order, feature_map)],
                dtype=np.float32,
            )
            raw_pred = float(booster.inplace_predict(vec)[0])
            source = "xgboost"
        else:
            if stage == "checkin_to_verify":
                raw_pred = (
                    28.0
                    + 3.0 * queue_depth
                    + 2.0 * max(1, drug_feats["drug_count"])
                    + (18.0 if drug_feats["has_ext"] else 0.0)
                    + (-8.0 if time_feats["is_scheduled_later"] else 0.0)
                    + 0.4 * time_feats["mins_to_session_open"]
                )
            elif stage == "checkin_to_compound":
                raw_pred = (
                    16.0
                    + 2.5 * queue_depth
                    + 1.5 * max(1, drug_feats["drug_count"])
                    + (15.0 if drug_feats["has_ext"] else 0.0)
                    + (-5.0 if time_feats["is_scheduled_later"] else 0.0)
                    + 0.4 * time_feats["mins_to_session_open"]
                )
            else:
                raw_pred = (
                    22.0
                    + 3.0 * queue_depth
                    + 2.0 * max(1, drug_feats["n_non_base"])
                    + (3.0 if drug_feats["has_mab"] else 0.0)
                    + (2.0 if drug_feats["has_powder"] else 0.0)
                )
            source = "stub"

        clip_low, clip_high = self._get_clip_range(stage)
        clipped = min(clip_high, max(clip_low, raw_pred))
        pred = round(clipped, 1)

        features_used: Dict[str, Any] = {
            name: round(float(feature_map[name]), 4) for name in feature_order
        }
        features_used["primary_drug"] = drug_feats["primary_drug"]

        return {
            "predicted_wait_mins": pred,
            "model_source": source,
            "stage": stage,
            "features_used": features_used,
        }


_predictor_instance: Optional[WaitTimePredictor] = None


def get_predictor(models_dir: Optional[str] = None) -> WaitTimePredictor:
    global _predictor_instance
    target_dir = models_dir or os.environ.get("MODEL_DIR", "/app/models")
    if _predictor_instance is None or _predictor_instance.models_dir != target_dir:
        _predictor_instance = WaitTimePredictor(models_dir=target_dir)
    return _predictor_instance
