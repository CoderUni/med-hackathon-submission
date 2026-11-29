from collections import Counter
from datetime import date, datetime, timedelta
from typing import Any, Dict, List, Optional

from checkin_policy import (
    compute_prescription_volume_ml,
    evaluate_checkin_eligibility,
)
from ml.features import SHANGHAI_TZ, to_shanghai_datetime
from ml.predictor import WaitTimePredictor
from models import (
    PatientNotification,
    Prescription,
    PrescriptionItem,
    ProgressLog,
    db,
    utc_now,
)

PATHWAY_IN_HOUSE = "IN_HOUSE"
PATHWAY_EXTERNAL = "EXTERNAL"
PATHWAY_BOTH = "BOTH"

VALID_PATHWAYS = (PATHWAY_IN_HOUSE, PATHWAY_EXTERNAL, PATHWAY_BOTH)

EXT_DELIVERY_NOT_APPLICABLE = "NOT_APPLICABLE"
EXT_DELIVERY_PENDING_PAYMENT = "PENDING_PAYMENT"
EXT_DELIVERY_DELIVERING = "DELIVERING"
EXT_DELIVERY_ARRIVED = "ARRIVED"
EXT_DELIVERY_PRE_ARRANGED = "PRE_ARRANGED"

VALID_EXTERNAL_DELIVERY_STATUSES = (
    EXT_DELIVERY_NOT_APPLICABLE,
    EXT_DELIVERY_PENDING_PAYMENT,
    EXT_DELIVERY_DELIVERING,
    EXT_DELIVERY_ARRIVED,
    EXT_DELIVERY_PRE_ARRANGED,
)

MAIN_TIMELINE: List[int] = [10, 20, 30, 40, 63, 70, 80]

PATHWAY_SEQUENCES: Dict[str, List[int]] = {
    PATHWAY_IN_HOUSE: list(MAIN_TIMELINE),
    PATHWAY_EXTERNAL: list(MAIN_TIMELINE),
    PATHWAY_BOTH: list(MAIN_TIMELINE),
}

PATHWAY_LABELS: Dict[str, str] = {
    PATHWAY_IN_HOUSE: "院内处方",
    PATHWAY_EXTERNAL: "外购药处方",
    PATHWAY_BOTH: "院内+外购",
}

STAGE_INFO: Dict[int, Dict[str, str]] = {
    10: {
        "name": "医生开医嘱",
        "short_name": "开立医嘱",
        "actor": "STAFF",
        "guidance": "医生已开立化疗医嘱，请前往缴费窗口或使用自助机/手机完成费用结算。",
    },
    20: {
        "name": "患者缴费（院内/院外同步结算）",
        "short_name": "患者缴费",
        "actor": "PATIENT",
        "guidance_in_house": "已完成缴费，处方正在等待临床药师进行合理用药审核，请耐心等候。",
        "guidance_external": "已完成院内及院外社会药房同步结算，自备药将并行配送至静配中心，处方正在等待药师审核。",
        "guidance_both": "已完成院内及院外社会药房同步结算，自备药将并行配送至静配中心，处方正在等待药师审核。",
    },
    30: {
        "name": "药师处方审核",
        "short_name": "药师审方",
        "actor": "STAFF",
        "guidance": "药师已审核通过您的处方，请携带就诊卡或电子就诊码前往日间化疗中心护理台报到并打印输液标签。",
    },
    40: {
        "name": "患者报到 / 打印输液标签",
        "short_name": "报到打签",
        "actor": "STAFF",
        "guidance_in_house": "您已完成报到并打印输液标签，处方已进入静配中心调配队列，请在候药区留意叫号。",
        "guidance_external": "您已完成报到打签，院外自备药并行配送并在送达检收后统一进入静配中心调配，请在候药区留意预计等待时间。",
        "guidance_both": "您已完成报到打签，院内药品与院外自备药将同步汇合检收后统一调配，请在候药区留意预计等待时间。",
    },
    63: {
        "name": "输液调配",
        "short_name": "输液调配",
        "actor": "STAFF",
        "guidance": "所需药品已全部就绪，正在静脉用药调配中心(PIVAS)加紧进行无菌输液调配，请根据预计等待时间在候药区休息。",
    },
    70: {
        "name": "成品输液复核与送达",
        "short_name": "复核送达",
        "actor": "STAFF",
        "guidance": "成品输液已调配完成并通过复核送达日间化疗输液区，请做好接受治疗的准备。",
    },
    80: {
        "name": "患者用药",
        "short_name": "完成用药",
        "actor": "COMPLETED",
        "guidance": "成品输液已签收并送达输液席位，请配合责任护士核对身份及药品信息后开始输液。",
    },
}


