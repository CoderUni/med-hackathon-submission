# AGENTS.md — Daytime Chemotherapy Infusion Status & Alert System

This file provides essential architectural context, domain rules, ML pipeline contracts, and coding conventions for AI agents working on this repository. Read this completely before making changes.

## 1. Project Context

* **Hackathon Topic:** Topic 5 — Daytime Chemotherapy Infusion Status Management & Early Warning System (`日间化疗输液调配-全流程状态管理与智能预警系统`) for The Fifth Affiliated Hospital of Sun Yat-sen University.

* **Core Goal:** Pure-software, dual-view prototype (mobile-first Patient Web UI + desktop Doctor/Nurse/Pharmacist UI) that eliminates the "black box" wait during chemotherapy IV preparation, models the hospital's real **parallel infusion workflow** (where external self-purchased medications `自备药` / `外购药` ship in parallel immediately upon payment rather than blocking linearly), predicts both **total check-in-to-ready wait (`40 -> 70`)** and **current-step wait (`40 -> 63` / `63 -> 70`)** via 3 lightweight CPU-served XGBoost JSON models, supports `今日输液` vs. `改日输液` (`is_rescheduled`), and proactively alerts staff when elapsed times exceed predicted thresholds.

* **Language Convention:**
  * **UI text & user-facing messages:** Professional Simplified Chinese (`简体中文`).
  * **Code, comments, DB columns, API JSON keys:** English.

* **Data Privacy Mandate (STRICT):** Never commit, store, or display real unprocessed patient PII. Use only anonymized/simulated mock data (`病人号`, masked/optional `姓名` and `身份证`). Raw hospital `.xls`/`.xlsx` datasets and offline evaluation outputs (`ml/eval_outputs/`) stay excluded from Git and Docker images via `.gitignore` and `backend/.dockerignore`.

## 2. Architecture & Docker Compose (4 Containers)

Everything runs via `docker-compose.yml` on port `80` (`http://localhost` locally; configurable via `.env` for DigitalOcean + Cloudflare):

| Service | Container Name | Tech Stack | Role |
| ----- | ----- | ----- | ----- |
| `db` | `med-hackathon-db-1` | `postgres:16-alpine` (volume `pgdata`) | Primary relational database with healthcheck. |
| `backend` | `med-hackathon-backend-1` | Python 3.11, Flask, Flask-SQLAlchemy, `psycopg2-binary`, `flask-cors`, `numpy`, `xgboost==2.1.1` (`TZ=Asia/Shanghai`, mounts `./backend/models:/app/models:ro`) | REST API (`/api/*`), unified 7-step + parallel external-delivery state machine, SLA alert queries, drug catalog API, lightweight 3-model CPU XGBoost inference (`Booster.inplace_predict`). **No training deps (`pandas`, `xlrd`, `openpyxl`, `scikit-learn`, `matplotlib`) inside the container.** |
| `frontend` | `med-hackathon-frontend-1` | React 18, TypeScript, Vite, Tailwind CSS, shadcn/ui, Lucide, React Router v6, TanStack Query v5, `qrcode.react`, Nginx | Single SPA serving both Doctor desktop views and Patient mobile views (`nginx.conf` uses `try_files $uri $uri/ /index.html`). |
| `traefik` | `med-hackathon-traefik-1` | `traefik:v3.2` (`traefik.yml` + `dynamic.yml` file provider) | Reverse proxy routing `/api` -> `backend:5000` and `/` -> `frontend:80`. |

## 3. Key Files Map

* **Root / Infra:** `docker-compose.yml`, `traefik.yml`, `dynamic.yml`, `.env.example`, `.gitignore`, `README.md`, `agents.md`

