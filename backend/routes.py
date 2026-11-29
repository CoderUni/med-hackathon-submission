import json
import random
from math import isfinite
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from flask import Blueprint, current_app, jsonify, request
from sqlalchemy import or_, text
from werkzeug.exceptions import BadRequest

from checkin_policy import (
    compute_prescription_volume_ml,
    evaluate_checkin_eligibility,
    resolve_eval_time,
)
from ml.predictor import get_predictor
from models import (
    PatientNotification,
    Prescription,
    PrescriptionItem,
    ProgressLog,
    db,
    utc_now,
)
from workflow import (
    EXT_DELIVERY_DELIVERING,
    EXT_DELIVERY_PENDING_PAYMENT,
    PATHWAY_BOTH,
    PATHWAY_EXTERNAL,
    PATHWAY_IN_HOUSE,
    PATHWAY_LABELS,
    VALID_PATHWAYS,
    advance_prescription,
    compute_initial_external_delivery_status,
    compute_queue_features,
    create_patient_notification,
    edit_prescription,
    get_next_stage,
    get_pathway_stages_meta,
    get_prev_stage,
    get_stage_guidance,
    get_stage_name,
    get_stage_short_name,
    shanghai_today,
    undo_prescription,
    update_external_delivery,
)

api_bp = Blueprint("api", __name__, url_prefix="/api")

_DRUG_CATALOG_CACHE: Dict[str, Tuple[int, Dict[str, Any]]] = {}

_FALLBACK_SEEDED_DRUGS: List[Tuple[str, str, bool, int]] = [
    ("0.9%氯化钠注射液（100ml中选）", "100ml/袋", False, 2),
    ("0.9%氯化钠注射液（250ml中选）", "250ml/袋", False, 1),
    ("5%葡萄糖注射液（250ml）", "250ml/袋", False, 1),
    ("紫杉醇注射液（白蛋白结合型）", "100mg/瓶", False, 1),
    ("顺铂注射液", "30mg/支", False, 1),
    ("奥沙利铂注射液（艾恒）", "50mg/瓶", False, 1),
    ("培美曲塞二钠（力比泰）", "500mg/瓶", False, 1),
    ("(自备)特瑞普利单抗注射液（80mg拓益）", "80mg/支", True, 1),
    ("(自备)帕博利珠单抗注射液（可瑞达）", "100mg/4ml", True, 1),
    ("(自备)贝伐珠单抗注射液（安维汀）", "100mg/4ml", True, 1),
    ("(自备)信迪利单抗注射液（达伯舒）", "100mg/10ml", True, 1),
]


def _normalize_search_text(text_val: str) -> str:
    return (
        text_val.strip()
        .replace("（", "(")
        .replace("）", ")")
        .lower()
    )


def _build_fallback_drug_catalog() -> Dict[str, Any]:
    entries = [
        {
            "drug_name": drug_name,
            "specification": spec,
            "is_external": is_ext,
            "count": count,
        }
        for drug_name, spec, is_ext, count in _FALLBACK_SEEDED_DRUGS
    ]
    specifications: List[str] = []
    for entry in entries:
        spec = entry["specification"]
        if spec and spec not in specifications:
            specifications.append(spec)
    return {
        "version": "1.0.0-fallback",
        "generated_at": None,
        "total_entries": len(entries),
        "entries": entries,
        "specifications": specifications,
    }


def _load_drug_catalog(model_dir: Optional[str]) -> Dict[str, Any]:
    base_dir = Path(model_dir or "/app/models")
    catalog_path = base_dir / "drug_catalog.json"
    cache_key = str(catalog_path)

    if not catalog_path.is_file():
        return _build_fallback_drug_catalog()

    try:
        mtime_ns = catalog_path.stat().st_mtime_ns
        cached = _DRUG_CATALOG_CACHE.get(cache_key)
        if cached is not None and cached[0] == mtime_ns:
            return cached[1]

        with catalog_path.open("r", encoding="utf-8") as fh:
            data = json.load(fh)
        if not isinstance(data, dict) or not isinstance(data.get("entries"), list):
            return _build_fallback_drug_catalog()

        entries = data["entries"]
        specifications = data.get("specifications")
        if not isinstance(specifications, list):
            seen_specs: List[str] = []
            for entry in entries:
                spec = str(entry.get("specification") or "").strip()
                if spec and spec not in seen_specs:
                    seen_specs.append(spec)
            specifications = seen_specs

        catalog = {
            "version": data.get("version", "1.0.0"),
            "generated_at": data.get("generated_at"),
            "total_entries": int(data.get("total_entries", len(entries))),
            "entries": entries,
            "specifications": specifications,
        }
        _DRUG_CATALOG_CACHE[cache_key] = (mtime_ns, catalog)
        return catalog
    except (OSError, ValueError, TypeError):
        return _build_fallback_drug_catalog()