def shanghai_today() -> date:
    return datetime.now(SHANGHAI_TZ).date()


def compute_initial_external_delivery_status(
    pathway: str, is_rescheduled: bool
) -> str:
    if pathway == PATHWAY_IN_HOUSE:
        return EXT_DELIVERY_NOT_APPLICABLE
    if is_rescheduled:
        return EXT_DELIVERY_PRE_ARRANGED
    return EXT_DELIVERY_PENDING_PAYMENT


def get_pathway_sequence(pathway: str) -> List[int]:
    if pathway not in PATHWAY_SEQUENCES:
        raise ValueError(f"Invalid pathway: {pathway}")
    return PATHWAY_SEQUENCES[pathway]


def get_next_stage(pathway: str, progress_id: int) -> Optional[int]:
    seq = get_pathway_sequence(pathway)
    if progress_id not in seq:
        return None
    idx = seq.index(progress_id)
    if idx + 1 >= len(seq):
        return None
    return seq[idx + 1]


def get_prev_stage(pathway: str, progress_id: int) -> Optional[int]:
    seq = get_pathway_sequence(pathway)
    if progress_id not in seq:
        return None
    idx = seq.index(progress_id)
    if idx - 1 < 0:
        return None
    return seq[idx - 1]


def get_stage_name(progress_id: int) -> str:
    info = STAGE_INFO.get(progress_id)
    return info["name"] if info else f"阶段 {progress_id}"


def get_stage_short_name(progress_id: int) -> str:
    info = STAGE_INFO.get(progress_id)
    return info["short_name"] if info else f"阶段 {progress_id}"


def get_stage_actor(progress_id: int) -> str:
    info = STAGE_INFO.get(progress_id)
    return info.get("actor", "STAFF") if info else "STAFF"


def get_stage_guidance(pathway: str, progress_id: int) -> str:
    info = STAGE_INFO.get(progress_id)
    if not info:
        return "请咨询日间化疗中心导诊护士获取最新指引。"
    if progress_id in (20, 40):
        if pathway == PATHWAY_IN_HOUSE:
            return info["guidance_in_house"]
        if pathway == PATHWAY_BOTH:
            return info["guidance_both"]
        return info["guidance_external"]
    return info["guidance"]


def get_pathway_stages_meta(pathway: str) -> List[Dict[str, Any]]:
    seq = get_pathway_sequence(pathway)
    return [
        {
            "progress_id": sid,
            "name": get_stage_name(sid),
            "short_name": get_stage_short_name(sid),
            "actor": get_stage_actor(sid),
        }
        for sid in seq
    ]


def stage_requires_prediction(pathway: str, progress_id: int) -> Optional[str]:
    if pathway not in VALID_PATHWAYS:
        return None
    if progress_id == 40:
        return "checkin_to_compound"
    if progress_id == 63:
        return "compound_to_verify"
    return None


def compute_queue_features(
    exclude_prescription_id: Optional[int] = None,
    now: Optional[datetime] = None,
) -> Dict[str, int]:
    """Query PostgreSQL for live PIVAS queue depths and recent 15-minute check-in rate.

    Matches training definition: pivas_waiting_queue counts ALL prescriptions at stage 40
    across all pathways (excluding self).
    """
    ref_now = now or utc_now()
    cutoff_15m = ref_now - timedelta(minutes=15)

    waiting_query = Prescription.query.filter(Prescription.progress_id == 40)
    compounding_query = Prescription.query.filter(Prescription.progress_id == 63)
    recent_query = Prescription.query.filter(
        Prescription.checkin_time.isnot(None),
        Prescription.checkin_time >= cutoff_15m,
    )

    if exclude_prescription_id is not None:
        waiting_query = waiting_query.filter(Prescription.id != exclude_prescription_id)
        compounding_query = compounding_query.filter(
            Prescription.id != exclude_prescription_id
        )
        recent_query = recent_query.filter(Prescription.id != exclude_prescription_id)

    pivas_waiting_queue = waiting_query.count()
    pivas_compounding_queue = compounding_query.count()
    recent_15m_checkins = recent_query.count()

    return {
        "pivas_waiting_queue": pivas_waiting_queue,
        "pivas_compounding_queue": pivas_compounding_queue,
        "active_queue_depth": pivas_waiting_queue + pivas_compounding_queue,
        "recent_15m_checkins": recent_15m_checkins,
    }


def _compute_schedule_and_ext_flags(
    prescription: Prescription, ref_ts: datetime
) -> tuple[bool, bool]:
    local_dt = to_shanghai_datetime(ref_ts)
    is_scheduled_later = bool(prescription.is_rescheduled) or (
        prescription.medication_date is not None
        and local_dt.date() > prescription.medication_date
    )
    has_ext = prescription.pathway in (PATHWAY_EXTERNAL, PATHWAY_BOTH)
    return is_scheduled_later, has_ext


