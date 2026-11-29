"""Daytime chemotherapy check-in hours and afternoon IV fluid volume cutoff rule engine.

Pure-Python stdlib implementation enforcing hospital daytime treatment center
check-in schedules and sliding afternoon IV infusion fluid caps (TZ=Asia/Shanghai).
"""

from datetime import datetime, timedelta
import re
import unicodedata
from typing import Any, Dict, Iterable, Optional, Tuple
from zoneinfo import ZoneInfo

SHANGHAI_TZ = ZoneInfo("Asia/Shanghai")

CLINIC_PHONE = "0756-2526675"
CLINIC_HOURS_SUMMARY = "周一至周五 7:50-12:10、14:00-16:20"

MORNING_OPEN_MINS = 7 * 60 + 50   # 07:50
MORNING_CLOSE_MINS = 12 * 60 + 10  # 12:10
AFTERNOON_OPEN_MINS = 14 * 60      # 14:00
AFTERNOON_CLOSE_MINS = 16 * 60 + 20  # 16:20

TIGHT_WINDOW_MINS = 30

# (start_mins, end_mins, max_volume_ml, slot_label)
AFTERNOON_SLOTS: Tuple[Tuple[int, int, int, str], ...] = (
    (14 * 60, 14 * 60 + 29, 700, "14:00–14:29"),
    (14 * 60 + 30, 14 * 60 + 59, 600, "14:30–14:59"),
    (15 * 60, 15 * 60 + 29, 500, "15:00–15:29"),
    (15 * 60 + 30, 15 * 60 + 59, 400, "15:30–15:59"),
    (16 * 60, 16 * 60 + 20, 300, "16:00–16:20"),
)

_ML_PATTERN = re.compile(r"(\d+(?:\.\d+)?)\s*ml", re.IGNORECASE)
_SIM_TIME_PATTERN = re.compile(r"^([01]?\d|2[0-3]):([0-5]\d)$")

_EXTERNAL_RESCHEDULE_NOTE = (
    "提示：您的处方包含院外自备药，建议提前完成院内缴费并联系社会药房预约配送，"
    "择期于下一工作日上午来院直接衔接调配，可大幅减少现场等候时间。"
)


def _normalize_text(value: Optional[str]) -> str:
    if not value:
        return ""
    return unicodedata.normalize("NFKC", str(value)).strip()


def parse_item_volume_ml(drug_name: str, specification: Optional[str]) -> int:
    """Extract IV infusion bag/bottle fluid volume (integer ml) for a single drug item.

    Ignores tiny concentrated drug ampoules/vials (e.g., 1ml:20mg*10支/盒) and
    monoclonal antibody / self-purchased drug vials diluted into base saline.
    """
    norm_name = _normalize_text(drug_name)
    norm_spec = _normalize_text(specification)

    match = _ML_PATTERN.search(norm_spec)
    if match is None:
        match = _ML_PATTERN.search(norm_name)
    if match is None:
        return 0

    try:
        val = float(match.group(1))
    except ValueError:
        return 0

    if val <= 0:
        return 0

    is_bag = ("袋" in norm_spec) or ("软袋" in norm_spec)
    is_large_bottle = (
        val >= 50
        and "*" not in norm_spec
        and "单抗" not in norm_name
        and "自备" not in norm_name
    )
    if is_bag or is_large_bottle:
        return int(round(val))
    return 0


def compute_prescription_volume_ml(items: Iterable[Any]) -> int:
    """Sum parsed IV fluid volumes across PrescriptionItem objects or item dicts."""
    total = 0
    for item in items or ():
        if isinstance(item, dict):
            drug_name = str(item.get("drug_name") or "")
            spec = item.get("specification")
        else:
            drug_name = str(getattr(item, "drug_name", "") or "")
            spec = getattr(item, "specification", None)
        total += parse_item_volume_ml(drug_name, spec)
    return total


