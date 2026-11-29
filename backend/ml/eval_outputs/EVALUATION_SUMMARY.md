# XGBoost Wait-Time Prediction (3-Model v2.0.0) — Scientific Evaluation Summary (70 / 15 / 15 Chronological Split)

- **Evaluated At:** `2026-11-28T17:27:44.291268+08:00`
- **Metadata Version:** `2.0.0` (Unified 15-feature schema across all 3 models)
- **Training Hardware:** `device='cuda'` (XGBoost `2.1.1`, `objective='reg:absoluteerror'`, `tree_method='hist'`)
- **Source Dataset:** `hospital_dataset.xls` (sheet `明细`, `92,091` raw rows → `91,984` deduplicated rows → `37,605` prescription-visits)
- **Leakage Controls:** Strict chronological 70/15/15 split without shuffling; smoothed `primary_drug_te` ($m = 20$) and baselines fitted strictly on 70% Train; hyperparameters and early stopping chosen strictly on 15% Val; newest 15% Test held out untouched; predictions clipped to `[2.0, 180.0]` min (Model 0) and `[2.0, 120.0]` min (Models 1B & 2).

---

## 1. Dataset Cleaning & 70 / 15 / 15 Chronological Split Summary

| Stage / Subset | Model 0: `checkin_to_verify` (40 → 70, ALL Pathways) | Model 1B: `checkin_to_compound` (40 → 63, ALL Pathways) | Model 2: `compound_to_verify` (63 → 70, ALL Pathways) |
| --- | --- | --- | --- |
| Eligible visits after timestamp filter | `37,056` (from `37,605` visits) | `25,129` (from `37,605` visits) | `24,957` (from `37,605` visits) |
| Clean rows (same-day target bounds) | **`36,957`** (`1–180m`, median `32.39` min) | **`24,976`** (`1–120m`, median `13.75` min) | **`24,620`** (`1–120m`, median `16.68` min) |
| **Train (70%)** | `25,869` rows (`2025-08-11` → `2026-06-22`) | `17,483` rows (`2025-08-11` → `2026-06-22`) | `17,234` rows (`2025-08-11` → `2026-06-22`) |
| **Validation (15%)** | `5,544` rows (`2026-06-22` → `2026-08-25`) | `3,746` rows (`2026-06-22` → `2026-08-26`) | `3,693` rows (`2026-06-22` → `2026-08-26`) |
| **Test (15%, Untouched)** | `5,544` rows (`2026-08-25` → `2026-11-16`) | `3,747` rows (`2026-08-26` → `2026-11-12`) | `3,693` rows (`2026-08-26` → `2026-11-12`) |

---

## 2. Validation vs. Test Performance & Baseline Comparisons

### Model 0: `checkin_to_verify` (Stage 40 → 70, ALL Pathways, End-to-End)

| Split / Model | MAE (min) | MedAE (min) | RMSE (min) | $R^2$ | Within ±5m | Within ±10m | Within ±15m | >1.5x Alert Rate | MAE Gain vs. Baseline |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| **XGBoost (Val 15%)** | **10.227** | 7.974 | 14.489 | 0.2344 | 33.0% | 60.5% | 78.5% | 11.0% | `+15.12%` vs Global |
| **XGBoost (Test 15%)** | **10.274** | **7.770** | **15.117** | **0.1974** | **33.4%** | **61.7%** | **79.3%** | **10.9%** | **`+13.54%`** / **`+8.54%`** |
| Global Median Baseline (Test 15%) | 11.883 | 9.328 | 16.877 | -0.0003 | 28.1% | 52.5% | 72.1% | 10.9% | — |
| Hour-of-Day Median Baseline (Test 15%) | 11.233 | 8.653 | 16.368 | 0.0591 | 29.9% | 56.1% | 75.3% | 11.1% | — |

### Model 1B: `checkin_to_compound` (Stage 40 → 63, ALL Pathways)

| Split / Model | MAE (min) | MedAE (min) | RMSE (min) | $R^2$ | Within ±5m | Within ±10m | Within ±15m | >1.5x Alert Rate | MAE Gain vs. Baseline |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| **XGBoost (Val 15%)** | **7.421** | 5.062 | 11.696 | 0.2162 | 49.6% | 78.3% | 89.8% | 19.0% | `+19.13%` vs Global |
| **XGBoost (Test 15%)** | **7.174** | **4.870** | **11.142** | **0.2634** | **51.0%** | **79.0%** | **89.7%** | **18.7%** | **`+20.75%`** / **`+15.26%`** |
| Global Median Baseline (Test 15%) | 9.052 | 7.386 | 13.002 | -0.0030 | 34.2% | 69.6% | 88.3% | 20.7% | — |
| Hour-of-Day Median Baseline (Test 15%) | 8.466 | 6.209 | 12.606 | 0.0572 | 40.9% | 73.0% | 87.9% | 20.5% | — |

### Model 2: `compound_to_verify` (Stage 63 → 70, ALL Pathways)

