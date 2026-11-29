"""Run with: python -m unittest discover -s backend/tests -v."""
import sys
import unittest
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app import create_app
from checkin_policy import (
    CLINIC_PHONE,
    compute_prescription_volume_ml,
    evaluate_checkin_eligibility,
    parse_item_volume_ml,
    resolve_eval_time,
)
from config import Config
from models import PatientNotification, Prescription, ProgressLog, db, utc_now
from workflow import (
    MAIN_TIMELINE,
    PATHWAY_SEQUENCES,
    shanghai_today,
    stage_requires_prediction,
)


def _mock_predict(self, stage, **kwargs):
    stage_values = {
        "checkin_to_verify": 32.0,
        "checkin_to_compound": 12.0,
        "compound_to_verify": 18.0,
    }
    return {
        "predicted_wait_mins": stage_values.get(stage, 10.0),
        "model_source": "mock",
        "stage": stage,
        "features_used": {},
    }


class RegressionTests(unittest.TestCase):
    def setUp(self):
        with patch.object(Config, "SQLALCHEMY_DATABASE_URI", "sqlite:///:memory:"):
            self.app = create_app()
        self.app.config["TESTING"] = True
        self.context = self.app.app_context()
        self.context.push()
        db.create_all()
        self.client = self.app.test_client()
        self.prediction = patch(
            "workflow.WaitTimePredictor.predict", autospec=True, side_effect=_mock_predict
        )
        self.prediction.start()

    def tearDown(self):
        self.prediction.stop()
        db.session.remove()
        db.drop_all()
        db.engine.dispose()
        self.context.pop()

    def create(self, flags=(False,), **extra):
        payload = {
            "patient_no": "TEST-PATIENT",
            "items": [
                {"drug_name": f"test-drug-{idx}", "is_external": flag}
                for idx, flag in enumerate(flags)
            ],
            **extra,
        }
        response = self.client.post("/api/prescriptions", json=payload)
        self.assertEqual(response.status_code, 201)
        return response.json["prescription"]

    def test_unified_7_step_advance_and_undo_across_all_pathways(self):
        for pathway, flags in [
            ("IN_HOUSE", (False,)),
            ("EXTERNAL", (True,)),
            ("BOTH", (False, True)),
        ]:
            with self.subTest(pathway=pathway):
                self.assertEqual(PATHWAY_SEQUENCES[pathway], [10, 20, 30, 40, 63, 70, 80])
                rx = self.create(flags)
                url = f"/api/prescriptions/{rx['id']}"
                self.assertEqual(rx["pathway"], pathway)
                self.assertEqual(len(rx["pathway_stages"]), 7)
                self.assertEqual(self.client.post(url + "/undo").status_code, 400)

                for stage in MAIN_TIMELINE[1:]:
                    response = self.client.post(url + "/advance")
                    self.assertEqual(response.status_code, 200)
                    rx = response.json["prescription"]
                    self.assertEqual(rx["progress_id"], stage)
                    expects_pred = bool(stage_requires_prediction(pathway, stage))
                    self.assertEqual(rx["predicted_wait_mins"] is not None, expects_pred)
                    self.assertEqual(
                        rx["predicted_total_wait_mins"] is not None, expects_pred
                    )
                    if stage == 40:
                        self.assertEqual(rx["predicted_total_wait_mins"], 32.0)
                        self.assertEqual(rx["predicted_wait_mins"], 12.0)
                    elif stage == 63:
                        self.assertEqual(rx["predicted_total_wait_mins"], 32.0)
                        self.assertEqual(rx["predicted_wait_mins"], 18.0)
                        if pathway in ("EXTERNAL", "BOTH"):
                            self.assertEqual(rx["external_delivery_status"], "ARRIVED")
                            self.assertIsNotNone(rx["external_arrived_at"])

                self.assertEqual(self.client.post(url + "/advance").status_code, 400)

                for stage in reversed(MAIN_TIMELINE[:-1]):
                    rx = self.client.post(url + "/undo").json["prescription"]
                    self.assertEqual(rx["progress_id"], stage)
                    expects_pred = bool(stage_requires_prediction(pathway, stage))
                    self.assertEqual(rx["predicted_wait_mins"] is not None, expects_pred)
                    self.assertEqual(
                        rx["predicted_total_wait_mins"] is not None, expects_pred
                    )
                    for milestone, field in [
                        (40, "checkin_time"),
                        (63, "compounding_time"),
                        (70, "verification_time"),
                        (80, "signoff_time"),
                    ]:
                        if stage < milestone:
                            self.assertIsNone(rx[field])

    def test_parallel_delivery_payment_sync_and_rescheduled_pre_arranged(self):
        # Same-day BOTH: starts PENDING_PAYMENT, 20->30 transitions to DELIVERING, 30->20 reverts
        rx_same = self.create((False, True), patient_no="PAR-SAME", is_rescheduled=False)
        self.assertFalse(rx_same["is_rescheduled"])
        self.assertEqual(rx_same["external_delivery_status"], "PENDING_PAYMENT")

        # 10 -> 20: still PENDING_PAYMENT
        r20 = self.client.post(f"/api/prescriptions/{rx_same['id']}/advance").json["prescription"]
        self.assertEqual(r20["progress_id"], 20)
        self.assertEqual(r20["external_delivery_status"], "PENDING_PAYMENT")

        # 20 -> 30: auto-triggers DELIVERING
        r30 = self.client.post(f"/api/prescriptions/{rx_same['id']}/advance").json["prescription"]
        self.assertEqual(r30["progress_id"], 30)
        self.assertEqual(r30["external_delivery_status"], "DELIVERING")

        # Undo 30 -> 20: rolls back to PENDING_PAYMENT
        r20_undo = self.client.post(f"/api/prescriptions/{rx_same['id']}/undo").json["prescription"]
        self.assertEqual(r20_undo["progress_id"], 20)
        self.assertEqual(r20_undo["external_delivery_status"], "PENDING_PAYMENT")

        # Rescheduled EXTERNAL (explicit is_rescheduled=True): stays PRE_ARRANGED
        rx_resched = self.create((True,), patient_no="PAR-RESCHED", is_rescheduled=True)
        self.assertTrue(rx_resched["is_rescheduled"])
        self.assertEqual(rx_resched["external_delivery_status"], "PRE_ARRANGED")

        # Advance 10 -> 20 -> 30 -> 40: stays PRE_ARRANGED and no pending external alert
        for _ in range(3):
            rx_resched = self.client.post(
                f"/api/prescriptions/{rx_resched['id']}/advance"
            ).json["prescription"]
        self.assertEqual(rx_resched["progress_id"], 40)
        self.assertEqual(rx_resched["external_delivery_status"], "PRE_ARRANGED")
        patient_resched = self.client.get("/api/patients/PAR-RESCHED").json
        self.assertFalse(patient_resched["has_pending_external_alert"])

        # Auto-rescheduled when medication_date > today_shanghai and is_rescheduled omitted
        tomorrow = (shanghai_today() + timedelta(days=1)).isoformat()
        rx_auto = self.create((True,), patient_no="PAR-AUTO", medication_date=tomorrow)
        self.assertTrue(rx_auto["is_rescheduled"])
        self.assertEqual(rx_auto["external_delivery_status"], "PRE_ARRANGED")

    def test_external_delivery_toggle_endpoint_and_notifications(self):
        rx_in = self.create((False,), patient_no="DELIV-IN")
        self.assertEqual(
            self.client.post(
                f"/api/prescriptions/{rx_in['id']}/external-delivery",
                json={"status": "ARRIVED"},
            ).status_code,
            400,
        )

        rx = self.create((False, True), patient_no="DELIV-BOTH")
        # Advance 10 -> 20 -> 30 (now DELIVERING before patient even checks in at 40)
        for _ in range(2):
            self.client.post(f"/api/prescriptions/{rx['id']}/advance")

        p_before = self.client.get("/api/patients/DELIV-BOTH").json
        self.assertTrue(p_before["has_pending_external_alert"])

        # Mark ARRIVED before stage 40
        res_arrived = self.client.post(
            f"/api/prescriptions/{rx['id']}/external-delivery",
            json={"status": "ARRIVED"},
        )
        self.assertEqual(res_arrived.status_code, 200)
        rx_arr = res_arrived.json["prescription"]
        self.assertEqual(rx_arr["external_delivery_status"], "ARRIVED")
        self.assertIsNotNone(rx_arr["external_arrived_at"])

        # Verify DELIVERY ProgressLog and PatientNotification created on ARRIVED
        deliv_logs = ProgressLog.query.filter_by(
            prescription_id=rx["id"], action_type="DELIVERY"
        ).all()
        self.assertEqual(len(deliv_logs), 1)
        deliv_notifs = PatientNotification.query.filter_by(
            prescription_id=rx["id"], event_type="DELIVERY"
        ).all()
        self.assertEqual(len(deliv_notifs), 1)
        self.assertEqual(deliv_notifs[0].title, "自备药到院通知")
        self.assertIn("自备药已送达静配中心完成检收", deliv_notifs[0].message)
        self.assertIsInstance(deliv_notifs[0].card_payload, dict)

        p_arrived = self.client.get("/api/patients/DELIV-BOTH").json
        self.assertFalse(p_arrived["has_pending_external_alert"])

        # Revert ARRIVED -> DELIVERING stays silent (no new notification created)
        res_back = self.client.post(
            f"/api/prescriptions/{rx['id']}/external-delivery",
            json={"status": "DELIVERING"},
        )
        self.assertEqual(res_back.status_code, 200)
        self.assertEqual(res_back.json["prescription"]["external_delivery_status"], "DELIVERING")
        self.assertIsNone(res_back.json["prescription"]["external_arrived_at"])
        self.assertEqual(
            PatientNotification.query.filter_by(
                prescription_id=rx["id"], event_type="DELIVERY"
            ).count(),
            1,
        )

        # Invalid status rejected
        self.assertEqual(
            self.client.post(
                f"/api/prescriptions/{rx['id']}/external-delivery",
                json={"status": "INVALID"},
            ).status_code,
            400,
        )

        # Advance to 63 -> toggling delivery rejected when progress_id >= 63
        self.client.post(f"/api/prescriptions/{rx['id']}/advance")  # 30 -> 40
        self.client.post(f"/api/prescriptions/{rx['id']}/advance")  # 40 -> 63
        self.assertEqual(
            self.client.post(
                f"/api/prescriptions/{rx['id']}/external-delivery",
                json={"status": "DELIVERING"},
            ).status_code,
            400,
        )

    def test_stage40_populates_dual_live_xgboost_predictions_for_all_pathways(self):
        self.prediction.stop()
        models_dir = str(Path(__file__).resolve().parents[1] / "models")
        self.app.config["MODEL_DIR"] = models_dir
        try:
            for pathway, items in [
                (
                    "IN_HOUSE",
                    [
                        {"drug_name": "0.9%氯化钠注射液（四药250ml-中选）", "specification": "250ml/袋", "is_external": False},
                        {"drug_name": "奥沙利铂注射液（艾恒）", "specification": "50mg/瓶", "is_external": False},
                    ],
                ),
                (
                    "EXTERNAL",
                    [
                        {"drug_name": "(自备)帕博利珠单抗注射液（可瑞达）", "specification": "100mg/4ml", "is_external": True},
                    ],
                ),
                (
                    "BOTH",
                    [
                        {"drug_name": "0.9%氯化钠注射液（四药250ml-中选）", "specification": "250ml/袋", "is_external": False},
                        {"drug_name": "(自备)特瑞普利单抗注射液（80mg拓益）", "specification": "80mg/支", "is_external": True},
                    ],
                ),
            ]:
                with self.subTest(pathway=pathway):
                    res = self.client.post(
                        "/api/prescriptions",
                        json={"patient_no": f"DUAL-{pathway}", "items": items},
                    )
                    self.assertEqual(res.status_code, 201)
                    rx_id = res.json["prescription"]["id"]
                    for _ in range(3):  # 10 -> 20 -> 30 -> 40
                        adv = self.client.post(f"/api/prescriptions/{rx_id}/advance")
                        self.assertEqual(adv.status_code, 200)
                    rx40 = adv.json["prescription"]
                    self.assertEqual(rx40["progress_id"], 40)
                    self.assertIsNotNone(rx40["predicted_total_wait_mins"])
                    self.assertIsNotNone(rx40["predicted_wait_mins"])
                    self.assertGreater(rx40["predicted_total_wait_mins"], 0)
                    self.assertGreater(rx40["predicted_wait_mins"], 0)
        finally:
            self.prediction.start()

    def test_invalid_prescription_inputs_do_not_write(self):
        good = {"patient_no": "TEST", "items": [{"drug_name": "test"}]}
        for payload in [
            [],
            {"patient_no": 123, "items": good["items"]},
            dict(good, items=["bad"]),
            dict(good, patient_no="x" * 65),
            dict(good, items=[{"drug_name": 123}]),
            dict(good, items=[{"drug_name": "test", "is_external": "false"}]),
            dict(good, is_rescheduled="true"),
        ]:
            with self.subTest(payload=payload):
                response = self.client.post("/api/prescriptions", json=payload)
                self.assertEqual(response.status_code, 400)
                self.assertIn("error", response.json)
        self.assertEqual(Prescription.query.count(), 0)

    def test_bad_json_rejected_on_all_body_endpoints(self):
        rx = self.create()
        for url in [
            "/api/prescriptions",
            "/api/predict",
            "/api/checkin-policy/evaluate",
            f"/api/prescriptions/{rx['id']}/external-delivery",
            f"/api/prescriptions/{rx['id']}/simulate-delay",
            f"/api/notifications/{rx['id']}/acknowledge",
        ]:
            with self.subTest(url=url):
                self.assertEqual(
                    self.client.post(url, data="{", content_type="application/json").status_code,
                    400,
                )
                self.assertEqual(self.client.post(url, json=[]).status_code, 400)

    def test_note_can_be_cleared_but_omission_preserves_it(self):
        rx = self.create()
        url = f"/api/notifications/{rx['id']}/acknowledge"
        self.client.post(url, json={"exception_note": "test-note"})
        self.assertEqual(
            self.client.post(url, json={}).json["prescription"]["exception_note"], "test-note"
        )
        self.assertIsNone(
            self.client.post(url, json={"exception_note": "  "}).json["prescription"]["exception_note"]
        )
        self.assertEqual(
            self.client.post(url, json={"exception_note": 123}).status_code, 400
        )

    def test_undo_preserves_elapsed_and_overdue(self):
        rx = self.create()
        url = f"/api/prescriptions/{rx['id']}"
        for _ in range(4):
            self.client.post(url + "/advance")
        row = db.session.get(Prescription, rx["id"])
        row.compounding_time = row.step_entered_at = utc_now() - timedelta(minutes=68)
        db.session.commit()
        self.client.post(url + "/advance")
        restored = self.client.post(url + "/undo").json["prescription"]
        self.assertEqual(restored["progress_id"], 63)
        self.assertGreaterEqual(restored["elapsed_mins"], 68)
        self.assertTrue(restored["is_overdue"])
        self.assertEqual(restored["step_entered_at"], restored["compounding_time"])

    def test_non_finite_multiplier_uses_default_and_delay_is_rejected(self):
        rx = self.create()
        row = db.session.get(Prescription, rx["id"])
        row.progress_id = 63
        row.predicted_wait_mins = 10
        row.step_entered_at = row.compounding_time = utc_now() - timedelta(minutes=60)
        db.session.commit()
        for value in ["NaN", "Infinity", "-Infinity"]:
            with self.subTest(value=value):
                result = self.client.get("/api/notifications", query_string={"multiplier": value})
                self.assertEqual(result.json["multiplier"], 1.5)
                self.assertEqual(result.json["total_count"], 1)
                result = self.client.get("/api/prescriptions", query_string={"multiplier": value})
                self.assertTrue(result.json["prescriptions"][0]["is_overdue"])
        for value in ["NaN", "Infinity", -1, 0, True, 1e100]:
            self.assertEqual(
                self.client.post(
                    f"/api/prescriptions/{rx['id']}/simulate-delay", json={"minutes": value}
                ).status_code,
                400,
            )
        self.assertEqual(
            self.client.post(f"/api/prescriptions/{rx['id']}/simulate-delay").status_code,
            200,
        )

    def test_prediction_parameter_validation(self):
        for payload in [
            {"stage": 123},
            {"drug_names": [None]},
            {"pathway": 123},
            {"pivas_waiting_queue": float("inf")},
            {"drug_count": 1.5},
            {"recent_15m_checkins": -1},
            {"is_scheduled_later": "false"},
            {"is_rescheduled": "true"},
            {"has_ext": "yes"},
        ]:
            with self.subTest(payload=payload):
                self.assertEqual(
                    self.client.post("/api/predict", json=payload).status_code, 400
                )
        for stage in ("checkin_to_verify", "checkin_to_compound", "compound_to_verify"):
            self.assertEqual(
                self.client.post(
                    "/api/predict",
                    json={
                        "stage": stage,
                        "pivas_waiting_queue": "1",
                        "is_scheduled_later": False,
                        "is_rescheduled": False,
                        "has_ext": True,
                    },
                ).status_code,
                200,
            )

    def test_drug_catalog_endpoint_and_fallback(self):
        models_dir = str(Path(__file__).resolve().parents[1] / "models")
        self.app.config["MODEL_DIR"] = models_dir
        res = self.client.get("/api/drugs/catalog")
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.json["total_entries"], 298)
        self.assertEqual(
            res.json["entries"][0]["drug_name"], "0.9%氯化钠注射液（四药100ml中选）"
        )
        self.assertFalse(res.json["entries"][0]["is_external"])

        filtered = self.client.get("/api/drugs/catalog", query_string={"q": "(双鹤-中选)"})
        self.assertEqual(filtered.status_code, 200)
        self.assertGreaterEqual(filtered.json["total_entries"], 3)
        self.assertTrue(
            any(
                e["drug_name"] == "5%葡萄糖注射液（双鹤-中选）"
                for e in filtered.json["entries"]
            )
        )

        self.app.config["MODEL_DIR"] = "/nonexistent/models/dir"
        fallback = self.client.get("/api/drugs/catalog")
        self.assertEqual(fallback.status_code, 200)
        self.assertEqual(fallback.json["version"], "1.0.0-fallback")
        self.assertGreater(fallback.json["total_entries"], 0)

    def test_parse_item_volume_ml_rules(self):
        cases = [
            ("0.9%氯化钠注射液（四药100ml中选）", "100ml/袋", 100),
            ("0.9%氯化钠注射液（四药250ml-中选）", "250ml/袋", 250),
            ("0.9%氯化钠注射液（四药500ml-中选）", "500ml/软袋", 500),
            ("复方氯化钠注射液（林格氏）", "500ml/瓶", 500),
            ("0.9%氯化钠注射液（全角测试）", "２５０ｍｌ/袋", 250),
            ("0.9%氯化钠注射液（四药100ml中选）", None, 100),
            ("盐酸苯海拉明注射液", "1ml:20mg*10支/盒", 0),
            ("灭菌注射用水(5ml浦月)", "5ml*50支/盒", 0),
            ("阿瑞匹坦注射液", "18ml:130mg/瓶", 0),
            ("(自备)雷莫西尤单抗注射液", "50mL:500mg/瓶", 0),
            ("(自备)帕博利珠单抗注射液（可瑞达）", "100mg/4ml", 0),
            ("培美曲塞二钠（力比泰）", "500mg/瓶", 0),
        ]
        for drug_name, spec, expected in cases:
            with self.subTest(drug_name=drug_name, spec=spec):
                self.assertEqual(parse_item_volume_ml(drug_name, spec), expected)

        total = compute_prescription_volume_ml(
            [
                {"drug_name": "0.9%氯化钠注射液（四药500ml-中选）", "specification": "500ml/袋"},
                {"drug_name": "0.9%氯化钠注射液（四药250ml-中选）", "specification": "250ml/袋"},
                {"drug_name": "盐酸苯海拉明注射液", "specification": "1ml:20mg*10支/盒"},
                {"drug_name": "(自备)雷莫西尤单抗注射液", "specification": "50mL:500mg/瓶"},
            ]
        )
        self.assertEqual(total, 750)

    def test_checkin_eligibility_schedule_and_afternoon_cutoffs(self):
        res_morning = evaluate_checkin_eligibility(1000, resolve_eval_time("09:30"))
        self.assertEqual(res_morning["status"], "OK")
        self.assertIsNone(res_morning["current_slot_cap_ml"])
        self.assertEqual(res_morning["latest_checkin_time"], "12:10")
        self.assertFalse(res_morning["requires_reschedule"])

        res_morning_tight = evaluate_checkin_eligibility(800, resolve_eval_time("11:50"))
        self.assertEqual(res_morning_tight["status"], "TIGHT")
        self.assertFalse(res_morning_tight["requires_reschedule"])

        res_lunch_high = evaluate_checkin_eligibility(750, resolve_eval_time("12:30"))
        self.assertEqual(res_lunch_high["status"], "RESCHEDULE_REQUIRED")
        self.assertTrue(res_lunch_high["requires_reschedule"])
        res_lunch_low = evaluate_checkin_eligibility(500, resolve_eval_time("12:30"))
        self.assertEqual(res_lunch_low["status"], "OUTSIDE_HOURS")
        self.assertFalse(res_lunch_low["requires_reschedule"])

        slot_cases = [
            ("14:00", 700, 750, 700, "14:29"),
            ("14:30", 600, 650, 600, "14:59"),
            ("15:00", 500, 550, 500, "15:29"),
            ("15:30", 400, 450, 400, "15:59"),
            ("16:00", 300, 350, 300, "16:20"),
        ]
        for time_str, ok_vol, over_vol, cap, expected_latest in slot_cases:
            with self.subTest(time_str=time_str, cap=cap):
                dt = resolve_eval_time(time_str)
                eligible = evaluate_checkin_eligibility(ok_vol, dt)
                self.assertIn(eligible["status"], ("OK", "TIGHT"))
                self.assertFalse(eligible["requires_reschedule"])
                self.assertEqual(eligible["current_slot_cap_ml"], cap)
                self.assertEqual(eligible["latest_checkin_time"], expected_latest)

                rejected = evaluate_checkin_eligibility(over_vol, dt, has_external=True)
                self.assertEqual(rejected["status"], "RESCHEDULE_REQUIRED")
                self.assertTrue(rejected["requires_reschedule"])
                self.assertEqual(rejected["current_slot_cap_ml"], cap)
                self.assertIn(CLINIC_PHONE, rejected["message"])
                self.assertIn("社会药房", rejected["message"])

        res_afternoon_ok = evaluate_checkin_eligibility(300, resolve_eval_time("14:15"))
        self.assertEqual(res_afternoon_ok["status"], "OK")
        self.assertFalse(res_afternoon_ok["requires_reschedule"])

        res_afternoon_tight = evaluate_checkin_eligibility(500, resolve_eval_time("15:05"))
        self.assertEqual(res_afternoon_tight["status"], "TIGHT")
        self.assertFalse(res_afternoon_tight["requires_reschedule"])

        res_closed = evaluate_checkin_eligibility(100, resolve_eval_time("16:21"))
        self.assertEqual(res_closed["status"], "OUTSIDE_HOURS")
        self.assertEqual(res_closed["current_slot_cap_ml"], 0)
        self.assertTrue(res_closed["requires_reschedule"])

        res_weekend = evaluate_checkin_eligibility(100, resolve_eval_time("WEEKEND"))
        self.assertEqual(res_weekend["status"], "OUTSIDE_HOURS")
        self.assertFalse(res_weekend["is_weekday"])
        self.assertTrue(res_weekend["requires_reschedule"])

    def test_checkin_policy_endpoints_and_sim_time(self):
        post_res = self.client.post(
            "/api/prescriptions",
            json={
                "patient_no": "0103598777",
                "patient_name": "赵敏",
                "items": [
                    {"drug_name": "0.9%氯化钠注射液（四药500ml-中选）", "specification": "500ml/袋", "is_external": False},
                    {"drug_name": "0.9%氯化钠注射液（四药250ml-中选）", "specification": "250ml/袋", "is_external": False},
                    {"drug_name": "(自备)信迪利单抗注射液（达伯舒）", "specification": "100mg/10ml", "is_external": True},
                ],
            },
        )
        self.assertEqual(post_res.status_code, 201)
        self.assertEqual(post_res.json["prescription"]["volume_ml"], 750)

        morning_patient = self.client.get(
            "/api/patients/0103598777", query_string={"sim_time": "09:30"}
        )
        self.assertEqual(morning_patient.status_code, 200)
        self.assertTrue(morning_patient.json["show_checkin_notice"])
        self.assertEqual(morning_patient.json["checkin_eligibility"]["total_volume_ml"], 750)
        self.assertEqual(morning_patient.json["checkin_eligibility"]["status"], "OK")
        self.assertEqual(morning_patient.json["checkin_eligibility"]["latest_checkin_time"], "12:10")

        afternoon_patient = self.client.get(
            "/api/patients/0103598777", query_string={"sim_time": "14:15"}
        )
        self.assertEqual(afternoon_patient.status_code, 200)
        self.assertEqual(
            afternoon_patient.json["checkin_eligibility"]["status"], "RESCHEDULE_REQUIRED"
        )
        self.assertTrue(afternoon_patient.json["checkin_eligibility"]["requires_reschedule"])

        list_res = self.client.get(
            "/api/prescriptions", query_string={"status": "pending", "sim_time": "15:10"}
        )
        self.assertEqual(list_res.status_code, 200)
        rx = list_res.json["prescriptions"][0]
        self.assertEqual(rx["volume_ml"], 750)
        self.assertEqual(rx["checkin_eligibility"]["status"], "RESCHEDULE_REQUIRED")

        eval_res = self.client.post(
            "/api/checkin-policy/evaluate",
            json={
                "items": [{"drug_name": "0.9%氯化钠注射液", "specification": "500ml/袋"}],
                "sim_time": "15:10",
                "has_external": True,
            },
        )
        self.assertEqual(eval_res.status_code, 200)
        self.assertEqual(eval_res.json["total_volume_ml"], 500)
        self.assertEqual(eval_res.json["checkin_eligibility"]["status"], "TIGHT")

    def test_edit_prescription_stage40_and_stage63_recalculates_xgboost(self):
        self.prediction.stop()
        models_dir = str(Path(__file__).resolve().parents[1] / "models")
        self.app.config["MODEL_DIR"] = models_dir
        try:
            create_res = self.client.post(
                "/api/prescriptions",
                json={
                    "patient_no": "EDIT-P40",
                    "patient_name": "测试患者",
                    "items": [
                        {"drug_name": "0.9%氯化钠注射液（四药100ml中选）", "specification": "100ml/袋", "is_external": False},
                    ],
                },
            )
            self.assertEqual(create_res.status_code, 201)
            rx_id = create_res.json["prescription"]["id"]
            for _ in range(3):  # 10 -> 20 -> 30 -> 40
                self.client.post(f"/api/prescriptions/{rx_id}/advance")

            edit_res = self.client.put(
                f"/api/prescriptions/{rx_id}",
                json={
                    "items": [
                        {"drug_name": "0.9%氯化钠注射液（四药100ml中选）", "specification": "100ml/袋", "is_external": False},
                        {"drug_name": "0.9%氯化钠注射液（四药250ml-中选）", "specification": "250ml/袋", "is_external": False},
                        {"drug_name": "注射用培美曲塞二钠", "specification": "500mg/瓶", "is_external": False},
                    ],
                    "edit_note": "补充培美曲塞及溶媒",
                },
            )
            self.assertEqual(edit_res.status_code, 200)
            edited = edit_res.json["prescription"]
            self.assertEqual(edited["progress_id"], 40)
            self.assertEqual(edited["volume_ml"], 350)
            self.assertTrue(edited["is_prescription_edited"])
            self.assertIsNotNone(edited["prescription_edited_at"])
            self.assertIn("补液量 100 ml → 350 ml", edited["edit_summary"])
            self.assertIn("补充培美曲塞及溶媒", edited["edit_summary"])
            self.assertIsNotNone(edited["predicted_total_wait_mins"])
            self.assertIsNotNone(edited["predicted_wait_mins"])
            self.assertGreater(edited["predicted_total_wait_mins"], 0)
            self.assertGreater(edited["predicted_wait_mins"], 0)

            edit_logs = ProgressLog.query.filter_by(
                prescription_id=rx_id, action_type="EDIT"
            ).all()
            self.assertEqual(len(edit_logs), 1)

            # Advance to stage 63, acknowledge alert, then edit at stage 63
            self.client.post(f"/api/prescriptions/{rx_id}/advance")
            self.client.post(
                f"/api/notifications/{rx_id}/acknowledge", json={"exception_note": "已关注"}
            )
            edit63_res = self.client.put(
                f"/api/prescriptions/{rx_id}",
                json={
                    "items": [
                        {"drug_name": "0.9%氯化钠注射液（四药100ml中选）", "specification": "100ml/袋", "is_external": False},
                        {"drug_name": "奥沙利铂注射液（艾恒）", "specification": "50mg/瓶", "is_external": False},
                    ],
                },
            )
            self.assertEqual(edit63_res.status_code, 200)
            edited63 = edit63_res.json["prescription"]
            self.assertEqual(edited63["progress_id"], 63)
            self.assertFalse(edited63["alert_acknowledged"])
            self.assertIsNotNone(edited63["predicted_total_wait_mins"])
            self.assertIsNotNone(edited63["predicted_wait_mins"])
            self.assertGreater(edited63["predicted_wait_mins"], 0)
        finally:
            self.prediction.start()

    def test_edit_pre_checkin_volume_flips_cutoff_eligibility(self):
        create_res = self.client.post(
            "/api/prescriptions",
            json={
                "patient_no": "EDIT-VOL",
                "items": [
                    {"drug_name": "0.9%氯化钠注射液（四药100ml中选）", "specification": "100ml/袋", "is_external": False},
                ],
            },
        )
        rx_id = create_res.json["prescription"]["id"]

        before = self.client.get(
            "/api/patients/EDIT-VOL", query_string={"sim_time": "15:10"}
        ).json
        self.assertEqual(before["checkin_eligibility"]["total_volume_ml"], 100)
        self.assertEqual(before["checkin_eligibility"]["status"], "OK")
        self.assertFalse(before["has_edited_prescription"])

        edit_res = self.client.put(
            f"/api/prescriptions/{rx_id}",
            query_string={"sim_time": "15:10"},
            json={
                "items": [
                    {"drug_name": "0.9%氯化钠注射液（四药100ml中选）", "specification": "100ml/袋", "is_external": False},
                    {"drug_name": "0.9%氯化钠注射液（四药500ml-中选）", "specification": "500ml/袋", "is_external": False},
                ],
            },
        )
        self.assertEqual(edit_res.status_code, 200)
        self.assertEqual(edit_res.json["prescription"]["volume_ml"], 600)
        self.assertEqual(
            edit_res.json["prescription"]["checkin_eligibility"]["status"],
            "RESCHEDULE_REQUIRED",
        )
        self.assertTrue(
            edit_res.json["prescription"]["checkin_eligibility"]["requires_reschedule"]
        )

        after = self.client.get(
            "/api/patients/EDIT-VOL", query_string={"sim_time": "15:10"}
        ).json
        self.assertTrue(after["has_edited_prescription"])
        self.assertEqual(after["checkin_eligibility"]["total_volume_ml"], 600)
        self.assertEqual(after["checkin_eligibility"]["status"], "RESCHEDULE_REQUIRED")

    def test_edit_in_house_stage63_or_70_adding_external_rolls_back_to_40_delivering(self):
        for start_steps, target_pathway, new_items, expected_ext in [
            (
                4,  # 10 -> 20 -> 30 -> 40 -> 63
                "BOTH",
                [
                    {"drug_name": "0.9%氯化钠注射液", "specification": "100ml/袋", "is_external": False},
                    {"drug_name": "(自备)帕博利珠单抗注射液", "specification": "100mg/4ml", "is_external": True},
                ],
                "(自备)帕博利珠单抗注射液",
            ),
            (
                5,  # 10 -> 20 -> 30 -> 40 -> 63 -> 70
                "EXTERNAL",
                [
                    {"drug_name": "(自备)信迪利单抗注射液", "specification": "100mg/10ml", "is_external": True},
                ],
                "(自备)信迪利单抗注射液",
            ),
        ]:
            with self.subTest(start_steps=start_steps, target_pathway=target_pathway):
                patient_no = f"EDIT-ROLLBACK-{start_steps}-{target_pathway}"
                create_res = self.client.post(
                    "/api/prescriptions",
                    json={
                        "patient_no": patient_no,
                        "items": [
                            {"drug_name": "0.9%氯化钠注射液", "specification": "100ml/袋", "is_external": False}
                        ],
                    },
                )
                rx_id = create_res.json["prescription"]["id"]
                for _ in range(start_steps):
                    self.assertEqual(
                        self.client.post(f"/api/prescriptions/{rx_id}/advance").status_code,
                        200,
                    )

                edit_res = self.client.put(
                    f"/api/prescriptions/{rx_id}", json={"items": new_items}
                )
                self.assertEqual(edit_res.status_code, 200)
                rx = edit_res.json["prescription"]
                self.assertEqual(rx["pathway"], target_pathway)
                self.assertEqual(rx["progress_id"], 40)
                self.assertEqual(rx["external_delivery_status"], "DELIVERING")
                self.assertIsNone(rx["compounding_time"])
                self.assertIsNone(rx["verification_time"])
                self.assertIsNotNone(rx["predicted_total_wait_mins"])
                self.assertIsNotNone(rx["predicted_wait_mins"])

                patient = self.client.get(f"/api/patients/{patient_no}").json
                self.assertTrue(patient["has_pending_external_alert"])
                self.assertTrue(patient["has_edited_prescription"])
                self.assertIn(expected_ext, patient["pending_external_drugs"])

                # Undo after EDIT log steps cleanly from 40 -> 30
                undo_res = self.client.post(f"/api/prescriptions/{rx_id}/undo")
                self.assertEqual(undo_res.status_code, 200)
                self.assertEqual(undo_res.json["prescription"]["progress_id"], 30)

        # Switching EXTERNAL -> IN_HOUSE clears external_delivery_status to NOT_APPLICABLE
        create_ext = self.client.post(
            "/api/prescriptions",
            json={
                "patient_no": "EDIT-TO-IH",
                "items": [{"drug_name": "(自备)贝伐珠单抗", "specification": "100mg/4ml", "is_external": True}],
            },
        )
        rx_ext_id = create_ext.json["prescription"]["id"]
        for _ in range(3):  # 10 -> 20 -> 30 -> 40
            self.client.post(f"/api/prescriptions/{rx_ext_id}/advance")

        edit_ih = self.client.put(
            f"/api/prescriptions/{rx_ext_id}",
            json={"items": [{"drug_name": "0.9%氯化钠注射液", "specification": "250ml/袋", "is_external": False}]},
        )
        self.assertEqual(edit_ih.status_code, 200)
        rx_ih = edit_ih.json["prescription"]
        self.assertEqual(rx_ih["pathway"], "IN_HOUSE")
        self.assertEqual(rx_ih["external_delivery_status"], "NOT_APPLICABLE")
        self.assertIsNone(rx_ih["external_arrived_at"])
        self.assertEqual(rx_ih["progress_id"], 40)

        # Reject bad JSON / empty items / completed prescription (stage 80)
        self.assertEqual(
            self.client.put(
                f"/api/prescriptions/{rx_ext_id}", data="{", content_type="application/json"
            ).status_code,
            400,
        )
        self.assertEqual(
            self.client.put(f"/api/prescriptions/{rx_ext_id}", json={"items": []}).status_code,
            400,
        )

        for _ in range(3):  # 40 -> 63 -> 70 -> 80
            self.client.post(f"/api/prescriptions/{rx_ext_id}/advance")
        completed_edit = self.client.put(
            f"/api/prescriptions/{rx_ext_id}",
            json={"items": [{"drug_name": "0.9%氯化钠注射液", "specification": "100ml/袋", "is_external": False}]},
        )
        self.assertEqual(completed_edit.status_code, 400)
        self.assertIn("已完成用药", completed_edit.json["error"])

    def test_checkin_policy_boundary_matrix(self):
        matrix = [
            ("09:30", 750, "OK", "12:10", None, False),
            ("12:15", 750, "RESCHEDULE_REQUIRED", "12:10", 0, True),
            ("12:15", 300, "OUTSIDE_HOURS", "16:20", 0, False),
            ("14:29", 700, "TIGHT", "14:29", 700, False),
            ("14:29", 750, "RESCHEDULE_REQUIRED", "12:10", 700, True),
            ("14:30", 600, "TIGHT", "14:59", 600, False),
            ("14:30", 650, "RESCHEDULE_REQUIRED", "14:29", 600, True),
            ("15:29", 500, "TIGHT", "15:29", 500, False),
            ("15:30", 400, "TIGHT", "15:59", 400, False),
            ("15:30", 450, "RESCHEDULE_REQUIRED", "15:29", 400, True),
            ("16:20", 300, "TIGHT", "16:20", 300, False),
            ("16:21", 100, "OUTSIDE_HOURS", "16:20", 0, True),
            ("WEEKEND", 100, "OUTSIDE_HOURS", "16:20", 0, True),
            ("WEEKEND", 750, "OUTSIDE_HOURS", "12:10", 0, True),
        ]
        for sim, vol, exp_status, exp_latest, exp_cap, exp_resched in matrix:
            with self.subTest(sim=sim, vol=vol):
                res = evaluate_checkin_eligibility(vol, resolve_eval_time(sim))
                self.assertEqual(res["status"], exp_status)
                self.assertEqual(res["latest_checkin_time"], exp_latest)
                self.assertEqual(res["current_slot_cap_ml"], exp_cap)
                self.assertEqual(res["requires_reschedule"], exp_resched)

    def test_patient_notifications_wechat_rules_silent_stages_and_read(self):
        # 1. IN_HOUSE full lifecycle: 10->20, 20->30, 30->40, 40->63 (SILENT), 63->70, 70->80
        create_ih = self.client.post(
            "/api/prescriptions",
            json={
                "patient_no": "NOTIF-IH",
                "patient_name": "通知测试院内",
                "items": [
                    {"drug_name": "0.9%氯化钠注射液（四药250ml-中选）", "specification": "250ml/袋", "is_external": False},
                ],
            },
        )
        self.assertEqual(create_ih.status_code, 201)
        ih_id = create_ih.json["prescription"]["id"]

        p0 = self.client.get("/api/patients/NOTIF-IH").json
        self.assertEqual(p0["unread_notification_count"], 0)
        self.assertEqual(p0["notifications"], [])

        # 10 -> 20: 门诊待缴费通知 (IN_HOUSE must omit external_tip)
        self.assertEqual(self.client.post(f"/api/prescriptions/{ih_id}/advance").status_code, 200)
        n20 = self.client.get("/api/patients/NOTIF-IH").json["notifications"][0]
        self.assertEqual(n20["title"], "门诊待缴费通知")
        self.assertIsInstance(n20["card_payload"], dict)
        self.assertNotIn("external_tip", n20["card_payload"])
        row_labels_20 = [r["label"] for r in n20["card_payload"]["rows"]]
        self.assertEqual(row_labels_20, ["就诊号", "姓名", "处方号", "就诊日期", "就诊科室"])

        # 20 -> 30: 门诊缴费成功通知 (NO 审方 / 处方审核)
        self.assertEqual(self.client.post(f"/api/prescriptions/{ih_id}/advance").status_code, 200)
        n30 = self.client.get("/api/patients/NOTIF-IH").json["notifications"][0]
        self.assertEqual(n30["title"], "门诊缴费成功通知")
        blob30 = f"{n30['title']} {n30['message']} {n30['card_payload']}"
        self.assertNotIn("审方", blob30)
        self.assertNotIn("处方审核", blob30)

        # 30 -> 40: 已报到成功通知 with live XGBoost predicted_total_wait_mins (mocked 32.0)
        self.assertEqual(self.client.post(f"/api/prescriptions/{ih_id}/advance").status_code, 200)
        n40 = self.client.get("/api/patients/NOTIF-IH").json["notifications"][0]
        self.assertEqual(n40["title"], "已报到成功通知")
        self.assertEqual(n40["card_payload"]["predicted_total_wait_mins"], 32)
        blob40 = f"{n40['title']} {n40['message']} {n40['card_payload']}"
        self.assertIn("约 32 分钟", blob40)
        self.assertNotIn("审方", blob40)
        self.assertNotIn("处方审核", blob40)

        # Edit at stage 40 -> 处方变更通知 with updated 预计总等待
        edit_res = self.client.put(
            f"/api/prescriptions/{ih_id}",
            json={
                "items": [
                    {"drug_name": "0.9%氯化钠注射液（四药250ml-中选）", "specification": "250ml/袋", "is_external": False},
                    {"drug_name": "顺铂注射液", "specification": "30mg/支", "is_external": False},
                ],
                "edit_note": "增加化疗药",
            },
        )
        self.assertEqual(edit_res.status_code, 200)
        p_after_edit = self.client.get("/api/patients/NOTIF-IH").json
        self.assertEqual(len(p_after_edit["notifications"]), 4)
        self.assertEqual(p_after_edit["notifications"][0]["event_type"], "EDIT")
        self.assertEqual(p_after_edit["notifications"][0]["title"], "处方变更通知")
        self.assertIn("增加化疗药", p_after_edit["notifications"][0]["message"])
        self.assertEqual(
            p_after_edit["notifications"][0]["card_payload"]["predicted_total_wait_mins"],
            32,
        )

        # Undo 40 -> 30 -> pushes 进度撤回通知 (event_type='UNDO') with card_payload
        self.assertEqual(self.client.post(f"/api/prescriptions/{ih_id}/undo").status_code, 200)
        p_after_undo = self.client.get("/api/patients/NOTIF-IH").json
        self.assertEqual(len(p_after_undo["notifications"]), 5)
        self.assertEqual(p_after_undo["unread_notification_count"], 5)
        undo_notif = p_after_undo["notifications"][0]
        self.assertEqual(undo_notif["event_type"], "UNDO")
        self.assertEqual(undo_notif["from_progress_id"], 40)
        self.assertEqual(undo_notif["to_progress_id"], 30)
        self.assertEqual(undo_notif["title"], "进度撤回通知")
        self.assertIn("撤回至「药师处方审核」", undo_notif["message"])
        self.assertIsInstance(undo_notif["card_payload"], dict)
        undo_labels = [r["label"] for r in undo_notif["card_payload"]["rows"]]
        self.assertEqual(undo_labels, ["姓名", "处方号", "撤回详情", "温馨提示"])

        # Re-advance 30 -> 40 (adds 6th notification), then 40 -> 63 -> SILENT!
        self.assertEqual(self.client.post(f"/api/prescriptions/{ih_id}/advance").status_code, 200)
        count_at_40 = len(self.client.get("/api/patients/NOTIF-IH").json["notifications"])
        self.assertEqual(count_at_40, 6)

        self.assertEqual(self.client.post(f"/api/prescriptions/{ih_id}/advance").status_code, 200)
        p_at_63 = self.client.get("/api/patients/NOTIF-IH").json
        self.assertEqual(len(p_at_63["notifications"]), 6)
        self.assertFalse(any(n["to_progress_id"] == 63 for n in p_at_63["notifications"]))
        self.assertFalse(any("调配" in n["title"] for n in p_at_63["notifications"]))

        # Undo 63 -> 40 -> pushes 进度撤回通知 including recalculated 预计总等待
        self.assertEqual(self.client.post(f"/api/prescriptions/{ih_id}/undo").status_code, 200)
        undo_40 = self.client.get("/api/patients/NOTIF-IH").json["notifications"][0]
        self.assertEqual(undo_40["event_type"], "UNDO")
        self.assertEqual(undo_40["title"], "进度撤回通知")
        self.assertEqual(undo_40["card_payload"]["predicted_total_wait_mins"], 32)
        self.assertIn("预计总等待", [r["label"] for r in undo_40["card_payload"]["rows"]])

        # Re-advance 40 -> 63 (still SILENT) -> 70: 药品配送通知 (NOT 药品复核完成通知)
        self.assertEqual(self.client.post(f"/api/prescriptions/{ih_id}/advance").status_code, 200)
        self.assertEqual(len(self.client.get("/api/patients/NOTIF-IH").json["notifications"]), 7)
        self.assertEqual(self.client.post(f"/api/prescriptions/{ih_id}/advance").status_code, 200)
        n70 = self.client.get("/api/patients/NOTIF-IH").json["notifications"][0]
        self.assertEqual(n70["title"], "药品配送通知")
        self.assertIn("药品已复核，正配送至治疗区", n70["message"])

        # 70 -> 80: 输液完成通知
        self.assertEqual(self.client.post(f"/api/prescriptions/{ih_id}/advance").status_code, 200)
        p_done = self.client.get("/api/patients/NOTIF-IH").json
        self.assertEqual(p_done["notifications"][0]["title"], "输液完成通知")
        self.assertEqual(p_done["unread_notification_count"], 9)

        # Mark single notification read + reject bad ids + mark all read
        single_id = p_done["notifications"][0]["id"]
        read_one = self.client.post(
            "/api/patients/NOTIF-IH/notifications/read",
            json={"notification_ids": [single_id]},
        )
        self.assertEqual(read_one.status_code, 200)
        self.assertEqual(read_one.json["updated_count"], 1)
        self.assertEqual(read_one.json["unread_notification_count"], 8)

        self.assertEqual(
            self.client.post(
                "/api/patients/NOTIF-IH/notifications/read",
                json={"notification_ids": ["bad"]},
            ).status_code,
            400,
        )

        read_all = self.client.post(
            "/api/patients/NOTIF-IH/notifications/read", json={}
        )
        self.assertEqual(read_all.status_code, 200)
        self.assertEqual(read_all.json["updated_count"], 8)
        self.assertEqual(read_all.json["unread_notification_count"], 0)

        p_final = self.client.get("/api/patients/NOTIF-IH").json
        self.assertEqual(p_final["unread_notification_count"], 0)
        self.assertTrue(all(n["is_read"] for n in p_final["notifications"]))

        # 2. EXTERNAL/BOTH checks: external pharmacy desk tip on 10->20 + rescheduled note on 30->40
        create_ext = self.client.post(
            "/api/prescriptions",
            json={
                "patient_no": "NOTIF-EXT",
                "patient_name": "外购测试",
                "is_rescheduled": True,
                "items": [
                    {"drug_name": "(自备)贝伐珠单抗注射液（安维汀）", "specification": "100mg/4ml", "is_external": True},
                ],
            },
        )
        ext_id = create_ext.json["prescription"]["id"]
        self.client.post(f"/api/prescriptions/{ext_id}/advance")  # 10 -> 20
        ext_n20 = self.client.get("/api/patients/NOTIF-EXT").json["notifications"][0]
        self.assertEqual(ext_n20["title"], "门诊待缴费通知")
        self.assertIn("院外药房服务台", ext_n20["card_payload"].get("external_tip", ""))

        self.client.post(f"/api/prescriptions/{ext_id}/advance")  # 20 -> 30
        self.client.post(f"/api/prescriptions/{ext_id}/advance")  # 30 -> 40
        ext_n40 = self.client.get("/api/patients/NOTIF-EXT").json["notifications"][0]
        self.assertEqual(ext_n40["title"], "已报到成功通知")
        self.assertTrue(
            any(
                r["label"] == "输液安排" and "免等送药" in r["value"]
                for r in ext_n40["card_payload"]["rows"]
            )
        )

    def test_acknowledge_overdue_pushes_delay_wechat_notification_and_fallback(self):
        create_res = self.client.post(
            "/api/prescriptions",
            json={
                "patient_no": "DELAY-P1",
                "patient_name": "延迟测试患者",
                "items": [
                    {"drug_name": "0.9%氯化钠注射液（四药100ml中选）", "specification": "100ml/袋", "is_external": False},
                    {"drug_name": "顺铂注射液", "specification": "30mg/支", "is_external": False},
                ],
            },
        )
        self.assertEqual(create_res.status_code, 201)
        rx_id = create_res.json["prescription"]["id"]
        rx_no = create_res.json["prescription"]["prescription_no"]

        # Advance 10 -> 20 -> 30 -> 40 -> 63 (3 unread notifications; 40->63 silent)
        for _ in range(4):
            self.assertEqual(
                self.client.post(f"/api/prescriptions/{rx_id}/advance").status_code, 200
            )
        p_before = self.client.get("/api/patients/DELAY-P1").json
        self.assertEqual(p_before["unread_notification_count"], 3)

        # 1. Acknowledge with custom clinical reason
        custom_reason = "静配中心上午高峰期排队较多，正在加紧核对调配"
        ack_res = self.client.post(
            f"/api/notifications/{rx_id}/acknowledge",
            json={"exception_note": custom_reason},
        )
        self.assertEqual(ack_res.status_code, 200)
        self.assertTrue(ack_res.json["prescription"]["alert_acknowledged"])
        self.assertEqual(ack_res.json["prescription"]["exception_note"], custom_reason)

        p_after = self.client.get("/api/patients/DELAY-P1").json
        self.assertEqual(p_after["unread_notification_count"], 4)
        delay_notif = p_after["notifications"][0]
        self.assertEqual(delay_notif["event_type"], "DELAY")
        self.assertEqual(delay_notif["title"], "用药进度延迟提醒")
        self.assertIn(rx_no, delay_notif["message"])
        self.assertIn(custom_reason, delay_notif["message"])
        self.assertIsInstance(delay_notif["card_payload"], dict)
        self.assertEqual(delay_notif["card_payload"]["delay_reason"], custom_reason)
        row_map = {r["label"]: r["value"] for r in delay_notif["card_payload"]["rows"]}
        self.assertEqual(row_map["姓名"], "延迟测试患者")
        self.assertEqual(row_map["处方号"], rx_no)
        self.assertEqual(row_map["当前环节"], "输液调配")
        self.assertEqual(row_map["延迟原因"], custom_reason)
        self.assertIn("温馨提示", row_map)

        # 2. Acknowledge with blank reason -> graceful polite fallback
        ack_empty = self.client.post(
            f"/api/notifications/{rx_id}/acknowledge",
            json={"exception_note": "   "},
        )
        self.assertEqual(ack_empty.status_code, 200)
        self.assertIsNone(ack_empty.json["prescription"]["exception_note"])

        p_fallback = self.client.get("/api/patients/DELAY-P1").json
        self.assertEqual(p_fallback["unread_notification_count"], 5)
        fb_notif = p_fallback["notifications"][0]
        self.assertEqual(fb_notif["event_type"], "DELAY")
        self.assertEqual(fb_notif["title"], "用药进度延迟提醒")
        self.assertEqual(
            fb_notif["card_payload"]["delay_reason"],
            "当前输液中心处于高峰排队时段，医护人员正在加紧为您处理",
        )


if __name__ == "__main__":
    unittest.main()
