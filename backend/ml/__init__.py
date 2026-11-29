from .features import (
    MODEL_1B_FEATURES,
    MODEL_2_FEATURES,
    STAGE_FEATURES,
    extract_drug_features,
    extract_time_features,
)

__all__ = [
    "MODEL_1B_FEATURES",
    "MODEL_2_FEATURES",
    "STAGE_FEATURES",
    "WaitTimePredictor",
    "extract_drug_features",
    "extract_time_features",
    "get_predictor",
]


def __getattr__(name: str):
    if name in ("WaitTimePredictor", "get_predictor"):
        from . import predictor

        return getattr(predictor, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