def apply_prediction_for_stage(
    prescription: Prescription, predictor: WaitTimePredictor
) -> None:
    """Populate dual XGBoost wait predictions (predicted_total_wait_mins + predicted_wait_mins)."""
    stage = stage_requires_prediction(prescription.pathway, prescription.progress_id)
    if stage is None:
        prescription.predicted_wait_mins = None
        prescription.predicted_total_wait_mins = None
        return

    queue_features = compute_queue_features(exclude_prescription_id=prescription.id)
    drug_names = [item.drug_name for item in prescription.items]

    if prescription.progress_id == 40:
        checkin_ts = prescription.checkin_time or utc_now()
        is_scheduled_later, has_ext = _compute_schedule_and_ext_flags(
            prescription, checkin_ts
        )
        common_kwargs: Dict[str, Any] = {
            "drug_names": drug_names,
            "pathway": prescription.pathway,
            "medication_date": prescription.medication_date,
            "timestamp": checkin_ts,
            "pivas_waiting_queue": queue_features["pivas_waiting_queue"],
            "pivas_compounding_queue": queue_features["pivas_compounding_queue"],
            "active_queue_depth": queue_features["active_queue_depth"],
            "recent_15m_checkins": queue_features["recent_15m_checkins"],
            "is_scheduled_later_override": is_scheduled_later,
            "is_rescheduled": bool(prescription.is_rescheduled),
            "has_ext_override": has_ext,
        }
        total_res = predictor.predict(stage="checkin_to_verify", **common_kwargs)
        step_res = predictor.predict(stage="checkin_to_compound", **common_kwargs)
        prescription.predicted_total_wait_mins = total_res["predicted_wait_mins"]
        prescription.predicted_wait_mins = step_res["predicted_wait_mins"]
        return

    if prescription.progress_id == 63:
        comp_ts = prescription.compounding_time or utc_now()
        checkin_ts = prescription.checkin_time or comp_ts
        is_scheduled_later_comp, has_ext = _compute_schedule_and_ext_flags(
            prescription, comp_ts
        )

        # Keep existing predicted_total_wait_mins intact; compute fallback if missing
        if prescription.predicted_total_wait_mins is None:
            is_scheduled_later_chk, _ = _compute_schedule_and_ext_flags(
                prescription, checkin_ts
            )
            total_res = predictor.predict(
                stage="checkin_to_verify",
                drug_names=drug_names,
                pathway=prescription.pathway,
                medication_date=prescription.medication_date,
                timestamp=checkin_ts,
                pivas_waiting_queue=queue_features["pivas_waiting_queue"],
                pivas_compounding_queue=queue_features["pivas_compounding_queue"],
                active_queue_depth=queue_features["active_queue_depth"],
                recent_15m_checkins=queue_features["recent_15m_checkins"],
                is_scheduled_later_override=is_scheduled_later_chk,
                is_rescheduled=bool(prescription.is_rescheduled),
                has_ext_override=has_ext,
            )
            prescription.predicted_total_wait_mins = total_res["predicted_wait_mins"]

        step_res = predictor.predict(
            stage="compound_to_verify",
            drug_names=drug_names,
            pathway=prescription.pathway,
            medication_date=prescription.medication_date,
            timestamp=comp_ts,
            pivas_waiting_queue=queue_features["pivas_waiting_queue"],
            pivas_compounding_queue=queue_features["pivas_compounding_queue"],
            active_queue_depth=queue_features["active_queue_depth"],
            recent_15m_checkins=queue_features["recent_15m_checkins"],
            is_scheduled_later_override=is_scheduled_later_comp,
            is_rescheduled=bool(prescription.is_rescheduled),
            has_ext_override=has_ext,
        )
        prescription.predicted_wait_mins = step_res["predicted_wait_mins"]


def _compute_patient_active_volume_ml(rx: Prescription) -> int:
    """Compute active visit IV fluid volume (ml) for the patient's current medication date."""
    peers = Prescription.query.filter(
        Prescription.patient_no == rx.patient_no,
        Prescription.progress_id < 80,
    ).all()
    if rx.medication_date is not None:
        same_day = [p for p in peers if p.medication_date == rx.medication_date]
        if same_day:
            peers = same_day
    if rx not in peers:
        peers = list(peers) + [rx]
    return sum(compute_prescription_volume_ml(p.items) for p in peers)