def resolve_eval_time(sim_time_str: Optional[str]) -> datetime:
    """Resolve evaluation timestamp in Asia/Shanghai, supporting demo overrides.

    - None / blank: real current Asia/Shanghai time.
    - "WEEKEND": a Saturday 10:00 Asia/Shanghai timestamp.
    - "HH:MM": a weekday Asia/Shanghai timestamp at the requested hour & minute.
    """
    now_local = datetime.now(SHANGHAI_TZ)
    if not sim_time_str or not isinstance(sim_time_str, str):
        return now_local

    cleaned = sim_time_str.strip()
    if not cleaned:
        return now_local

    if cleaned.upper() == "WEEKEND":
        days_until_sat = (5 - now_local.weekday()) % 7
        target_date = now_local.date() + timedelta(days=days_until_sat)
        return datetime(
            target_date.year,
            target_date.month,
            target_date.day,
            10,
            0,
            tzinfo=SHANGHAI_TZ,
        )

    match = _SIM_TIME_PATTERN.match(cleaned)
    if match:
        hour = int(match.group(1))
        minute = int(match.group(2))
        target_date = now_local.date()
        # Ensure weekday (Mon–Fri) so HH:MM demos work reliably even on weekends
        if target_date.weekday() >= 5:
            target_date = target_date - timedelta(days=target_date.weekday() - 4)
        return datetime(
            target_date.year,
            target_date.month,
            target_date.day,
            hour,
            minute,
            tzinfo=SHANGHAI_TZ,
        )

    return now_local


def _latest_checkin_for_volume(total_volume_ml: int) -> Tuple[str, int, str]:
    """Return (latest_time_str, latest_mins, slot_label) for a given total volume."""
    if total_volume_ml > 700:
        return "12:10", MORNING_CLOSE_MINS, "上午 07:50–12:10"
    if total_volume_ml > 600:
        return "14:29", 14 * 60 + 29, "14:00–14:29"
    if total_volume_ml > 500:
        return "14:59", 14 * 60 + 59, "14:30–14:59"
    if total_volume_ml > 400:
        return "15:29", 15 * 60 + 29, "15:00–15:29"
    if total_volume_ml > 300:
        return "15:59", 15 * 60 + 59, "15:30–15:59"
    return "16:20", AFTERNOON_CLOSE_MINS, "16:00–16:20"


def _afternoon_slot_for_mins(mins: int) -> Optional[Tuple[int, int, int, str]]:
    for slot in AFTERNOON_SLOTS:
        if slot[0] <= mins <= slot[1]:
            return slot
    return None


