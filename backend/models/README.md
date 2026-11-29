# XGBoost Wait-Time Models Directory

Place trained XGBoost Booster JSON artifacts and `feature_metadata.json` here (mounted read-only to `/app/models` in Docker Compose) to serve live CPU predictions (`model_source: "xgboost"`):

- `model_checkin_to_verify.json` — Model 0 (`40 -> 70`, ALL pathways, unified 15 canonical features, clip `[2.0, 180.0]` min).
- `model_checkin_to_compound.json` — Model 1B (`40 -> 63`, ALL pathways, unified 15 canonical features, clip `[2.0, 120.0]` min).
- `model_compound_to_verify.json` — Model 2 (`63 -> 70`, ALL pathways, unified 15 canonical features, clip `[2.0, 120.0]` min).
- `feature_metadata.json` — Unified 15-feature schema (`v2.0.0`), smoothed target encoding maps (`primary_drug_te`), `global_mean`, per-stage `clip_range`, model sizes, and 70/15/15 holdout evaluation metrics.

Generate or refresh these files from the host with:

```bash
pip install -r backend/requirements-train.txt
python backend/ml/train_models.py --data backend/data/hospital_dataset.xls --device auto
```

If model files are absent, `backend/ml/predictor.py` automatically falls back to deterministic heuristic estimates (`model_source: "stub"`).