def create_patient_notification(
    rx: Prescription,
    event_type: str,
    from_progress_id: Optional[int],
    to_progress_id: int,
    detail: Optional[str] = None,
    created_at: Optional[datetime] = None,
    is_read: bool = False,
    total_wait_override: Optional[float] = None,
    volume_tip_override: Optional[str] = None,
) -> Optional[PatientNotification]:
    """Create a structured WeChat Official Account push notification for allowed hospital events.

    Silent events (return None without creating a DB row):
    - ADVANCE to stage 63 (compounding start)
    - DELIVERY when status != ARRIVED (reverting to DELIVERING)
    """
    rx_no = rx.prescription_no
    patient_name = rx.patient_name or "患者"
    wait_mins = rx.predicted_wait_mins
    total_wait_mins = (
        total_wait_override
        if total_wait_override is not None
        else rx.predicted_total_wait_mins
    )
    event_ts = created_at or utc_now()
    event_shanghai = to_shanghai_datetime(event_ts)

    card_payload: Dict[str, Any]
    title: str
    message: str

    if event_type == "UNDO":
        old_stage_name = (
            get_stage_name(from_progress_id)
            if from_progress_id is not None
            else "上一环节"
        )
        new_stage_name = get_stage_name(to_progress_id)
        title = "进度撤回通知"
        message = (
            f"处方 {rx_no} 进度已从「{old_stage_name}」撤回至「{new_stage_name}」，"
            "请以当前最新进度指引为准。"
        )
        rows = [
            {"label": "姓名", "value": patient_name},
            {"label": "处方号", "value": rx_no},
            {
                "label": "撤回详情",
                "value": f"已从「{old_stage_name}」撤回至「{new_stage_name}」",
                "highlight": True,
            },
        ]
        card_payload = {"rows": rows}
        if to_progress_id == 40 and total_wait_mins is not None:
            rounded_total = round(total_wait_mins)
            rows.append(
                {
                    "label": "预计总等待",
                    "value": f"约 {rounded_total} 分钟",
                    "highlight": True,
                }
            )
            card_payload["predicted_total_wait_mins"] = rounded_total
        rows.append(
            {
                "label": "温馨提示",
                "value": "医护人员已撤回上一步进度，请以最新指引为准。",
            }
        )
    elif event_type == "EDIT":
        title = "处方变更通知"
        summary_text = (detail or rx.edit_summary or "处方内容已调整").strip()
        rows: List[Dict[str, Any]] = [
            {"label": "姓名", "value": patient_name},
            {"label": "处方号", "value": rx_no},
            {"label": "变更内容", "value": summary_text},
        ]
        if rx.progress_id in (40, 63) and total_wait_mins is not None:
            rounded_total = round(total_wait_mins)
            rows.append(
                {
                    "label": "预计总等待",
                    "value": f"约 {rounded_total} 分钟",
                    "highlight": True,
                }
            )
            card_payload = {
                "rows": rows,
                "predicted_total_wait_mins": rounded_total,
            }
        else:
            card_payload = {"rows": rows}
        message = f"处方 {rx_no} 已变更：{summary_text}"
    elif event_type == "DELIVERY":
        if rx.external_delivery_status != EXT_DELIVERY_ARRIVED:
            return None
        title = "自备药到院通知"
        message = "自备药已送达静配中心完成检收，报到后即可尽快安排调配"
        card_payload = {
            "rows": [
                {"label": "姓名", "value": patient_name},
                {"label": "处方号", "value": rx_no},
                {
                    "label": "到院状态",
                    "value": "自备药已送达静配中心完成检收",
                    "highlight": True,
                },
                {
                    "label": "温馨提示",
                    "value": "自备药已送达静配中心完成检收，报到后即可尽快安排调配。",
                },
            ]
        }
    elif event_type == "DELAY":
        reason = (detail or "").strip()
        display_reason = (
            reason or "当前输液中心处于高峰排队时段，医护人员正在加紧为您处理"
        )
        stage_display = get_stage_name(rx.progress_id)
        title = "用药进度延迟提醒"
        message = (
            f"处方 {rx_no} 当前进度略有延迟（原因：{display_reason}），"
            "医护人员已关注并加紧处理，敬请谅解。"
        )
        card_payload = {
            "rows": [
                {"label": "姓名", "value": patient_name},
                {"label": "处方号", "value": rx_no},
                {"label": "当前环节", "value": stage_display},
                {
                    "label": "延迟原因",
                    "value": display_reason,
                    "highlight": True,
                },
                {
                    "label": "温馨提示",
                    "value": "医护人员已关注并加紧为您安排，给您带来不便敬请谅解。",
                },
            ],
            "delay_reason": display_reason,
        }
    elif event_type == "ADVANCE":
        if to_progress_id == 20:
            title = "门诊待缴费通知"
            rows = [
                {"label": "就诊号", "value": rx.patient_no},
                {"label": "姓名", "value": patient_name},
                {"label": "处方号", "value": rx_no},
                {
                    "label": "就诊日期",
                    "value": event_shanghai.strftime("%Y-%m-%d %H:%M:%S"),
                },
                {"label": "就诊科室", "value": "日间化疗中心"},
            ]
            card_payload = {"rows": rows}
            has_ext = rx.pathway in (PATHWAY_EXTERNAL, PATHWAY_BOTH)
            if has_ext:
                card_payload["external_tip"] = (
                    "您的处方含院外自备药，取药及配送事宜请前往院外药房服务台咨询。"
                )

            if volume_tip_override:
                card_payload["volume_tip"] = volume_tip_override
            else:
                active_vol = _compute_patient_active_volume_ml(rx)
                eligibility = evaluate_checkin_eligibility(
                    active_vol, event_shanghai, has_external=has_ext
                )
                if eligibility["status"] == "RESCHEDULE_REQUIRED" and active_vol > 0:
                    card_payload["volume_tip"] = (
                        f"本次预计补液约 {active_vol}ml，已超今日下午限额，"
                        "建议改日 7:50-12:10 报到（0756-2526675）。"
                    )

            message = (
                f"处方 {rx_no} 待缴费，请及时完成费用结算。"
                + (f"{card_payload['external_tip']}" if has_ext else "")
            )
        elif to_progress_id == 30:
            title = "门诊缴费成功通知"
            schedule_label = (
                "改日输液（择期）" if rx.is_rescheduled else "今日输液"
            )
            if (
                rx.pathway in (PATHWAY_EXTERNAL, PATHWAY_BOTH)
                and not rx.is_rescheduled
            ):
                guidance = (
                    "院内/院外药品已同步结算，外购药已启动配送，您可前往日间治疗中心报到。"
                )
            else:
                guidance = "缴费已确认，请按指引前往日间治疗中心报到。"
            card_payload = {
                "rows": [
                    {"label": "处方号", "value": rx_no},
                    {"label": "姓名", "value": patient_name},
                    {"label": "缴费状态", "value": "已完成缴费"},
                    {"label": "执行科室", "value": "日间化疗中心"},
                    {"label": "输液安排", "value": schedule_label},
                    {"label": "温馨提示", "value": guidance},
                ]
            }
            message = guidance
        elif to_progress_id == 40:
            title = "已报到成功通知"
            checkin_shanghai = to_shanghai_datetime(rx.checkin_time or event_ts)
            checkin_hhmm = checkin_shanghai.strftime("%H:%M")
            effective_wait = (
                total_wait_mins if total_wait_mins is not None else wait_mins
            )
            rows = [
                {"label": "姓名", "value": patient_name},
                {"label": "处方号", "value": rx_no},
                {"label": "报到时间", "value": checkin_hhmm},
            ]
            card_payload = {"rows": rows}
            if effective_wait is not None:
                rounded_wait = round(effective_wait)
                ready_hhmm = (
                    checkin_shanghai + timedelta(minutes=rounded_wait)
                ).strftime("%H:%M")
                rows.append(
                    {
                        "label": "预计总等待",
                        "value": f"约 {rounded_wait} 分钟",
                        "highlight": True,
                    }
                )
                rows.append(
                    {
                        "label": "预计可输液",
                        "value": f"约 {ready_hhmm} 左右",
                        "highlight": True,
                    }
                )
                card_payload["predicted_total_wait_mins"] = rounded_wait
                card_payload["estimated_ready_time"] = ready_hhmm
                message = (
                    f"您已完成日间化疗中心报到，预计总等待约 {rounded_wait} 分钟，"
                    f"预计约 {ready_hhmm} 左右可开始输液。"
                )
            else:
                rows.append(
                    {"label": "预计总等待", "value": "正在计算", "highlight": True}
                )
                message = f"处方 {rx_no} 已完成报到，正在为您安排调配队列。"

            if rx.is_rescheduled and rx.pathway in (
                PATHWAY_EXTERNAL,
                PATHWAY_BOTH,
            ):
                rows.append(
                    {
                        "label": "输液安排",
                        "value": "改日输液（自备药已备妥，免等送药）",
                    }
                )
                card_payload["tag"] = "改日输液·免等送药"
        elif to_progress_id == 63:
            # Strict rule: entering compounding (40 -> 63) is silent
            return None
        elif to_progress_id == 70:
            title = "药品配送通知"
            card_payload = {
                "rows": [
                    {"label": "姓名", "value": patient_name},
                    {"label": "处方号", "value": rx_no},
                    {
                        "label": "配送状态",
                        "value": "药品已复核，正配送至治疗区",
                        "highlight": True,
                    },
                    {"label": "执行科室", "value": "日间化疗中心"},
                    {
                        "label": "温馨提示",
                        "value": "请您在日间治疗区就座，做好输液准备。",
                    },
                ]
            }
            message = "药品已复核，正配送至治疗区，请您在日间治疗区就座，做好输液准备。"
        elif to_progress_id == 80:
            title = "输液完成通知"
            card_payload = {
                "rows": [
                    {"label": "姓名", "value": patient_name},
                    {"label": "处方号", "value": rx_no},
                    {
                        "label": "治疗状态",
                        "value": "本次输液已完成",
                        "highlight": True,
                    },
                    {
                        "label": "温馨提示",
                        "value": "请遵医嘱留观并注意休息，祝您早日康复。",
                    },
                ]
            }
            message = "本次输液已完成，请遵医嘱留观并注意休息，祝您早日康复。"
        else:
            return None
    else:
        return None

    notif = PatientNotification(
        patient_no=rx.patient_no,
        prescription_id=rx.id,
        prescription_no=rx_no,
        event_type=event_type,
        from_progress_id=from_progress_id,
        to_progress_id=to_progress_id,
        title=title,
        message=message,
        card_payload=card_payload,
        is_read=is_read,
        created_at=event_ts,
    )
    rx.patient_notifications.append(notif)
    return notif