| Split / Model | MAE (min) | MedAE (min) | RMSE (min) | $R^2$ | Within ±5m | Within ±10m | Within ±15m | >1.5x Alert Rate | MAE Gain vs. Baseline |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| **XGBoost (Val 15%)** | **6.491** | 4.980 | 8.845 | 0.2024 | 50.1% | 80.0% | 92.3% | 16.0% | `+13.19%` vs Global |
| **XGBoost (Test 15%)** | **6.258** | **4.865** | **8.455** | **0.1864** | **51.6%** | **81.3%** | **92.9%** | **15.3%** | **`+13.06%`** / **`+8.83%`** |
| Global Median Baseline (Test 15%) | 7.198 | 6.274 | 9.375 | -0.0003 | 41.2% | 75.8% | 93.3% | 15.8% | — |
| Hour-of-Day Median Baseline (Test 15%) | 6.864 | 5.548 | 9.033 | 0.0713 | 45.6% | 77.2% | 92.9% | 15.9% | — |

*Note: MAE Gain on Test shows improvement over Global Median Baseline / Hour-of-Day Median Baseline respectively.*

---

## 3. Top 6 Feature Importances (Normalized Gain %)

| Rank | Model 0 (`checkin_to_verify`) Feature | Gain (%) | Model 1B (`checkin_to_compound`) Feature | Gain (%) | Model 2 (`compound_to_verify`) Feature | Gain (%) |
| :---: | --- | ---: | --- | ---: | --- | ---: |
| 1 | `hour_of_day` | 16.45% | `primary_drug_te` | 23.88% | `hour_of_day` | 23.60% |
| 2 | `primary_drug_te` | 11.32% | `has_ext` | 22.71% | `active_queue_depth` | 11.60% |
| 3 | `mins_to_session_open` | 10.98% | `hour_of_day` | 11.52% | `primary_drug_te` | 11.14% |
| 4 | `has_ext` | 10.89% | `mins_to_session_open` | 8.55% | `pivas_compounding_queue` | 9.35% |
| 5 | `drug_count` | 6.83% | `pivas_waiting_queue` | 7.09% | `pivas_waiting_queue` | 8.30% |
| 6 | `pivas_waiting_queue` | 6.75% | `is_scheduled_later` | 4.46% | `recent_15m_checkins` | 5.06% |

---

## 4. Production Model Footprint & Single-Thread CPU Latency (`nthread=1`, 50 Warm-Up + 1,000 Timed Runs)

| Model Artifact | JSON Size (KB) | Trees | Max Depth | Mean (ms) | P50 (ms) | P95 (ms) | P99 (ms) | Throughput (preds/sec) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `model_checkin_to_verify.json` | 890.84 | 181 | 6 | 0.2261 | 0.1643 | 0.1781 | 0.2752 | 4,423.0 |
| `model_checkin_to_compound.json` | 661.42 | 125 | 6 | 0.1663 | 0.1608 | 0.1844 | 0.2722 | 6,013.6 |
| `model_compound_to_verify.json` | 435.79 | 126 | 5 | 0.1658 | 0.1606 | 0.1781 | 0.2920 | 6,030.9 |

---

## 5. Operational Speedup & Concept Drift Analysis (2025–2026)

- **Chart & CSV Exports:** `backend/ml/eval_outputs/monthly_wait_time_drift.png` and `backend/ml/eval_outputs/monthly_wait_stats.csv`
- **Note on Partial Month:** `2026-11` is a partial month (through mid-month) and is excluded from trend plots.

### 5.1 Same-Season Year-over-Year Speedup (Aug–Oct 2025 vs. Aug–Oct 2026)

| Operational Stage | Aug–Oct 2025 Mean / Median | Aug–Oct 2026 Mean / Median | Mean Speedup | Median Speedup |
| --- | ---: | ---: | ---: | ---: |
| Model 0 (40 -> 70, ALL) | 38.04m / 34.50m | 32.92m / 30.56m | **-13.4%** | **-11.4%** |
| Model 1B (40 -> 63, ALL) | 20.80m / 16.17m | 15.51m / 11.62m | **-25.5%** | **-28.2%** |
| Model 2 (63 -> 70, ALL) | 18.22m / 16.75m | 17.17m / 15.68m | **-5.7%** | **-6.4%** |

### 5.2 Chronological 70 / 15 / 15 Split Distribution Shift

| Model | Train (70%) Mean / Median | Val (15%) Mean / Median | Test (15%) Mean / Median | Train → Test Shift (Mean / Median) |
| --- | ---: | ---: | ---: | ---: |
| Model 0 (checkin_to_verify) | 36.38m / 33.18m | 33.06m / 30.92m | 32.90m / 30.48m | `-9.58%` / `-8.15%` |
| Model 1B (checkin_to_compound) | 18.91m / 14.80m | 15.82m / 11.96m | 15.51m / 11.64m | `-17.98%` / `-21.32%` |
| Model 2 (compound_to_verify) | 18.98m / 17.07m | 18.07m / 16.48m | 16.90m / 15.51m | `-10.96%` / `-9.13%` |