* **Backend (`backend/`):**
  * `models.py` — SQLAlchemy models:
    * `Prescription` (`prescriptions`): `CheckConstraint` enforcing `pathway IN ('IN_HOUSE', 'EXTERNAL', 'BOTH')` and `external_delivery_status IN ('NOT_APPLICABLE', 'PENDING_PAYMENT', 'DELIVERING', 'ARRIVED', 'PRE_ARRANGED')`, plus `external_arrived_at`, `is_rescheduled` (`今日输液` vs. `改日输液`), dual wait predictions (`predicted_total_wait_mins` + `predicted_wait_mins`), and post-issue edit fields (`is_prescription_edited`, `prescription_edited_at`, `edit_summary`).
    * `PrescriptionItem` (`prescription_items`)
    * `ProgressLog` (`progress_logs`): `action_type IN ('ADVANCE', 'UNDO', 'EDIT', 'DELIVERY')`.
    * `PatientNotification` (`patient_notifications`): `event_type IN ('ADVANCE', 'UNDO', 'EDIT', 'DELIVERY', 'DELAY')`, structured `card_payload` (JSON key-value rows, `external_tip`, `volume_tip`, `delay_reason`, `predicted_total_wait_mins`) serialized via `to_dict()`, and `is_read` status for simulated WeChat Official Account push cards.
  * `init_db.py` & `seed.py` — Auto-creates tables and seeds 7 anonymized mock prescriptions showcasing the parallel workflow (zero legacy `51`/`52`/`53` stages): `RX20261126001` (`0103598205` 李秀英, `BOTH`, stage `40`, `DELIVERING`, live dual ETAs), `RX20261126002` (`0103598318` 王芳, `BOTH`, stage `63`, `ARRIVED`, overdue), `RX20261126003` (`0103598101` 张建国, `IN_HOUSE`, stage `63`, overdue), `RX20261126004` (`0103598509` 刘桂兰, `EXTERNAL`, `is_rescheduled=True`, stage `40`, `PRE_ARRANGED`), `RX20261126005` (`0103598614` 周建平, `IN_HOUSE`, stage `40`), `RX20261126006` (`0103598422` 陈明华, `IN_HOUSE`, stage `70`), and `RX20261126007` (`0103598777` 赵敏, `BOTH`, `750 ml`, stage `30`, `DELIVERING`), plus realistic chronological `is_read=True` WeChat push history matching each patient's stage (omitting stage-30 review and stage-63 compounding notifications).
  * `checkin_policy.py` — Pure-Python stdlib daytime chemotherapy check-in hours & afternoon IV fluid volume cutoff engine (`TZ=Asia/Shanghai`, contact phone `0756-2526675`).
  * `workflow.py` — Unified 7-step main clinical timeline (`[10, 20, 30, 40, 63, 70, 80]`) + parallel `external_delivery_status` track, `20 -> 30` auto-delivery trigger (`PENDING_PAYMENT -> DELIVERING`), `30 -> 20` undo rollback, `40 -> 63` auto-arrival, `update_external_delivery()` (`DELIVERING <-> ARRIVED`), dual XGBoost prediction triggers at `40` and `63` for all pathways, `compute_queue_features()` counting all stage-40 orders across all pathways, post-issue `edit_prescription()` reconciliation (`63/70 -> 40` + `DELIVERING` when adding external drugs), and hospital-aligned WeChat `PatientNotification` triggers.
  * `routes.py` — All 15 `/api/*` endpoints, including `POST /api/prescriptions/<id>/external-delivery`, `is_rescheduled` on `POST`/`PUT /api/prescriptions`, `POST /api/predict` supporting all 3 stages (`checkin_to_verify`, `checkin_to_compound`, `compound_to_verify`), `GET /api/drugs/catalog`, `?sim_time=` demo clock override, and `POST /api/checkin-policy/evaluate`.
  * `tests/test_regressions.py` — Backend regression test suite (19/19 passing inside container).
  * `ml/features.py` — Shared pure-Python stdlib feature extractor defining `UNIFIED_FEATURES` (15 features) and `STAGE_CLIP_RANGES` for 100% training-serving parity.
  * `ml/train_models.py`, `ml/analyze_drift.py`, `ml/build_drug_catalog.py`, `requirements-train.txt` — Offline CUDA GPU training pipeline for all 3 models (70/15/15 chronological evaluation, 90-day half-life drift mitigation benchmark, monthly drift chart/CSV, and drug catalog exporter).
  * `ml/predictor.py` — Lightweight CPU `WaitTimePredictor` loading all 3 `.json` models (`model_checkin_to_verify.json`, `model_checkin_to_compound.json`, `model_compound_to_verify.json`) + `feature_metadata.json` (`v2.0.0`) via `xgboost.Booster` (`device="cpu"`, `nthread=1`, `inplace_predict`) with deterministic stub fallback.
  * `models/` — Exported `.json` artifacts mounted read-only into `/app/models` (each model `< 1 MB`): `model_checkin_to_verify.json`, `model_checkin_to_compound.json`, `model_compound_to_verify.json`, `feature_metadata.json` (`v2.0.0`), and `drug_catalog.json` (298 entries).