def advance_prescription(
    prescription: Prescription, predictor: WaitTimePredictor
) -> Optional[int]:
    next_stage = get_next_stage(prescription.pathway, prescription.progress_id)
    if next_stage is None:
        return None

    now = utc_now()
    old_stage = prescription.progress_id
    prescription.progress_id = next_stage
    prescription.step_entered_at = now
    prescription.alert_acknowledged = False

    # Parallel external-drug delivery sync
    if (
        old_stage == 20
        and next_stage == 30
        and prescription.pathway in (PATHWAY_EXTERNAL, PATHWAY_BOTH)
        and prescription.external_delivery_status == EXT_DELIVERY_PENDING_PAYMENT
    ):
        prescription.external_delivery_status = EXT_DELIVERY_DELIVERING

    if next_stage == 40:
        prescription.checkin_time = now
    elif next_stage == 63:
        prescription.compounding_time = now
        if (
            prescription.pathway in (PATHWAY_EXTERNAL, PATHWAY_BOTH)
            and prescription.external_delivery_status
            in (EXT_DELIVERY_PENDING_PAYMENT, EXT_DELIVERY_DELIVERING)
        ):
            prescription.external_delivery_status = EXT_DELIVERY_ARRIVED
            prescription.external_arrived_at = now
    elif next_stage == 70:
        prescription.verification_time = now
    elif next_stage == 80:
        prescription.signoff_time = now

    apply_prediction_for_stage(prescription, predictor)

    log_entry = ProgressLog(
        prescription_id=prescription.id,
        from_progress_id=old_stage,
        to_progress_id=next_stage,
        action_type="ADVANCE",
        changed_at=now,
    )
    prescription.logs.append(log_entry)
    create_patient_notification(
        prescription,
        "ADVANCE",
        old_stage,
        next_stage,
        created_at=now,
    )
    return next_stage