def evaluate_checkin_eligibility(
    total_volume_ml: int,
    now_dt: datetime,
    has_external: bool = False,
) -> Dict[str, Any]:
    """Evaluate same-day daytime chemotherapy check-in eligibility and guidance."""
    vol = max(0, int(total_volume_ml))
    if now_dt.tzinfo is None:
        local_dt = now_dt.replace(tzinfo=SHANGHAI_TZ)
    else:
        local_dt = now_dt.astimezone(SHANGHAI_TZ)

    current_time = local_dt.strftime("%H:%M")
    is_weekday = local_dt.weekday() < 5
    mins = local_dt.hour * 60 + local_dt.minute

    latest_time, latest_mins, latest_slot_label = _latest_checkin_for_volume(vol)

    current_slot_cap_ml: Optional[int]
    status: str
    requires_reschedule: bool
    headline: str
    message: str

    if not is_weekday:
        current_slot_cap_ml = 0
        status = "OUTSIDE_HOURS"
        requires_reschedule = True
        headline = "周末非日间化疗报到时段，请择期于工作日来院"
        message = (
            f"日间化疗中心正常报到时间为{CLINIC_HOURS_SUMMARY}。"
            f"您本次预计补液总量约 {vol} ml，建议择期于下一工作日上午 7:50–12:10（当日最晚报到时间 {latest_time}）来院报到；"
            f"如有疑问请致电 {CLINIC_PHONE}。"
        )
    elif mins < MORNING_OPEN_MINS:
        current_slot_cap_ml = 0
        status = "OUTSIDE_HOURS"
        requires_reschedule = False
        headline = "尚未到日间化疗报到时间（07:50 开放）"
        message = (
            f"当前时间 {current_time}，日间化疗中心将于 07:50 开放报到。"
            f"您本次预计补液总量约 {vol} ml，今日最晚报到时间为 {latest_time}（{latest_slot_label}），"
            f"请在开放后按时前往护理台报到；如需咨询请致电 {CLINIC_PHONE}。"
        )
    elif mins <= MORNING_CLOSE_MINS:
        current_slot_cap_ml = None
        requires_reschedule = False
        remaining = latest_mins - mins
        if remaining <= TIGHT_WINDOW_MINS:
            status = "TIGHT"
            headline = f"临近今日最晚报到截止时间（{latest_time}）"
            message = (
                f"当前时间 {current_time}，您本次预计补液总量约 {vol} ml，"
                f"距离最晚报到时间 {latest_time} 仅剩约 {max(0, remaining)} 分钟。"
                f"请立即前往日间化疗中心护理台报到打签，若错过将需择期至下一工作日上午输液。"
            )
        else:
            status = "OK"
            headline = "当前上午时段可正常报到输液"
            message = (
                f"您本次预计补液总量约 {vol} ml，当前处于上午报到时段（无补液量上限），"
                f"今日最晚报到时间为 {latest_time}，请携带就诊卡或电子就诊码按流程前往护理台报到。"
            )
    elif mins < AFTERNOON_OPEN_MINS:
        current_slot_cap_ml = 0
        if vol > 700:
            status = "RESCHEDULE_REQUIRED"
            requires_reschedule = True
            headline = "补液总量超过下午上限（700 ml），建议择期输液"
            message = (
                f"当前为午休时段（{current_time}），您本次预计补液总量约 {vol} ml，"
                f"已超过下午最高报到限额（14:00 档上限 700 ml），今日下午无法安排全部输液。"
                f"请择期于下一工作日上午 7:50–12:10 来院报到，如需调整排期请致电 {CLINIC_PHONE}。"
            )
        else:
            status = "OUTSIDE_HOURS"
            requires_reschedule = False
            headline = "当前为午休时段，请于 14:00 后按时来院报到"
            message = (
                f"日间化疗中心下午报到时间为 14:00–16:20。您本次预计补液总量约 {vol} ml，"
                f"今日最晚报到时间为 {latest_time}（{latest_slot_label}），"
                f"请于 14:00 开放后尽早前往护理台报到；如需咨询请致电 {CLINIC_PHONE}。"
            )
    elif mins <= AFTERNOON_CLOSE_MINS:
        slot = _afternoon_slot_for_mins(mins)
        assert slot is not None
        _, _, cap_ml, slot_label = slot
        current_slot_cap_ml = cap_ml
        if vol > cap_ml:
            status = "RESCHEDULE_REQUIRED"
            requires_reschedule = True
            headline = f"当前时段补液量超限（{vol} ml > {cap_ml} ml），建议择期输液"
            message = (
                f"当前时段（{slot_label}）单次报到补液量上限为 {cap_ml} ml，"
                f"您本次预计补液总量约 {vol} ml（最晚报到时间为 {latest_time}），"
                f"为确保输液安全且当日能按时完成，请择期于下一工作日上午 7:50–12:10 来院报到；"
                f"如需咨询或改约请致电 {CLINIC_PHONE}。"
            )
        else:
            requires_reschedule = False
            remaining = latest_mins - mins
            if remaining <= TIGHT_WINDOW_MINS:
                status = "TIGHT"
                headline = f"当前可报到，但临近截止时间（{latest_time}）"
                message = (
                    f"当前时段（{slot_label}）补液量上限为 {cap_ml} ml，您本次预计补液总量约 {vol} ml 符合要求，"
                    f"但距离最晚报到截止时间 {latest_time} 仅剩约 {max(0, remaining)} 分钟，请立即前往护理台报到以免错过当日输液。"
                )
            else:
                status = "OK"
                headline = "当前下午时段符合补液量要求，可正常报到"
                message = (
                    f"当前时段（{slot_label}）补液量上限为 {cap_ml} ml，您本次预计补液总量约 {vol} ml，"
                    f"今日最晚报到时间为 {latest_time}，请尽快前往日间化疗中心护理台报到。"
                )
    else:
        current_slot_cap_ml = 0
        status = "OUTSIDE_HOURS"
        requires_reschedule = True
        headline = "已过今日最晚报到时间（16:20），请择期输液"
        message = (
            f"当前时间 {current_time}，已超过日间化疗中心今日最晚报到时间（16:20）。"
            f"您本次预计补液总量约 {vol} ml，请择期于下一工作日上午 7:50–12:10 来院报到；"
            f"如需咨询或协助安排请致电 {CLINIC_PHONE}。"
        )

    if has_external and status in ("TIGHT", "RESCHEDULE_REQUIRED", "OUTSIDE_HOURS"):
        message = f"{message} {_EXTERNAL_RESCHEDULE_NOTE}"

    return {
        "total_volume_ml": vol,
        "current_time": current_time,
        "is_weekday": is_weekday,
        "current_slot_cap_ml": current_slot_cap_ml,
        "latest_checkin_time": latest_time,
        "status": status,
        "requires_reschedule": requires_reschedule,
        "headline": headline,
        "message": message,
        "clinic_hours_summary": CLINIC_HOURS_SUMMARY,
        "clinic_phone": CLINIC_PHONE,
    }