* **Frontend (`frontend/src/`):**
  * `types/prescription.ts` — Shared TypeScript interfaces including `Pathway`, `ExternalDeliveryStatus`, `Prescription` (with `external_delivery_status`, `external_arrived_at`, `is_rescheduled`, `predicted_total_wait_mins`), `PatientNotification` (including `'DELIVERY'`), `CheckinEligibility`, and `HealthResponse`.
  * `utils/checkinPolicy.ts` & `utils/drugCatalog.ts` — Frontend check-in policy mirror and hospital drug catalog auto-classification helpers (`Rules A–D`).
  * `constants/stageStyles.ts` — Unified 7-step `MAIN_STAGE_SEQUENCE` (`[10, 20, 30, 40, 63, 70, 80]`), actor-based styling (`STAFF`, `PATIENT`, `COMPLETED`), `PATHWAY_STYLES`, and `EXTERNAL_DELIVERY_STYLES`.
  * `api/client.ts` & `hooks/usePrescriptions.ts` — Centralized API client and TanStack Query v5 hooks, including `updateExternalDeliveryStatus` / `useUpdateExternalDelivery()`.
  * `components/WorkflowStepper.tsx` — Renders the clean 7-step vertical timeline for `IN_HOUSE` and the non-linear **2-column parallel branch diagram** (`就诊主线 30 -> 40` alongside `院外药房并行配送`, converging at `汇合进入调配` into `63 -> 70 -> 80`) for `EXTERNAL` and `BOTH`.
  * `components/DoctorLayout.tsx`, `components/AutocompleteInput.tsx`, `components/SimTimeSelector.tsx`, `components/EditPrescriptionModal.tsx` — Shared sidebar (with 3-model XGBoost status), drug combobox, `?sim_time=` demo clock switcher, and post-issue prescription editor (with `今日输液` / `改日输液` toggle and `63/70 -> 40` rollback preview).
  * `pages/DoctorDashboardPage.tsx` (`/doctor/dashboard`) — 7-step segmented progress bar, `总预估 XXm` + `本环节 XXm` display, teal `改日输液` pill, inline parallel delivery control (`外购药配送中` + `确认到院` / `✓ 自备药已检收` + undo), `仅看医护待办` toggle, `模拟时段` switcher, `编辑处方`, Advance/Undo, `+30m` delay simulator, and QR modal.
  * `pages/DoctorPrescribePage.tsx` (`/doctor/prescribe`) — `今日输液` vs. `改日输液（择期用药）` segmented toggle synced with `medication_date` and `设为下一工作日择期用药`, drug autosuggest with auto-classification, live fluid volume cutoff warning, and QR generator.
  * `pages/DoctorNotificationsPage.tsx` (`/doctor/notifications`) — Multiplier toggle (`1.0x / 1.2x / 1.5x / 2.0x`), severity-sorted overdue list (powered by `predicted_wait_mins`), exception note & acknowledge action.
  * `pages/PatientLookupPage.tsx` (`/patient`), `pages/PatientStatusPage.tsx` (`/patient/:patientId`), & `components/wechat/` (`WeChatNotificationCard.tsx`, `WeChatBottomSheet.tsx`, `ProgressDetailSheet.tsx`, `CheckinNoticeSheet.tsx`, `HospitalInfoSheet.tsx`) — Authentic mobile-first **WeChat Official Account (`微信公众号`)** simulated chat push interface modeled after `中山大学附属第五医院` (`#EDEDED` chronological feed, structured template cards, live 3s push slide-in with `#07C160` highlight ring, 3-tab bottom menu `输液进度` | `报到须知` | `医院信息` + keyboard-toggled `模拟时段` helper, and progressive-disclosure bottom sheets surfacing dual XGBoost ETAs, 2-column parallel `WorkflowStepper`, 药品明细, and afternoon volume cutoffs).