def undo_prescription(
    prescription: Prescription, predictor: WaitTimePredictor
) -> Optional[int]:
    target_stage = get_prev_stage(prescription.pathway, prescription.progress_id)
    if target_stage is None:
        return None

    now = utc_now()
    old_stage = prescription.progress_id
    prescription.progress_id = target_stage
    milestone = {
        40: prescription.checkin_time,
        63: prescription.compounding_time,
        70: prescription.verification_time,
    }.get(target_stage)
    previous_entry = next(
        (
            log.changed_at
            for log in prescription.logs
            if log.to_progress_id == target_stage and log.action_type == "ADVANCE"
        ),
        None,
    )
    # Preserve the original wait when correcting an accidental advance.
    prescription.step_entered_at = (
        milestone or previous_entry or prescription.created_at or now
    )
    prescription.alert_acknowledged = False

    # Parallel external-drug delivery sync on undo 30 -> 20
    if (
        old_stage == 30
        and target_stage == 20
        and prescription.external_delivery_status == EXT_DELIVERY_DELIVERING
    ):
        prescription.external_delivery_status = EXT_DELIVERY_PENDING_PAYMENT

    # Clear milestone timestamps belonging to stages undone past
    if target_stage < 80:
        prescription.signoff_time = None
    if target_stage < 70:
        prescription.verification_time = None
    if target_stage < 63:
        prescription.compounding_time = None
    if target_stage < 40:
        prescription.checkin_time = None

    apply_prediction_for_stage(prescription, predictor)

    log_entry = ProgressLog(
        prescription_id=prescription.id,
        from_progress_id=old_stage,
        to_progress_id=target_stage,
        action_type="UNDO",
        changed_at=now,
    )
    prescription.logs.append(log_entry)
    create_patient_notification(
        prescription,
        "UNDO",
        old_stage,
        target_stage,
        created_at=now,
    )
    return target_stage