@api_bp.errorhandler(BadRequest)
def invalid_request(error):
    return jsonify({"error": error.description}), 400


def _json_body() -> Dict[str, Any]:
    if not request.get_data():
        return {}
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        raise BadRequest("请求体必须是有效的 JSON 对象")
    return data


def _text_field(data: dict, key: str, max_length: Optional[int] = None) -> str:
    value = data.get(key)
    if value is None:
        return ""
    if not isinstance(value, str):
        raise BadRequest(f"{key} 必须为字符串")
    value = value.strip()
    if max_length is not None and len(value) > max_length:
        raise BadRequest(f"{key} 不能超过 {max_length} 个字符")
    return value


def _iso(dt: Optional[datetime]) -> Optional[str]:
    if dt is None:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.isoformat()


def _compute_elapsed_mins(prescription: Prescription, now: datetime) -> float:
    entered = prescription.step_entered_at
    if entered is None:
        return 0.0
    if entered.tzinfo is None:
        entered = entered.replace(tzinfo=timezone.utc)
    diff = (now - entered).total_seconds() / 60.0
    return round(max(0.0, diff), 1)


def _serialize_prescription(
    prescription: Prescription,
    multiplier: float = 1.5,
    checkin_eligibility: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    now = utc_now()
    elapsed_mins = _compute_elapsed_mins(prescription, now)
    pred = prescription.predicted_wait_mins
    is_completed = prescription.progress_id == 80
    threshold_mins = round(pred * multiplier, 1) if pred is not None else None
    is_overdue = bool(
        not is_completed
        and pred is not None
        and pred > 0
        and elapsed_mins > pred * multiplier
    )
    overdue_ratio = (
        round(elapsed_mins / (pred * multiplier), 2)
        if (not is_completed and pred is not None and pred > 0)
        else 0.0
    )

    next_stage = get_next_stage(prescription.pathway, prescription.progress_id)
    prev_stage = get_prev_stage(prescription.pathway, prescription.progress_id)
    volume_ml = compute_prescription_volume_ml(prescription.items)

    payload: Dict[str, Any] = {
        "id": prescription.id,
        "prescription_no": prescription.prescription_no,
        "patient_no": prescription.patient_no,
        "patient_name": prescription.patient_name,
        "id_card": prescription.id_card,
        "medication_date": (
            prescription.medication_date.isoformat()
            if prescription.medication_date
            else None
        ),
        "pathway": prescription.pathway,
        "pathway_label": PATHWAY_LABELS.get(prescription.pathway, prescription.pathway),
        "progress_id": prescription.progress_id,
        "external_delivery_status": prescription.external_delivery_status,
        "external_arrived_at": _iso(prescription.external_arrived_at),
        "is_rescheduled": bool(prescription.is_rescheduled),
        "stage_name": get_stage_name(prescription.progress_id),
        "stage_short_name": get_stage_short_name(prescription.progress_id),
        "next_step_guidance": get_stage_guidance(
            prescription.pathway, prescription.progress_id
        ),
        "next_progress_id": next_stage,
        "next_stage_name": get_stage_name(next_stage) if next_stage else None,
        "prev_progress_id": prev_stage,
        "can_advance": next_stage is not None,
        "can_undo": prev_stage is not None,
        "is_completed": is_completed,
        "pathway_stages": get_pathway_stages_meta(prescription.pathway),
        "step_entered_at": _iso(prescription.step_entered_at),
        "checkin_time": _iso(prescription.checkin_time),
        "compounding_time": _iso(prescription.compounding_time),
        "verification_time": _iso(prescription.verification_time),
        "signoff_time": _iso(prescription.signoff_time),
        "predicted_total_wait_mins": prescription.predicted_total_wait_mins,
        "predicted_wait_mins": pred,
        "elapsed_mins": elapsed_mins,
        "threshold_mins": threshold_mins,
        "is_overdue": is_overdue,
        "overdue_ratio": overdue_ratio,
        "alert_acknowledged": prescription.alert_acknowledged,
        "exception_note": prescription.exception_note,
        "is_prescription_edited": bool(prescription.is_prescription_edited),
        "prescription_edited_at": _iso(prescription.prescription_edited_at),
        "edit_summary": prescription.edit_summary,
        "volume_ml": volume_ml,
        "created_at": _iso(prescription.created_at),
        "updated_at": _iso(prescription.updated_at),
        "items": [
            {
                "id": item.id,
                "drug_name": item.drug_name,
                "specification": item.specification,
                "is_external": item.is_external,
            }
            for item in prescription.items
        ],
    }
    if checkin_eligibility is not None:
        payload["checkin_eligibility"] = checkin_eligibility
    return payload


def _serialize_patient_notification(notif: PatientNotification) -> Dict[str, Any]:
    return notif.to_dict()


def _generate_unique_prescription_no() -> str:
    prefix = datetime.now().strftime("RX%Y%m%d")
    for _ in range(20):
        candidate = f"{prefix}{random.randint(1000, 9999)}"
        exists = Prescription.query.filter_by(prescription_no=candidate).first()
        if exists is None:
            return candidate
    return f"{prefix}{int(utc_now().timestamp() * 1000) % 100000}"


@api_bp.route("/health", methods=["GET"])
def health_check():
    db_ok = True
    db_error = None
    try:
        db.session.execute(text("SELECT 1"))
    except Exception as exc:
        db_ok = False
        db_error = str(exc)

    predictor = get_predictor(current_app.config.get("MODEL_DIR"))
    predictor_status = predictor.status()
    status_code = 200 if db_ok else 503
    payload: Dict[str, Any] = {
        "status": "ok" if db_ok else "degraded",
        "database": "connected" if db_ok else f"error: {db_error}",
        "model_source": predictor_status["model_source"],
        "predictor": predictor_status,
    }
    return jsonify(payload), status_code


@api_bp.route("/drugs/catalog", methods=["GET"])
def get_drug_catalog():
    catalog = _load_drug_catalog(current_app.config.get("MODEL_DIR"))
    q_raw = (request.args.get("q") or "").strip()
    if not q_raw:
        return jsonify(catalog)

    q_norm = _normalize_search_text(q_raw)
    filtered_entries = [
        entry
        for entry in catalog["entries"]
        if q_norm in _normalize_search_text(str(entry.get("drug_name", "")))
        or q_norm in _normalize_search_text(str(entry.get("specification", "")))
    ]
    filtered_specs: List[str] = []
    for entry in filtered_entries:
        spec = str(entry.get("specification") or "").strip()
        if spec and spec not in filtered_specs:
            filtered_specs.append(spec)
    for spec in catalog["specifications"]:
        if q_norm in _normalize_search_text(str(spec)) and spec not in filtered_specs:
            filtered_specs.append(spec)

    return jsonify(
        {
            "version": catalog["version"],
            "generated_at": catalog["generated_at"],
            "total_entries": len(filtered_entries),
            "entries": filtered_entries,
            "specifications": filtered_specs,
        }
    )


@api_bp.route("/prescriptions", methods=["GET"])
def list_prescriptions():
    status = request.args.get("status", "all").lower()
    q = (request.args.get("q") or "").strip()
    pathway = (request.args.get("pathway") or "").strip().upper()
    try:
        multiplier = float(request.args.get("multiplier", "1.5"))
        if not isfinite(multiplier) or multiplier <= 0:
            multiplier = 1.5
    except ValueError:
        multiplier = 1.5

    query = Prescription.query

    if status == "pending":
        query = query.filter(Prescription.progress_id < 80)
    elif status == "completed":
        query = query.filter(Prescription.progress_id == 80)

    if pathway in VALID_PATHWAYS:
        query = query.filter(Prescription.pathway == pathway)

    if q:
        like_pattern = f"%{q}%"
        query = query.filter(
            or_(
                Prescription.prescription_no.ilike(like_pattern),
                Prescription.patient_no.ilike(like_pattern),
                Prescription.patient_name.ilike(like_pattern),
                Prescription.items.any(
                    PrescriptionItem.drug_name.ilike(like_pattern)
                ),
            )
        )

    rows = query.order_by(Prescription.created_at.desc(), Prescription.id.desc()).all()

    eval_dt = resolve_eval_time(request.args.get("sim_time"))
    pre_checkin_patients = {
        row.patient_no for row in rows if row.progress_id < 40
    }
    visit_totals: Dict[Tuple[str, Optional[date]], Tuple[int, bool]] = {}
    if pre_checkin_patients:
        active_peer_rows = Prescription.query.filter(
            Prescription.patient_no.in_(pre_checkin_patients),
            Prescription.progress_id < 80,
        ).all()
        for peer in active_peer_rows:
            key = (peer.patient_no, peer.medication_date)
            cur_vol, cur_ext = visit_totals.get(key, (0, False))
            visit_totals[key] = (
                cur_vol + compute_prescription_volume_ml(peer.items),
                cur_ext or peer.pathway in (PATHWAY_EXTERNAL, PATHWAY_BOTH),
            )

    serialized_rows: List[Dict[str, Any]] = []
    for row in rows:
        eligibility = None
        if row.progress_id < 40:
            key = (row.patient_no, row.medication_date)
            total_vol, has_ext = visit_totals.get(
                key,
                (
                    compute_prescription_volume_ml(row.items),
                    row.pathway in (PATHWAY_EXTERNAL, PATHWAY_BOTH),
                ),
            )
            eligibility = evaluate_checkin_eligibility(
                total_vol, eval_dt, has_external=has_ext
            )
        serialized_rows.append(
            _serialize_prescription(
                row, multiplier=multiplier, checkin_eligibility=eligibility
            )
        )

    return jsonify(
        {
            "prescriptions": serialized_rows,
            "count": len(rows),
        }
    )


@api_bp.route("/prescriptions", methods=["POST"])
def create_prescription():
    data = _json_body()
    patient_no = _text_field(data, "patient_no", 64)
    patient_name = _text_field(data, "patient_name", 100) or None
    id_card = _text_field(data, "id_card", 32) or None
    med_date_raw = _text_field(data, "medication_date", 10)
    raw_items = data.get("items") or []

    if not patient_no:
        return jsonify({"error": "病人号 (patient_no) 不能为空"}), 400
    if not isinstance(raw_items, list) or len(raw_items) == 0:
        return jsonify({"error": "请至少添加一种药品"}), 400

    today_sh = shanghai_today()
    med_date = today_sh
    if med_date_raw:
        try:
            med_date = date.fromisoformat(med_date_raw)
        except ValueError:
            return jsonify({"error": "用药日期格式无效，应为 YYYY-MM-DD"}), 400

    raw_is_rescheduled = data.get("is_rescheduled")
    if raw_is_rescheduled is not None and not isinstance(raw_is_rescheduled, bool):
        raise BadRequest("is_rescheduled 必须为布尔值 true 或 false")
    is_rescheduled = (
        raw_is_rescheduled
        if raw_is_rescheduled is not None
        else (med_date > today_sh)
    )

    cleaned_items: List[Dict[str, Any]] = []
    has_in_house = False
    has_external = False

    for item in raw_items:
        if not isinstance(item, dict):
            raise BadRequest("items 中的每种药品必须为 JSON 对象")
        drug_name = _text_field(item, "drug_name", 255)
        spec = _text_field(item, "specification", 120) or None
        is_ext = item.get("is_external", False)
        if not isinstance(is_ext, bool):
            raise BadRequest("is_external 必须为布尔值 true 或 false")
        if not drug_name:
            continue
        cleaned_items.append(
            {
                "drug_name": drug_name,
                "specification": spec,
                "is_external": is_ext,
            }
        )
        if is_ext:
            has_external = True
        else:
            has_in_house = True

    if not cleaned_items:
        return jsonify({"error": "药品名称不能为空"}), 400

    if has_in_house and has_external:
        pathway = PATHWAY_BOTH
    elif has_external:
        pathway = PATHWAY_EXTERNAL
    else:
        pathway = PATHWAY_IN_HOUSE

    initial_delivery_status = compute_initial_external_delivery_status(
        pathway, is_rescheduled
    )

    now = utc_now()
    prescription = Prescription(
        prescription_no=_generate_unique_prescription_no(),
        patient_no=patient_no,
        patient_name=patient_name,
        id_card=id_card,
        medication_date=med_date,
        pathway=pathway,
        progress_id=10,
        external_delivery_status=initial_delivery_status,
        external_arrived_at=None,
        is_rescheduled=is_rescheduled,
        step_entered_at=now,
        predicted_total_wait_mins=None,
        predicted_wait_mins=None,
        alert_acknowledged=False,
    )
    for item_data in cleaned_items:
        prescription.items.append(
            PrescriptionItem(
                drug_name=item_data["drug_name"],
                specification=item_data["specification"],
                is_external=item_data["is_external"],
            )
        )
    prescription.logs.append(
        ProgressLog(
            from_progress_id=None,
            to_progress_id=10,
            action_type="ADVANCE",
            changed_at=now,
        )
    )
    db.session.add(prescription)
    db.session.commit()

    serialized = _serialize_prescription(prescription)
    return (
        jsonify(
            {
                "prescription": serialized,
                "prescriptions": [serialized],
                "pathway": pathway,
                "patient_no": patient_no,
                "patient_qr_path": f"/patient/{patient_no}",
            }
        ),
        201,
    )


@api_bp.route("/prescriptions/<int:prescription_id>", methods=["PUT"])
def update_prescription(prescription_id: int):
    prescription = Prescription.query.get_or_404(prescription_id)
    if prescription.progress_id == 80:
        return jsonify({"error": "已完成用药的处方不可修改"}), 400

    data = _json_body()
    raw_items = data.get("items")
    if not isinstance(raw_items, list) or len(raw_items) == 0:
        return jsonify({"error": "请至少添加一种药品"}), 400

    med_date: Optional[date] = None
    if "medication_date" in data and data.get("medication_date") is not None:
        med_date_raw = _text_field(data, "medication_date", 10)
        if med_date_raw:
            try:
                med_date = date.fromisoformat(med_date_raw)
            except ValueError:
                return jsonify({"error": "用药日期格式无效，应为 YYYY-MM-DD"}), 400

    edit_note = _text_field(data, "edit_note", 500) or None

    is_rescheduled_update: Optional[bool] = None
    if "is_rescheduled" in data and data.get("is_rescheduled") is not None:
        if not isinstance(data["is_rescheduled"], bool):
            raise BadRequest("is_rescheduled 必须为布尔值 true 或 false")
        is_rescheduled_update = data["is_rescheduled"]

    cleaned_items: List[Dict[str, Any]] = []
    for item in raw_items:
        if not isinstance(item, dict):
            raise BadRequest("items 中的每种药品必须为 JSON 对象")
        drug_name = _text_field(item, "drug_name", 255)
        spec = _text_field(item, "specification", 120) or None
        is_ext = item.get("is_external", False)
        if not isinstance(is_ext, bool):
            raise BadRequest("is_external 必须为布尔值 true 或 false")
        if not drug_name:
            return jsonify({"error": "药品名称不能为空"}), 400
        cleaned_items.append(
            {
                "drug_name": drug_name,
                "specification": spec,
                "is_external": is_ext,
            }
        )

    predictor = get_predictor(current_app.config.get("MODEL_DIR"))
    try:
        edit_prescription(
            prescription,
            cleaned_items,
            predictor,
            medication_date=med_date,
            edit_note=edit_note,
            is_rescheduled=is_rescheduled_update,
        )
    except ValueError as exc:
        db.session.rollback()
        return jsonify({"error": str(exc)}), 400

    db.session.commit()

    eval_dt = resolve_eval_time(request.args.get("sim_time"))
    eligibility = None
    if prescription.progress_id < 40:
        active_peers = Prescription.query.filter(
            Prescription.patient_no == prescription.patient_no,
            Prescription.medication_date == prescription.medication_date,
            Prescription.progress_id < 80,
        ).all()
        total_vol = sum(compute_prescription_volume_ml(p.items) for p in active_peers)
        has_ext = any(
            p.pathway in (PATHWAY_EXTERNAL, PATHWAY_BOTH) for p in active_peers
        )
        eligibility = evaluate_checkin_eligibility(
            total_vol, eval_dt, has_external=has_ext
        )

    return jsonify(
        {
            "prescription": _serialize_prescription(
                prescription, checkin_eligibility=eligibility
            )
        }
    )


@api_bp.route("/patients/<patient_no>", methods=["GET"])
def get_patient_prescriptions(patient_no: str):
    clean_patient_no = patient_no.strip()
    eval_dt = resolve_eval_time(request.args.get("sim_time"))
    rows = (
        Prescription.query.filter_by(patient_no=clean_patient_no)
        .order_by(Prescription.created_at.desc(), Prescription.id.desc())
        .all()
    )

    active_rxs = [row for row in rows if row.progress_id < 80]
    if active_rxs:
        latest_med_date = max(
            (r.medication_date for r in active_rxs if r.medication_date is not None),
            default=None,
        )
        visit_rxs = (
            [r for r in active_rxs if r.medication_date == latest_med_date]
            if latest_med_date is not None
            else active_rxs
        )
        total_volume_ml = sum(
            compute_prescription_volume_ml(r.items) for r in visit_rxs
        )
        has_uncheckin_rx = any(r.progress_id < 40 for r in active_rxs)
        has_external = any(
            r.pathway in (PATHWAY_EXTERNAL, PATHWAY_BOTH) for r in visit_rxs
        )
    else:
        total_volume_ml = 0
        has_uncheckin_rx = False
        has_external = False

    checkin_eligibility = evaluate_checkin_eligibility(
        total_volume_ml, eval_dt, has_external=has_external
    )

    serialized = [
        _serialize_prescription(
            row,
            checkin_eligibility=(
                checkin_eligibility if row.progress_id < 40 else None
            ),
        )
        for row in rows
    ]
    pending_external_drugs: List[str] = []
    has_pending_external_alert = False

    for row in rows:
        if (
            row.pathway in (PATHWAY_EXTERNAL, PATHWAY_BOTH)
            and row.external_delivery_status
            in (EXT_DELIVERY_PENDING_PAYMENT, EXT_DELIVERY_DELIVERING)
            and row.progress_id < 63
        ):
            has_pending_external_alert = True
            for item in row.items:
                if item.is_external and item.drug_name not in pending_external_drugs:
                    pending_external_drugs.append(item.drug_name)

    patient_name = next((r.patient_name for r in rows if r.patient_name), None)
    has_edited_prescription = any(bool(r.is_prescription_edited) for r in rows)

    notif_rows = (
        PatientNotification.query.filter_by(patient_no=clean_patient_no)
        .order_by(PatientNotification.created_at.desc(), PatientNotification.id.desc())
        .limit(30)
        .all()
    )
    unread_notification_count = PatientNotification.query.filter_by(
        patient_no=clean_patient_no,
        is_read=False,
    ).count()

    return jsonify(
        {
            "patient_no": clean_patient_no,
            "patient_name": patient_name,
            "has_pending_external_alert": has_pending_external_alert,
            "pending_external_drugs": pending_external_drugs,
            "has_edited_prescription": has_edited_prescription,
            "show_checkin_notice": has_uncheckin_rx,
            "checkin_eligibility": checkin_eligibility,
            "notifications": [_serialize_patient_notification(n) for n in notif_rows],
            "unread_notification_count": unread_notification_count,
            "prescriptions": serialized,
        }
    )


@api_bp.route("/patients/<patient_no>/notifications/read", methods=["POST"])
def mark_patient_notifications_read(patient_no: str):
    clean_patient_no = patient_no.strip()
    data = _json_body()
    raw_ids = data.get("notification_ids")

    query = PatientNotification.query.filter_by(
        patient_no=clean_patient_no,
        is_read=False,
    )

    if raw_ids is not None:
        if not isinstance(raw_ids, list):
            raise BadRequest("notification_ids 必须为整数数组")
        clean_ids: List[int] = []
        for item in raw_ids:
            if isinstance(item, bool) or not isinstance(item, int):
                raise BadRequest("notification_ids 中的每项必须为整数")
            clean_ids.append(item)
        if clean_ids:
            query = query.filter(PatientNotification.id.in_(clean_ids))

    updated_count = query.update({"is_read": True}, synchronize_session=False)
    db.session.commit()

    unread_count = PatientNotification.query.filter_by(
        patient_no=clean_patient_no,
        is_read=False,
    ).count()

    return jsonify(
        {
            "updated_count": int(updated_count),
            "unread_notification_count": unread_count,
        }
    )


@api_bp.route("/checkin-policy/evaluate", methods=["POST"])
def evaluate_checkin_policy():
    data = _json_body()
    raw_items = data.get("items")
    if raw_items is None:
        raw_items = []
    if not isinstance(raw_items, list):
        raise BadRequest("items 必须为数组")

    cleaned_items: List[Dict[str, Optional[str]]] = []
    for item in raw_items:
        if not isinstance(item, dict):
            raise BadRequest("items 中的每项必须为 JSON 对象")
        drug_name = _text_field(item, "drug_name", 255)
        spec = _text_field(item, "specification", 120) or None
        cleaned_items.append({"drug_name": drug_name, "specification": spec})

    sim_time_raw = data.get("sim_time")
    if sim_time_raw is not None and not isinstance(sim_time_raw, str):
        raise BadRequest("sim_time 必须为字符串或 null")

    has_external = data.get("has_external", False)
    if not isinstance(has_external, bool):
        raise BadRequest("has_external 必须为布尔值 true 或 false")

    total_volume_ml = compute_prescription_volume_ml(cleaned_items)
    eval_dt = resolve_eval_time(sim_time_raw)
    eligibility = evaluate_checkin_eligibility(
        total_volume_ml, eval_dt, has_external=has_external
    )
    return jsonify(
        {
            "total_volume_ml": total_volume_ml,
            "checkin_eligibility": eligibility,
        }
    )


@api_bp.route("/prescriptions/<int:prescription_id>/advance", methods=["POST"])
def advance_step(prescription_id: int):
    prescription = Prescription.query.get_or_404(prescription_id)
    predictor = get_predictor(current_app.config.get("MODEL_DIR"))
    next_stage = advance_prescription(prescription, predictor)
    if next_stage is None:
        return jsonify({"error": "当前处方已完成全部流程，无法继续推进"}), 400
    db.session.commit()
    return jsonify({"prescription": _serialize_prescription(prescription)})


@api_bp.route("/prescriptions/<int:prescription_id>/undo", methods=["POST"])
def undo_step(prescription_id: int):
    prescription = Prescription.query.get_or_404(prescription_id)
    predictor = get_predictor(current_app.config.get("MODEL_DIR"))
    prev_stage = undo_prescription(prescription, predictor)
    if prev_stage is None:
        return jsonify({"error": "当前处于初始状态，无法继续撤回"}), 400
    db.session.commit()
    return jsonify({"prescription": _serialize_prescription(prescription)})


@api_bp.route("/prescriptions/<int:prescription_id>/external-delivery", methods=["POST"])
def toggle_external_delivery(prescription_id: int):
    prescription = Prescription.query.get_or_404(prescription_id)
    data = _json_body()
    status = _text_field(data, "status").upper()
    try:
        update_external_delivery(prescription, status)
    except ValueError as exc:
        db.session.rollback()
        return jsonify({"error": str(exc)}), 400
    db.session.commit()
    return jsonify({"prescription": _serialize_prescription(prescription)})


@api_bp.route("/prescriptions/<int:prescription_id>/simulate-delay", methods=["POST"])
def simulate_delay(prescription_id: int):
    prescription = Prescription.query.get_or_404(prescription_id)
    data = _json_body()
    try:
        if isinstance(data.get("minutes"), bool):
            raise ValueError
        minutes = float(data.get("minutes", 30))
    except (TypeError, ValueError):
        raise BadRequest("minutes 必须为有效的正数")
    if not isfinite(minutes) or minutes <= 0:
        raise BadRequest("minutes 必须为有效的正数")

    current_entered = prescription.step_entered_at or utc_now()
    if current_entered.tzinfo is None:
        current_entered = current_entered.replace(tzinfo=timezone.utc)
    try:
        prescription.step_entered_at = current_entered - timedelta(minutes=minutes)
    except OverflowError:
        raise BadRequest("minutes 超出有效时间范围")
    prescription.alert_acknowledged = False
    db.session.commit()
    return jsonify({"prescription": _serialize_prescription(prescription)})


@api_bp.route("/notifications", methods=["GET"])
def list_notifications():
    try:
        multiplier = float(request.args.get("multiplier", "1.5"))
        if not isfinite(multiplier) or multiplier <= 0:
            multiplier = 1.5
    except ValueError:
        multiplier = 1.5

    candidates = Prescription.query.filter(
        Prescription.progress_id < 80,
        Prescription.predicted_wait_mins.isnot(None),
    ).all()

    overdue_items: List[Dict[str, Any]] = []
    for p in candidates:
        serialized = _serialize_prescription(p, multiplier=multiplier)
        if serialized["is_overdue"]:
            overdue_items.append(serialized)

    overdue_items.sort(key=lambda item: item["overdue_ratio"], reverse=True)
    unacknowledged_count = sum(
        1 for item in overdue_items if not item["alert_acknowledged"]
    )

    return jsonify(
        {
            "multiplier": multiplier,
            "total_count": len(overdue_items),
            "unacknowledged_count": unacknowledged_count,
            "notifications": overdue_items,
        }
    )


@api_bp.route("/notifications/<int:prescription_id>/acknowledge", methods=["POST"])
def acknowledge_notification(prescription_id: int):
    prescription = Prescription.query.get_or_404(prescription_id)
    data = _json_body()
    note = _text_field(data, "exception_note") or None

    prescription.alert_acknowledged = True
    if "exception_note" in data:
        prescription.exception_note = note
        reason_for_patient = note
    else:
        reason_for_patient = prescription.exception_note

    create_patient_notification(
        prescription,
        "DELAY",
        prescription.progress_id,
        prescription.progress_id,
        detail=reason_for_patient,
    )
    db.session.commit()

    return jsonify({"prescription": _serialize_prescription(prescription)})


@api_bp.route("/predict", methods=["POST"])
def run_prediction():
    data = _json_body()
    stage = _text_field(data, "stage") or "checkin_to_compound"

    drug_names = data.get("drug_names")
    if drug_names is not None and (
        not isinstance(drug_names, list)
        or any(not isinstance(name, str) for name in drug_names)
    ):
        return jsonify({"error": "drug_names 必须为字符串数组"}), 400

    pathway = _text_field(data, "pathway").upper() or None
    if pathway is not None and pathway not in VALID_PATHWAYS:
        return jsonify({"error": f"无效的 pathway: {pathway}"}), 400

    med_date: Optional[date] = None
    med_date_raw = _text_field(data, "medication_date", 10)
    if med_date_raw:
        try:
            med_date = date.fromisoformat(med_date_raw)
        except ValueError:
            return jsonify({"error": "medication_date 格式无效，应为 YYYY-MM-DD"}), 400

    ts: Optional[datetime] = None
    ts_raw = _text_field(data, "timestamp")
    if ts_raw:
        try:
            ts = datetime.fromisoformat(str(ts_raw).strip().replace("Z", "+00:00"))
        except ValueError:
            return jsonify({"error": "timestamp 格式无效，应为 ISO 8601 时间戳"}), 400

    needs_live_queue = any(
        data.get(field) is None
        for field in (
            "pivas_waiting_queue",
            "pivas_compounding_queue",
            "recent_15m_checkins",
        )
    )
    live_queue: Dict[str, int] = {
        "pivas_waiting_queue": 0,
        "pivas_compounding_queue": 0,
        "active_queue_depth": 0,
        "recent_15m_checkins": 0,
    }
    if needs_live_queue:
        try:
            live_queue = compute_queue_features()
        except Exception:
            pass

    try:
        for field in (
            "pivas_waiting_queue", "pivas_compounding_queue", "active_queue_depth",
            "recent_15m_checkins", "drug_count",
        ):
            value = data.get(field)
            if value is not None and (
                isinstance(value, bool)
                or not isinstance(value, (int, str))
                or int(value) < 0
            ):
                raise ValueError
        waiting_q = int(
            data["pivas_waiting_queue"]
            if data.get("pivas_waiting_queue") is not None
            else live_queue["pivas_waiting_queue"]
        )
        compounding_q = int(
            data["pivas_compounding_queue"]
            if data.get("pivas_compounding_queue") is not None
            else live_queue["pivas_compounding_queue"]
        )
        recent_15m = int(
            data["recent_15m_checkins"]
            if data.get("recent_15m_checkins") is not None
            else live_queue["recent_15m_checkins"]
        )
        active_depth_raw = data.get("active_queue_depth")
        active_depth = (
            int(active_depth_raw)
            if active_depth_raw is not None
            else waiting_q + compounding_q
        )
        drug_count_override = (
            int(data["drug_count"]) if data.get("drug_count") is not None else None
        )
    except (TypeError, ValueError, OverflowError):
        return jsonify({"error": "队列或药品数量参数必须为非负整数"}), 400

    def _parse_optional_flag(field_name: str) -> Optional[bool]:
        val = data.get(field_name)
        if val is None:
            return None
        if isinstance(val, bool):
            return val
        if isinstance(val, int) and val in (0, 1):
            return bool(val)
        raise BadRequest(f"{field_name} 必须为布尔值 true 或 false")

    is_scheduled_later_override = _parse_optional_flag("is_scheduled_later")
    is_rescheduled_flag = _parse_optional_flag("is_rescheduled")
    has_ext_override = _parse_optional_flag("has_ext")

    predictor = get_predictor(current_app.config.get("MODEL_DIR"))
    try:
        result = predictor.predict(
            stage=stage,
            drug_names=drug_names,
            pathway=pathway,
            medication_date=med_date,
            timestamp=ts,
            pivas_waiting_queue=waiting_q,
            pivas_compounding_queue=compounding_q,
            active_queue_depth=active_depth,
            recent_15m_checkins=recent_15m,
            drug_count_override=drug_count_override,
            is_scheduled_later_override=is_scheduled_later_override,
            is_rescheduled=bool(is_rescheduled_flag),
            has_ext_override=has_ext_override,
        )
    except (ValueError, OverflowError) as exc:
        return jsonify({"error": str(exc)}), 400

    return jsonify(result)