## 4. Non-Negotiable Domain & Code Conventions

### A. Uniform Frontend State Management
* **Server state:** MUST use **TanStack Query (React Query) v5** via `usePrescriptions.ts` (`useQuery` with `refetchInterval: 3000`; `staleTime: Infinity` for `drug-catalog`; `useMutation` invalidating `["prescriptions"]`, `["patient"]`, `["notifications"]`).
* **Local UI state:** Use React `useState` / `useRef` ONLY for ephemeral inputs, dropdowns, modals, and transient toasts/row highlights.
* **Forbidden:** Do NOT add Redux, Zustand, or raw `useEffect` data-fetching calls.

### B. Unified 7-Step Main Timeline + Parallel External-Delivery Track
All 3 pathways (`IN_HOUSE`, `EXTERNAL`, `BOTH`) share the exact same 7-step main clinical timeline (`[10, 20, 30, 40, 63, 70, 80]`):

| `progress_id` | Stage Name (Chinese) | Actor Type | Milestone Timestamp | Dual Wait-Time Prediction Rules (ALL Pathways) |
| ----- | ----- | ----- | ----- | ----- |
| `10` | 医生开医嘱 | `STAFF` (Solid Blue) | — | Both `NULL` |
| `20` | 患者缴费（院内/院外同步结算） | `PATIENT` (Dashed Gray) | — | Both `NULL` (`20 -> 30` triggers `PENDING_PAYMENT -> DELIVERING`) |
| `30` | 药师处方审核 | `STAFF` (Solid Indigo) | — | Both `NULL` |
| `40` | 患者报到 / 打印输液标签 | `STAFF` (Solid Cyan) | `checkin_time` | **`predicted_total_wait_mins`** via `checkin_to_verify` (`40 -> 70`); **`predicted_wait_mins`** via `checkin_to_compound` (`40 -> 63`) |
| `63` | 输液调配 | `STAFF` (Solid Teal) | `compounding_time` | Keep `predicted_total_wait_mins` intact (fallback if null); **`predicted_wait_mins`** via `compound_to_verify` (`63 -> 70`). Auto-marks `ARRIVED` if still delivering. |
| `70` | 成品输液复核与送达 | `STAFF` (Solid Sky) | `verification_time` | Both `NULL` |
| `80` | 患者用药 | `COMPLETED` (Solid Emerald) | `signoff_time` | Both `NULL` |

* **Parallel `external_delivery_status` Track:**
  * `IN_HOUSE` -> `NOT_APPLICABLE`.
  * `EXTERNAL` / `BOTH` + `is_rescheduled == True` -> `PRE_ARRANGED` (`改日输液·已备药`; no same-day delivery wait).
  * `EXTERNAL` / `BOTH` + `is_rescheduled == False` -> starts `PENDING_PAYMENT`, auto-advances to `DELIVERING` on `20 -> 30`, can be toggled `DELIVERING <-> ARRIVED` at any stage `< 63` via `POST /api/prescriptions/<id>/external-delivery`, and auto-marks `ARRIVED` upon entering `63`.
* **External-Drug Patient Alert:** `has_pending_external_alert` triggers when any prescription under `patient_no` has `pathway in ('EXTERNAL', 'BOTH')`, `external_delivery_status in ('PENDING_PAYMENT', 'DELIVERING')`, and `progress_id < 63`.

### C. Post-Issue Editing (`PUT /api/prescriptions/<id>`)
* Accepts `{ items, medication_date?, edit_note?, is_rescheduled? }`.
* Reconciles `external_delivery_status` cleanly; if an `IN_HOUSE` prescription at `63` or `70` adds external drugs, rolls `progress_id` back to `40`, clears `compounding_time`/`verification_time`, sets `external_delivery_status` to `DELIVERING` (or `PRE_ARRANGED`), and recalculates both XGBoost ETAs.