def update_external_delivery(
    prescription: Prescription, status: str
) -> Prescription:
    """Toggle parallel external-drug delivery track between DELIVERING and ARRIVED."""
    if prescription.pathway not in (PATHWAY_EXTERNAL, PATHWAY_BOTH):
        raise ValueError("院内处方不涉及院外自备药配送状态")
    if prescription.progress_id >= 63:
        raise ValueError("处方已进入调配或后续阶段，不可调整自备药配送状态")

    normalized = (status or "").strip().upper()
    if normalized not in (EXT_DELIVERY_ARRIVED, EXT_DELIVERY_DELIVERING):
        raise ValueError("status 必须为 ARRIVED 或 DELIVERING")

    now = utc_now()
    prescription.external_delivery_status = normalized
    if normalized == EXT_DELIVERY_ARRIVED:
        prescription.external_arrived_at = now
    else:
        prescription.external_arrived_at = None

    prescription.logs.append(
        ProgressLog(
            prescription_id=prescription.id,
            from_progress_id=prescription.progress_id,
            to_progress_id=prescription.progress_id,
            action_type="DELIVERY",
            changed_at=now,
        )
    )
    create_patient_notification(
        prescription,
        "DELIVERY",
        prescription.progress_id,
        prescription.progress_id,
        created_at=now,
    )
    return prescription


