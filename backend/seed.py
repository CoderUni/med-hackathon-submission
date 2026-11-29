from datetime import timedelta
from typing import List, Tuple

from flask import current_app

from ml.predictor import get_predictor
from models import Prescription, PrescriptionItem, ProgressLog, db, utc_now
from workflow import (
    EXT_DELIVERY_ARRIVED,
    EXT_DELIVERY_DELIVERING,
    EXT_DELIVERY_NOT_APPLICABLE,
    EXT_DELIVERY_PRE_ARRANGED,
    apply_prediction_for_stage,
    create_patient_notification,
    shanghai_today,
    stage_requires_prediction,
)


def seed_initial_data() -> int:
    """Seed 7 realistic anonymized prescriptions showcasing the parallel infusion workflow."""
    if Prescription.query.count() > 0:
        return 0

    now = utc_now()
    today = shanghai_today()

    records = [
        {
            # 1. BOTH, same-day, stage 40, parallel external delivery DELIVERING
            "prescription_no": "RX20261126001",
            "patient_no": "0103598205",
            "patient_name": "李秀英",
            "id_card": "3101061972****5678",
            "medication_date": today,
            "pathway": "BOTH",
            "progress_id": 40,
            "external_delivery_status": EXT_DELIVERY_DELIVERING,
            "external_arrived_at": None,
            "is_rescheduled": False,
            "step_entered_at": now - timedelta(minutes=12),
            "checkin_time": now - timedelta(minutes=12),
            "alert_acknowledged": False,
            "overdue_target_multiplier": None,
            "min_elapsed_mins": 12,
            "items": [
                ("0.9%氯化钠注射液（250ml中选）", "250ml/袋", False),
                ("紫杉醇注射液（白蛋白结合型）", "100mg/瓶", False),
                ("(自备)特瑞普利单抗注射液（80mg拓益）", "80mg/支", True),
            ],
            "trail": [10, 20, 30, 40],
        },
        {
            # 2. BOTH, stage 63 compounding, ARRIVED, overdue > 1.5x
            "prescription_no": "RX20261126002",
            "patient_no": "0103598318",
            "patient_name": "王芳",
            "id_card": "3205021968****9012",
            "medication_date": today,
            "pathway": "BOTH",
            "progress_id": 63,
            "external_delivery_status": EXT_DELIVERY_ARRIVED,
            "external_arrived_at": now - timedelta(minutes=74),
            "is_rescheduled": False,
            "step_entered_at": now - timedelta(minutes=68),
            "checkin_time": now - timedelta(minutes=92),
            "compounding_time": now - timedelta(minutes=68),
            "alert_acknowledged": False,
            "overdue_target_multiplier": 2.2,
            "min_elapsed_mins": 68,
            "items": [
                ("0.9%氯化钠注射液（100ml中选）", "100ml/袋", False),
                ("顺铂注射液", "30mg/支", False),
                ("(自备)帕博利珠单抗注射液（可瑞达）", "100mg/4ml", True),
            ],
            "trail": [10, 20, 30, 40, 63],
        },
        {
            # 3. IN_HOUSE, stage 63 compounding, overdue > 1.5x
            "prescription_no": "RX20261126003",
            "patient_no": "0103598101",
            "patient_name": "张建国",
            "id_card": "3101041965****1234",
            "medication_date": today,
            "pathway": "IN_HOUSE",
            "progress_id": 63,
            "external_delivery_status": EXT_DELIVERY_NOT_APPLICABLE,
            "external_arrived_at": None,
            "is_rescheduled": False,
            "step_entered_at": now - timedelta(minutes=54),
            "checkin_time": now - timedelta(minutes=68),
            "compounding_time": now - timedelta(minutes=54),
            "alert_acknowledged": False,
            "overdue_target_multiplier": 1.85,
            "min_elapsed_mins": 54,
            "items": [
                ("0.9%氯化钠注射液（100ml中选）", "100ml/袋", False),
                ("奥沙利铂注射液（艾恒）", "50mg/瓶", False),
            ],
            "trail": [10, 20, 30, 40, 63],
        },
        {
            # 4. EXTERNAL, is_rescheduled=True (改日输液), stage 40, PRE_ARRANGED
            "prescription_no": "RX20261126004",
            "patient_no": "0103598509",
            "patient_name": "刘桂兰",
            "id_card": "3101101961****7890",
            "medication_date": today,
            "pathway": "EXTERNAL",
            "progress_id": 40,
            "external_delivery_status": EXT_DELIVERY_PRE_ARRANGED,
            "external_arrived_at": None,
            "is_rescheduled": True,
            "step_entered_at": now - timedelta(minutes=10),
            "checkin_time": now - timedelta(minutes=10),
            "alert_acknowledged": False,
            "overdue_target_multiplier": None,
            "min_elapsed_mins": 10,
            "items": [
                ("(自备)贝伐珠单抗注射液（安维汀）", "100mg/4ml", True),
            ],
            "trail": [10, 20, 30, 40],
        },
        {
            # 5. IN_HOUSE, stage 40 check-in
            "prescription_no": "RX20261126005",
            "patient_no": "0103598614",
            "patient_name": "周建平",
            "id_card": "3201021964****4321",
            "medication_date": today,
            "pathway": "IN_HOUSE",
            "progress_id": 40,
            "external_delivery_status": EXT_DELIVERY_NOT_APPLICABLE,
            "external_arrived_at": None,
            "is_rescheduled": False,
            "step_entered_at": now - timedelta(minutes=8),
            "checkin_time": now - timedelta(minutes=8),
            "alert_acknowledged": False,
            "overdue_target_multiplier": None,
            "min_elapsed_mins": 8,
            "items": [
                ("0.9%氯化钠注射液（250ml中选）", "250ml/袋", False),
                ("奥沙利铂注射液（艾恒）", "50mg/瓶", False),
            ],
            "trail": [10, 20, 30, 40],
        },
        {
            # 6. IN_HOUSE, stage 70 verified & delivered
            "prescription_no": "RX20261126006",
            "patient_no": "0103598422",
            "patient_name": "陈明华",
            "id_card": "3301031959****3456",
            "medication_date": today,
            "pathway": "IN_HOUSE",
            "progress_id": 70,
            "external_delivery_status": EXT_DELIVERY_NOT_APPLICABLE,
            "external_arrived_at": None,
            "is_rescheduled": False,
            "step_entered_at": now - timedelta(minutes=9),
            "checkin_time": now - timedelta(minutes=46),
            "compounding_time": now - timedelta(minutes=30),
            "verification_time": now - timedelta(minutes=9),
            "alert_acknowledged": False,
            "overdue_target_multiplier": None,
            "min_elapsed_mins": 9,
            "items": [
                ("5%葡萄糖注射液（250ml）", "250ml/袋", False),
                ("培美曲塞二钠（力比泰）", "500mg/瓶", False),
            ],
            "trail": [10, 20, 30, 40, 63, 70],
        },
        {
            # 7. BOTH, 750ml fluid volume cutoff showcase, stage 30, DELIVERING
            "prescription_no": "RX20261126007",
            "patient_no": "0103598777",
            "patient_name": "赵敏",
            "id_card": "4404021975****6789",
            "medication_date": today,
            "pathway": "BOTH",
            "progress_id": 30,
            "external_delivery_status": EXT_DELIVERY_DELIVERING,
            "external_arrived_at": None,
            "is_rescheduled": False,
            "step_entered_at": now - timedelta(minutes=12),
            "alert_acknowledged": False,
            "overdue_target_multiplier": None,
            "min_elapsed_mins": 12,
            "items": [
                ("0.9%氯化钠注射液（四药500ml-中选）", "500ml/袋", False),
                ("0.9%氯化钠注射液（四药250ml-中选）", "250ml/袋", False),
                ("顺铂注射液", "30mg/支", False),
                ("(自备)信迪利单抗注射液（达伯舒）", "100mg/10ml", True),
            ],
            "trail": [10, 20, 30],
        },
    ]

    seeded_pairs: List[Tuple[Prescription, dict]] = []

    for rec in records:
        prescription = Prescription(
            prescription_no=rec["prescription_no"],
            patient_no=rec["patient_no"],
            patient_name=rec["patient_name"],
            id_card=rec["id_card"],
            medication_date=rec["medication_date"],
            pathway=rec["pathway"],
            progress_id=rec["progress_id"],
            external_delivery_status=rec["external_delivery_status"],
            external_arrived_at=rec.get("external_arrived_at"),
            is_rescheduled=rec["is_rescheduled"],
            step_entered_at=rec["step_entered_at"],
            checkin_time=rec.get("checkin_time"),
            compounding_time=rec.get("compounding_time"),
            verification_time=rec.get("verification_time"),
            signoff_time=rec.get("signoff_time"),
            predicted_total_wait_mins=None,
            predicted_wait_mins=None,
            alert_acknowledged=rec["alert_acknowledged"],
        )
        for drug_name, spec, is_external in rec["items"]:
            prescription.items.append(
                PrescriptionItem(
                    drug_name=drug_name,
                    specification=spec,
                    is_external=is_external,
                )
            )

        trail = rec["trail"]
        prev = None
        for idx, stage_id in enumerate(trail):
            offset_mins = max(1, (len(trail) - idx) * 10)
            prescription.logs.append(
                ProgressLog(
                    from_progress_id=prev,
                    to_progress_id=stage_id,
                    action_type="ADVANCE",
                    changed_at=now - timedelta(minutes=offset_mins),
                )
            )
            prev = stage_id

        db.session.add(prescription)
        seeded_pairs.append((prescription, rec))

    # Flush so live PostgreSQL queue queries see all seeded records with IDs
    db.session.flush()

    predictor = get_predictor(current_app.config.get("MODEL_DIR"))
    for prescription, rec in seeded_pairs:
        stage = stage_requires_prediction(prescription.pathway, prescription.progress_id)
        if stage is not None:
            apply_prediction_for_stage(prescription, predictor)

            target_mult = rec.get("overdue_target_multiplier")
            if target_mult and prescription.predicted_wait_mins:
                # Guarantee the 2 seeded overdue demos exceed 1.5x threshold at any hour
                desired_elapsed = max(
                    float(rec["min_elapsed_mins"]),
                    round(prescription.predicted_wait_mins * float(target_mult), 1),
                )
                entered = now - timedelta(minutes=desired_elapsed)
                prescription.step_entered_at = entered
                if prescription.progress_id == 63:
                    prescription.compounding_time = entered
                    checkin_gap = 24 if prescription.pathway == "BOTH" else 14
                    prescription.checkin_time = entered - timedelta(minutes=checkin_gap)
                    if prescription.external_delivery_status == EXT_DELIVERY_ARRIVED:
                        prescription.external_arrived_at = entered - timedelta(minutes=6)
                elif prescription.progress_id == 40:
                    prescription.checkin_time = entered
            elif prescription.predicted_wait_mins:
                # Keep non-overdue demos cleanly below the 1.5x threshold at any hour
                safe_elapsed = min(
                    float(rec["min_elapsed_mins"]),
                    max(1.0, round(prescription.predicted_wait_mins * 0.7, 1)),
                )
                entered = now - timedelta(minutes=safe_elapsed)
                prescription.step_entered_at = entered
                if prescription.progress_id == 40:
                    prescription.checkin_time = entered

    # Seed realistic, chronological WeChat push history (is_read=True) matching each patient's stage
    # Strictly omits stage 30 pharmacist-review and stage 63 compounding notifications.
    for prescription, _ in seeded_pairs:
        rx_no = prescription.prescription_no
        stage = prescription.progress_id

        if stage >= 40 and prescription.checkin_time is not None:
            t_checkin = prescription.checkin_time
            t_paid = t_checkin - timedelta(minutes=14)
            t_pay_due = t_checkin - timedelta(minutes=28)
        else:
            t_paid = now - timedelta(minutes=12)
            t_pay_due = now - timedelta(minutes=26)
            t_checkin = None

        vol_override = None
        if rx_no == "RX20261126007":
            vol_override = (
                "本次预计补液约 750ml，超过下午分时段限额（>700ml 仅限工作日 07:50-12:10 报到），"
                "如需改日请致电 0756-2526675。"
            )

        if stage >= 20:
            create_patient_notification(
                prescription,
                "ADVANCE",
                10,
                20,
                created_at=t_pay_due,
                is_read=True,
                volume_tip_override=vol_override,
            )

        if stage >= 30:
            create_patient_notification(
                prescription,
                "ADVANCE",
                20,
                30,
                created_at=t_paid,
                is_read=True,
            )

        if stage >= 40 and t_checkin is not None:
            hist_total_override = None
            if stage >= 70 and prescription.predicted_total_wait_mins is None:
                if prescription.verification_time is not None:
                    hist_total_override = max(
                        15.0,
                        round(
                            (prescription.verification_time - t_checkin).total_seconds()
                            / 60.0
                        ),
                    )
                else:
                    hist_total_override = 37.0
            create_patient_notification(
                prescription,
                "ADVANCE",
                30,
                40,
                created_at=t_checkin,
                is_read=True,
                total_wait_override=hist_total_override,
            )

        # Stage 63 (compounding) is intentionally SILENT

        if stage >= 70:
            create_patient_notification(
                prescription,
                "ADVANCE",
                63,
                70,
                created_at=prescription.verification_time or (now - timedelta(minutes=9)),
                is_read=True,
            )

        if stage >= 80:
            create_patient_notification(
                prescription,
                "ADVANCE",
                70,
                80,
                created_at=prescription.signoff_time or now,
                is_read=True,
            )

    db.session.commit()
    return len(records)