### D. Patient WeChat Push Notification Rules (`backend/workflow.py`)
* **Structured `card_payload`:** Each pushed `PatientNotification` persists structured `rows` (`label`, `value`, optional `highlight`), optional `external_tip`, optional `volume_tip`, and optional `predicted_total_wait_mins` / `estimated_ready_time`.
* **Exact Hospital Trigger Matrix:**
  * `10 -> 20`: Push **`门诊待缴费通知`** (`就诊号`, `姓名`, `处方号`, `就诊日期`, `就诊科室`; includes concise `院外药房服务台` `external_tip` when `pathway in ('EXTERNAL', 'BOTH')`, plus optional `volume_tip` when `requires_reschedule` is true).
  * `20 -> 30`: Push **`门诊缴费成功通知`** (never mentions `处方审核` / `审方`).
  * `30 -> 40`: Push **`已报到成功通知`** with live XGBoost `预计总等待` & `预计可输液` (plus `改日输液（自备药已备妥，免等送药）` when `is_rescheduled` with external drugs; never mentions pharmacist review/approval).
  * `40 -> 63`: **SILENT** (zero notification created; live remaining ETA is silently available inside the `查看详情` / `输液进度` bottom sheet).
  * `63 -> 70`: Push **`药品配送通知`**.
  * `70 -> 80`: Push **`输液完成通知`**.
  * `EDIT`: Push **`处方变更通知`** with `edit_summary` (and updated `预计总等待` if checked in).
  * `DELIVERY`: Push **`自备药到院通知`** only when `status == 'ARRIVED'` (reverting to `'DELIVERING'` is **SILENT**).
  * `UNDO`: Push **`进度撤回通知`** (`event_type='UNDO'`) with `撤回详情` (`已从「...」撤回至「...」`), recalculated `预计总等待` when reverting to stage `40`, and `温馨提示`.
  * `DELAY` (`/doctor/notifications` -> `POST /api/notifications/<id>/acknowledge`): Persists `alert_acknowledged = true` and `exception_note`, and pushes **`用药进度延迟提醒`** (`event_type='DELAY'`) with `当前环节`, amber-highlighted `延迟原因` (or polite clinical fallback if blank), and `温馨提示` to the patient WeChat feed.

## 5. REST API Contract (`/api/...`)

 1. `GET /api/health` — DB status + 3-model XGBoost status (`model_source: "xgboost"`, `metadata_version: "2.0.0"`, `models_loaded`, `model_files`, `model_sizes_kb`, metrics).
 2. `GET /api/drugs/catalog` — Dataset-backed formulary (`298` entries) from `/app/models/drug_catalog.json`.
 3. `GET /api/prescriptions` — Filters: `status`, `q`, `pathway`, `multiplier`, `sim_time`. Serializes `external_delivery_status`, `external_arrived_at`, `is_rescheduled`, `predicted_total_wait_mins`, `predicted_wait_mins`, `volume_ml`, edit fields, and `checkin_eligibility`.
 4. `POST /api/prescriptions` — Creates a unified prescription accepting optional `is_rescheduled` (auto-defaults to `medication_date > shanghai_today()`).
 5. `PUT /api/prescriptions/<id>` — Post-issue edit accepting `items`, `medication_date`, `edit_note`, `is_rescheduled`.
 6. `POST /api/prescriptions/<id>/external-delivery` — Toggles `{ "status": "ARRIVED" | "DELIVERING" }` for `EXTERNAL`/`BOTH` orders with `progress_id < 63`, logging `'DELIVERY'` and creating a `PatientNotification`.
 7. `GET /api/patients/<patient_no>` — Optional `?sim_time=`; returns patient prescriptions, `has_pending_external_alert`, `pending_external_drugs`, `has_edited_prescription`, `show_checkin_notice`, `checkin_eligibility`, `notifications`, and `unread_notification_count`.
 8. `POST /api/patients/<patient_no>/notifications/read` — Marks specific or all patient notifications read.
 9. `POST /api/prescriptions/<id>/advance` — Advances main timeline, syncs parallel external delivery, updates dual predictions, logs `ADVANCE`, creates `PatientNotification`.