def edit_prescription(
    prescription: Prescription,
    items: List[Dict[str, Any]],
    predictor: WaitTimePredictor,
    medication_date: Optional[date] = None,
    edit_note: Optional[str] = None,
    is_rescheduled: Optional[bool] = None,
) -> Prescription:
    """Update prescription items/date/reschedule flag, reconciling pathway, delivery track, and dual XGBoost ETAs."""
    if prescription.progress_id == 80:
        raise ValueError("已完成用药的处方不可修改")
    if not items:
        raise ValueError("请至少保留一种药品")

    old_pathway = prescription.pathway
    old_volume_ml = compute_prescription_volume_ml(prescription.items)
    old_drug_names = [item.drug_name for item in prescription.items]
    old_wait_mins = prescription.predicted_wait_mins
    old_total_wait_mins = prescription.predicted_total_wait_mins
    old_progress_id = prescription.progress_id
    old_med_date = prescription.medication_date
    old_rescheduled = bool(prescription.is_rescheduled)

    # Replace items
    prescription.items.clear()
    db.session.flush()

    has_in_house = False
    has_external = False
    new_drug_names: List[str] = []
    for item_data in items:
        drug_name = str(item_data["drug_name"]).strip()
        if not drug_name:
            raise ValueError("药品名称不能为空")
        spec = item_data.get("specification")
        is_ext = bool(item_data.get("is_external", False))
        prescription.items.append(
            PrescriptionItem(
                drug_name=drug_name,
                specification=spec,
                is_external=is_ext,
            )
        )
        new_drug_names.append(drug_name)
        if is_ext:
            has_external = True
        else:
            has_in_house = True

    if medication_date is not None:
        prescription.medication_date = medication_date

    if is_rescheduled is not None:
        prescription.is_rescheduled = bool(is_rescheduled)

    if has_in_house and has_external:
        new_pathway = PATHWAY_BOTH
    elif has_external:
        new_pathway = PATHWAY_EXTERNAL
    else:
        new_pathway = PATHWAY_IN_HOUSE
    prescription.pathway = new_pathway

    now = utc_now()

    # Reconcile parallel external-delivery track & stage guardrails
    if new_pathway == PATHWAY_IN_HOUSE:
        prescription.external_delivery_status = EXT_DELIVERY_NOT_APPLICABLE
        prescription.external_arrived_at = None
    else:
        if (
            old_pathway == PATHWAY_IN_HOUSE
            and prescription.progress_id in (63, 70)
        ):
            prescription.progress_id = 40
            prescription.compounding_time = None
            prescription.verification_time = None
            prescription.step_entered_at = now
            prescription.external_arrived_at = None
            prescription.external_delivery_status = (
                EXT_DELIVERY_PRE_ARRANGED
                if prescription.is_rescheduled
                else EXT_DELIVERY_DELIVERING
            )
        elif prescription.is_rescheduled:
            prescription.external_delivery_status = EXT_DELIVERY_PRE_ARRANGED
            prescription.external_arrived_at = None
        elif prescription.progress_id < 20:
            prescription.external_delivery_status = EXT_DELIVERY_PENDING_PAYMENT
            prescription.external_arrived_at = None
        elif prescription.progress_id in (20, 30, 40):
            if prescription.external_delivery_status != EXT_DELIVERY_ARRIVED:
                prescription.external_delivery_status = EXT_DELIVERY_DELIVERING
                prescription.external_arrived_at = None
        else:
            # Already at 63 or 70 on EXTERNAL/BOTH
            if prescription.external_delivery_status != EXT_DELIVERY_ARRIVED:
                prescription.external_delivery_status = EXT_DELIVERY_ARRIVED
                prescription.external_arrived_at = prescription.external_arrived_at or now

    db.session.flush()

    # Force recalculation of both total & step predictions after edits at stage 40 or 63
    if prescription.progress_id in (40, 63):
        prescription.predicted_total_wait_mins = None
    apply_prediction_for_stage(prescription, predictor)
    prescription.alert_acknowledged = False

    # Build concise Simplified Chinese edit summary
    new_volume_ml = compute_prescription_volume_ml(prescription.items)
    new_wait_mins = prescription.predicted_wait_mins
    new_total_wait_mins = prescription.predicted_total_wait_mins

    summary_parts: List[str] = []
    old_counts = Counter(old_drug_names)
    new_counts = Counter(new_drug_names)
    added_count = sum((new_counts - old_counts).values())
    removed_count = sum((old_counts - new_counts).values())
    if added_count > 0 and removed_count > 0:
        summary_parts.append(f"新增 {added_count} 项、移除 {removed_count} 项药品")
    elif added_count > 0:
        summary_parts.append(f"新增 {added_count} 项药品")
    elif removed_count > 0:
        summary_parts.append(f"移除 {removed_count} 项药品")

    if medication_date is not None and medication_date != old_med_date:
        summary_parts.append(
            f"用药日期 {old_med_date.isoformat() if old_med_date else '—'} → {medication_date.isoformat()}"
        )

    if bool(prescription.is_rescheduled) != old_rescheduled:
        summary_parts.append(
            f"输液安排 {'改日输液' if old_rescheduled else '今日输液'} → "
            f"{'改日输液' if prescription.is_rescheduled else '今日输液'}"
        )

    if new_pathway != old_pathway:
        summary_parts.append(
            f"路径 {PATHWAY_LABELS.get(old_pathway, old_pathway)} → {PATHWAY_LABELS.get(new_pathway, new_pathway)}"
        )

    if prescription.progress_id != old_progress_id:
        summary_parts.append(
            f"流程调整至「{get_stage_short_name(prescription.progress_id)}」"
        )

    if new_volume_ml != old_volume_ml:
        summary_parts.append(f"补液量 {old_volume_ml} ml → {new_volume_ml} ml")

    if old_total_wait_mins != new_total_wait_mins:
        if old_total_wait_mins is not None and new_total_wait_mins is not None:
            if round(old_total_wait_mins, 1) != round(new_total_wait_mins, 1):
                summary_parts.append(
                    f"总预估等待 {round(old_total_wait_mins)} → {round(new_total_wait_mins)} 分钟"
                )
        elif old_total_wait_mins is None and new_total_wait_mins is not None:
            summary_parts.append(f"总预估等待约 {round(new_total_wait_mins)} 分钟")
    elif old_wait_mins != new_wait_mins:
        if old_wait_mins is not None and new_wait_mins is not None:
            if round(old_wait_mins, 1) != round(new_wait_mins, 1):
                summary_parts.append(
                    f"本环节预估 {round(old_wait_mins)} → {round(new_wait_mins)} 分钟"
                )
        elif old_wait_mins is None and new_wait_mins is not None:
            summary_parts.append(f"本环节预估约 {round(new_wait_mins)} 分钟")
        elif old_wait_mins is not None and new_wait_mins is None:
            summary_parts.append("预估等待已清空")

    if edit_note:
        summary_parts.append(f"备注：{edit_note}")

    if not summary_parts:
        summary_parts.append("调整药品规格或属性")

    prescription.is_prescription_edited = True
    prescription.prescription_edited_at = now
    prescription.edit_summary = "；".join(summary_parts)

    prescription.logs.append(
        ProgressLog(
            prescription_id=prescription.id,
            from_progress_id=old_progress_id,
            to_progress_id=prescription.progress_id,
            action_type="EDIT",
            changed_at=now,
        )
    )
    create_patient_notification(
        prescription,
        "EDIT",
        old_progress_id,
        prescription.progress_id,
        detail=prescription.edit_summary,
        created_at=now,
    )
    return prescription