### 5.3 Monthly Wait-Time & Volume Trajectory (`2025-08` → `2026-11`)

| Month | Total Visits | M1B Count (`40→63`) | M0 (`40→70`) Mean / Median (min) | M1B (`40→63`) Mean / Median (min) | M2 (`63→70`) Mean / Median (min) |
| --- | ---: | ---: | ---: | ---: | ---: |
| 2025-08 | 1,400 | 921 | 38.09 / 35.74 | 19.84 / 15.24 | 18.07 / 15.36 |
| 2025-09 | 2,421 | 1,610 | 37.60 / 34.14 | 20.89 / 16.40 | 17.77 / 16.85 |
| 2025-10 | 2,439 | 1,612 | 38.45 / 34.35 | 21.27 / 16.66 | 18.75 / 17.57 |
| 2025-11 | 2,574 | 1,696 | 34.84 / 32.09 | 18.84 / 14.73 | 18.01 / 15.80 |
| 2025-12 | 2,856 | 1,946 | 35.65 / 32.40 | 17.52 / 13.25 | 19.15 / 17.36 |
| 2026-01 | 2,659 | 1,744 | 37.31 / 34.46 | 18.65 / 14.30 | 20.54 / 18.70 |
| 2026-02 | 2,264 | 1,448 | 36.78 / 34.03 | 18.68 / 13.79 | 20.00 / 18.05 |
| 2026-03 | 2,653 | 1,737 | 36.67 / 34.22 | 18.66 / 15.93 | 19.97 / 18.33 |
| 2026-04 | 2,767 | 1,883 | 36.75 / 32.96 | 19.50 / 15.20 | 19.41 / 17.01 |
| 2026-05 | 2,597 | 1,707 | 34.81 / 32.46 | 17.82 / 15.02 | 18.74 / 16.73 |
| 2026-06 | 2,582 | 1,727 | 32.98 / 30.54 | 15.97 / 11.95 | 17.63 / 16.07 |
| 2026-07 | 2,847 | 1,899 | 33.31 / 31.00 | 16.26 / 12.27 | 18.12 / 16.26 |
| 2026-08 | 2,327 | 1,556 | 33.04 / 30.88 | 15.33 / 11.44 | 17.67 / 16.44 |
| 2026-09 | 2,674 | 1,751 | 33.86 / 31.15 | 16.62 / 12.62 | 17.45 / 15.74 |
| 2026-10 | 2,502 | 1,710 | 31.81 / 29.63 | 14.53 / 10.79 | 16.45 / 15.18 |
| 2026-11 * | 43 | 29 | 30.82 / 30.11 | 12.12 / 9.00 | 17.84 / 16.40 |

*\* Partial month (`2026-11`).*

### 5.4 Drift Mitigation Comparison on Untouched 15% Test Set (90-Day Half-Life)

| Model | Training Strategy | MAE (min) | MedAE (min) | Mean Bias (`pred - y`) | Median Bias (`pred - y`) | Within ±5m | Within ±10m |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Model 0 (`checkin_to_verify`) | Unweighted XGBoost (70% Train) | **10.274** | 7.770 | `-0.370m` | `+1.393m` | 33.4% | 61.7% |
| Model 0 (`checkin_to_verify`) | Recency-Weighted XGBoost (70% Train, 90d HL) | **10.253** | 7.791 | `-0.729m` | `+0.947m` | 33.6% | 61.2% |
| Model 0 (`checkin_to_verify`) | Simulated Periodic Retrain (85% Train+Val, 90d HL) | **10.082** | 7.651 | `-1.157m` | `+0.715m` | 34.3% | 62.5% |
| Model 1B (`checkin_to_compound`) | Unweighted XGBoost (70% Train) | **7.174** | 4.870 | `-0.888m` | `+1.200m` | 51.0% | 79.0% |
| Model 1B (`checkin_to_compound`) | Recency-Weighted XGBoost (70% Train, 90d HL) | **7.150** | 4.784 | `-1.238m` | `+1.096m` | 51.9% | 79.7% |
| Model 1B (`checkin_to_compound`) | Simulated Periodic Retrain (85% Train+Val, 90d HL) | **7.020** | 4.398 | `-1.897m` | `+0.456m` | 55.1% | 80.0% |
| Model 2 (`compound_to_verify`) | Unweighted XGBoost (70% Train) | **6.258** | 4.865 | `-0.245m` | `+0.675m` | 51.6% | 81.3% |
| Model 2 (`compound_to_verify`) | Recency-Weighted XGBoost (70% Train, 90d HL) | **6.261** | 4.944 | `-0.382m` | `+0.608m` | 50.3% | 81.6% |
| Model 2 (`compound_to_verify`) | Simulated Periodic Retrain (85% Train+Val, 90d HL) | **6.296** | 4.859 | `-0.471m` | `+0.599m` | 51.1% | 81.6% |