10. `POST /api/prescriptions/<id>/undo` — Reverts main timeline, rolls back `30 -> 20` delivery if needed, clears rolled-back milestones, recalculates/clears dual predictions, logs `UNDO`, creates `PatientNotification`.
11. `POST /api/prescriptions/<id>/simulate-delay` — Demo helper shifting `step_entered_at` back by `minutes` (default `30`).
12. `GET /api/notifications?multiplier=1.5` — Prioritized overdue prescriptions (compared against `predicted_wait_mins * multiplier`).
13. `POST /api/notifications/<id>/acknowledge` — Stores `exception_note`, sets `alert_acknowledged = true`, and pushes a `DELAY` (`用药进度延迟提醒`) WeChat notification to the patient.
14. `POST /api/predict` — Direct inference accepting `stage` (`checkin_to_verify` | `checkin_to_compound` | `compound_to_verify`) and optional `is_rescheduled` / `has_ext`.
15. `POST /api/checkin-policy/evaluate` — Evaluates `{ items, sim_time, has_external }`.

## 6. 3-Model XGBoost Pipeline & Lightweight CPU Serving (`v2.0.0`)

Trained on CUDA GPU (`XGBoost 2.1.1`, `objective="reg:absoluteerror"`, `tree_method="hist"`) on `backend/data/hospital_dataset.xls` (sheet `明细`, `92,091` raw rows -> `37,605` prescription-visits) using one **Unified 15-Feature Schema (`UNIFIED_FEATURES`)**:
`pivas_waiting_queue`, `pivas_compounding_queue`, `active_queue_depth`, `recent_15m_checkins`, `hour_of_day`, `mins_to_session_open`, `day_of_week`, `drug_count`, `n_non_base`, `has_powder`, `has_mab`, `has_sterile_water`, `is_scheduled_later`, `has_ext`, `primary_drug_te`.

| Model Artifact (ALL Pathways) | Clean Rows | Clip (min) | Test (15%) MAE | Improvement vs. Global / Hourly | Within ±10m / ±15m | JSON Size | Trees (Depth) | CPU 1-Row Mean (P99) |
| ----- | ---: | :---: | ---: | :---: | :---: | ---: | :---: | :---: |
| `model_checkin_to_verify.json` (`40 -> 70`) | `36,957` | `[2, 180]` | `10.274m` | `+13.54%` / `+8.54%` | `61.7%` / `79.3%` | `890.84 KB` | `181` (`6`) | `0.226 ms` (`0.275 ms`) |
| `model_checkin_to_compound.json` (`40 -> 63`) | `24,976` | `[2, 120]` | `7.174m` | `+20.75%` / `+15.26%` | `79.0%` / `89.7%` | `661.42 KB` | `125` (`6`) | `0.166 ms` (`0.272 ms`) |
| `model_compound_to_verify.json` (`63 -> 70`) | `24,620` | `[2, 120]` | `6.258m` | `+13.06%` / `+8.83%` | `81.3%` / `92.9%` | `435.79 KB` | `126` (`5`) | `0.166 ms` (`0.292 ms`) |

* **CPU Serving:** Served inside Flask via `xgboost.Booster` (`device="cpu"`, `nthread=1`, `inplace_predict`) with `./backend/models` mounted read-only at `/app/models`.

## 7. Common Commands

```bash
# Train / retrain all 3 lightweight XGBoost models + drift reports + drug catalog on CUDA GPU
python backend/ml/train_models.py --data backend/data/hospital_dataset.xls --device auto

# Reset DB volume cleanly and rebuild all 4 containers
docker compose down -v && docker compose up --build -d

# Run backend unit tests inside container
docker compose exec -T backend python -m unittest discover -s tests -v

# Verify health, prescriptions, and drug catalog
curl http://localhost/api/health
curl "http://localhost/api/prescriptions?status=all"
curl http://localhost/api/drugs/catalog
```
