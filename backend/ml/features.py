"""Shared pure-Python feature engineering module for training and live Flask inference.

Guarantees 100% training-serving parity without requiring pandas, numpy, or scikit-learn.
"""

from datetime import date, datetime
from typing import Any, Dict, Iterable, List, Optional, Sequence
from zoneinfo import ZoneInfo

SHANGHAI_TZ = ZoneInfo("Asia/Shanghai")

BASE_FLUID_KEYWORDS: tuple[str, ...] = (
    "氯化钠",
    "葡萄糖",
    "灭菌注射用水",
    "林格",
    "电解质",
)

UNIFIED_FEATURES: List[str] = [
    "pivas_waiting_queue",
    "pivas_compounding_queue",
    "active_queue_depth",
    "recent_15m_checkins",
    "hour_of_day",
    "mins_to_session_open",
    "day_of_week",
    "drug_count",
    "n_non_base",
    "has_powder",
    "has_mab",
    "has_sterile_water",
    "is_scheduled_later",
    "has_ext",
    "primary_drug_te",
]

# Legacy aliases exported for backward compatibility
MODEL_0_FEATURES: List[str] = UNIFIED_FEATURES
MODEL_1B_FEATURES: List[str] = UNIFIED_FEATURES
MODEL_2_FEATURES: List[str] = UNIFIED_FEATURES

STAGE_FEATURES: Dict[str, List[str]] = {
    "checkin_to_verify": UNIFIED_FEATURES,
    "checkin_to_compound": UNIFIED_FEATURES,
    "compound_to_verify": UNIFIED_FEATURES,
}

DEFAULT_CLIP_RANGE: tuple[float, float] = (2.0, 120.0)
STAGE_CLIP_RANGES: Dict[str, tuple[float, float]] = {
    "checkin_to_verify": (2.0, 180.0),
    "checkin_to_compound": (2.0, 120.0),
    "compound_to_verify": (2.0, 120.0),
}


def is_base_fluid(drug_name: str) -> bool:
    """Return True if drug_name matches any base/diluent fluid keyword."""
    return any(keyword in drug_name for keyword in BASE_FLUID_KEYWORDS)


def _primary_drug_sort_key(drug_name: str) -> tuple[int, int, int, str]:
    """Deterministic priority ordering preferring 自备 / 单抗 / 注射用 active agents."""
    return (
        0 if "自备" in drug_name else 1,
        0 if "单抗" in drug_name else 1,
        0 if "注射用" in drug_name else 1,
        drug_name,
    )


def extract_drug_features(
    drug_names: Sequence[str],
    pathway: Optional[str] = None,
    has_ext_override: Optional[bool] = None,
) -> Dict[str, Any]:
    """Extract deterministic drug composition features from a list of drug names."""
    cleaned: List[str] = [
        str(name).strip()
        for name in (drug_names or [])
        if name is not None and str(name).strip()
    ]

    non_base_drugs = [name for name in cleaned if not is_base_fluid(name)]

    has_powder = 1 if any("注射用" in name for name in cleaned) else 0
    has_mab = 1 if any("单抗" in name for name in cleaned) else 0
    has_sterile_water = 1 if any("灭菌注射用水" in name for name in cleaned) else 0

    pathway_norm = (pathway or "").strip().upper()
    if has_ext_override is not None:
        has_ext = 1 if has_ext_override else 0
    else:
        has_ext = (
            1
            if pathway_norm in ("EXTERNAL", "BOTH")
            or any("自备" in name for name in cleaned)
            else 0
        )

    if non_base_drugs:
        primary_drug = min(non_base_drugs, key=_primary_drug_sort_key)
    elif cleaned:
        primary_drug = sorted(cleaned)[0]
    else:
        primary_drug = "UNKNOWN"

    return {
        "drug_count": len(cleaned),
        "n_non_base": len(non_base_drugs),
        "has_powder": has_powder,
        "has_mab": has_mab,
        "has_sterile_water": has_sterile_water,
        "has_ext": has_ext,
        "primary_drug": primary_drug,
    }


def to_shanghai_datetime(dt: datetime) -> datetime:
    """Convert an aware datetime to Asia/Shanghai, or attach Asia/Shanghai if naive."""
    if dt.tzinfo is None:
        return dt.replace(tzinfo=SHANGHAI_TZ)
    return dt.astimezone(SHANGHAI_TZ)


def _normalize_date(value: Optional[Any]) -> Optional[date]:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return None
        return date.fromisoformat(text[:10])
    return None


def extract_time_features(
    dt: datetime,
    medication_date: Optional[date] = None,
    is_rescheduled: bool = False,
) -> Dict[str, Any]:
    """Extract Asia/Shanghai wall-clock, session-open wait, and scheduling features."""
    local_dt = to_shanghai_datetime(dt)

    hour_of_day = local_dt.hour + local_dt.minute / 60.0
    day_of_week = local_dt.weekday()

    mins_since_midnight = local_dt.hour * 60.0 + local_dt.minute + local_dt.second / 60.0
    if mins_since_midnight < 8 * 60.0:
        mins_to_session_open = 8 * 60.0 - mins_since_midnight
    elif 12 * 60.0 + 30.0 <= mins_since_midnight < 14 * 60.0:
        mins_to_session_open = 14 * 60.0 - mins_since_midnight
    else:
        mins_to_session_open = 0.0

    med_date = _normalize_date(medication_date)
    is_scheduled_later = (
        1
        if bool(is_rescheduled) or (med_date is not None and local_dt.date() > med_date)
        else 0
    )

    return {
        "hour_of_day": float(hour_of_day),
        "day_of_week": int(day_of_week),
        "mins_to_session_open": float(mins_to_session_open),
        "is_scheduled_later": int(is_scheduled_later),
    }


def build_feature_vector(
    feature_names: Iterable[str],
    feature_values: Dict[str, Any],
) -> List[float]:
    """Order feature dictionary values strictly according to feature_names."""
    return [float(feature_values[name]) for name in feature_names]
