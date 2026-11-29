import type {
  CheckinEligibility,
  CheckinEligibilityStatus,
} from "@/types/prescription";

export const CLINIC_PHONE = "0756-2526675";
export const CLINIC_HOURS_SUMMARY = "周一至周五 7:50-12:10、14:00-16:20";

export interface AfternoonVolumeSlot {
  label: string;
  startMins: number;
  endMins: number;
  maxVolumeMl: number;
  latestTime: string;
}

export const AFTERNOON_VOLUME_SLOTS: AfternoonVolumeSlot[] = [
  {
    label: "14:00 – 14:29",
    startMins: 14 * 60,
    endMins: 14 * 60 + 29,
    maxVolumeMl: 700,
    latestTime: "14:29",
  },
  {
    label: "14:30 – 14:59",
    startMins: 14 * 60 + 30,
    endMins: 14 * 60 + 59,
    maxVolumeMl: 600,
    latestTime: "14:59",
  },
  {
    label: "15:00 – 15:29",
    startMins: 15 * 60,
    endMins: 15 * 60 + 29,
    maxVolumeMl: 500,
    latestTime: "15:29",
  },
  {
    label: "15:30 – 15:59",
    startMins: 15 * 60 + 30,
    endMins: 15 * 60 + 59,
    maxVolumeMl: 400,
    latestTime: "15:59",
  },
  {
    label: "16:00 – 16:20",
    startMins: 16 * 60,
    endMins: 16 * 60 + 20,
    maxVolumeMl: 300,
    latestTime: "16:20",
  },
];

export interface SimTimeOption {
  value: string;
  label: string;
}

export const SIM_TIME_OPTIONS: SimTimeOption[] = [
  { value: "", label: "真实时间" },
  { value: "09:30", label: "上午 09:30" },
  { value: "14:15", label: "下午 14:15 (≤700ml)" },
  { value: "15:10", label: "下午 15:10 (≤500ml)" },
  { value: "16:05", label: "下午 16:05 (≤300ml)" },
  { value: "16:30", label: "闭诊 16:30" },
  { value: "WEEKEND", label: "周末闭诊" },
];

const MORNING_OPEN_MINS = 7 * 60 + 50;
const MORNING_CLOSE_MINS = 12 * 60 + 10;
const AFTERNOON_OPEN_MINS = 14 * 60;
const AFTERNOON_CLOSE_MINS = 16 * 60 + 20;
const TIGHT_WINDOW_MINS = 30;

const ML_REGEX = /(\d+(?:\.\d+)?)\s*ml/i;
const SIM_TIME_REGEX = /^([01]?\d|2[0-3]):([0-5]\d)$/;

const EXTERNAL_RESCHEDULE_NOTE =
  "提示：您的处方包含院外自备药，建议提前完成院内缴费并联系社会药房预约配送，择期于下一工作日上午来院直接衔接调配，可大幅减少现场等候时间。";

function normalizeText(value?: string | null): string {
  if (!value) return "";
  return value.normalize("NFKC").trim();
}

export function parseItemVolumeMl(
  drugName: string,
  specification?: string | null
): number {
  const normName = normalizeText(drugName);
  const normSpec = normalizeText(specification);

  const match = ML_REGEX.exec(normSpec) ?? ML_REGEX.exec(normName);
  if (!match) return 0;

  const val = Number.parseFloat(match[1]);
  if (!Number.isFinite(val) || val <= 0) return 0;

  const isBag = normSpec.includes("袋") || normSpec.includes("软袋");
  const isLargeBottle =
    val >= 50 &&
    !normSpec.includes("*") &&
    !normName.includes("单抗") &&
    !normName.includes("自备");

  if (isBag || isLargeBottle) {
    return Math.round(val);
  }
  return 0;
}

export function computePrescriptionVolumeMl(
  items: ReadonlyArray<{ drug_name: string; specification?: string | null }>
): number {
  return items.reduce(
    (sum, item) => sum + parseItemVolumeMl(item.drug_name, item.specification),
    0
  );
}

function getLatestCheckinForVolume(totalVolumeMl: number): {
  latestTime: string;
  latestMins: number;
  slotLabel: string;
} {
  if (totalVolumeMl > 700) {
    return {
      latestTime: "12:10",
      latestMins: MORNING_CLOSE_MINS,
      slotLabel: "上午 07:50–12:10",
    };
  }
  if (totalVolumeMl > 600) {
    return {
      latestTime: "14:29",
      latestMins: 14 * 60 + 29,
      slotLabel: "14:00–14:29",
    };
  }
  if (totalVolumeMl > 500) {
    return {
      latestTime: "14:59",
      latestMins: 14 * 60 + 59,
      slotLabel: "14:30–14:59",
    };
  }
  if (totalVolumeMl > 400) {
    return {
      latestTime: "15:29",
      latestMins: 15 * 60 + 29,
      slotLabel: "15:00–15:29",
    };
  }
  if (totalVolumeMl > 300) {
    return {
      latestTime: "15:59",
      latestMins: 15 * 60 + 59,
      slotLabel: "15:30–15:59",
    };
  }
  return {
    latestTime: "16:20",
    latestMins: AFTERNOON_CLOSE_MINS,
    slotLabel: "16:00–16:20",
  };
}

function getShanghaiClock(
  simTime?: string | null,
  baseDate: Date = new Date()
): { hour: number; minute: number; isWeekday: boolean } {
  const cleaned = (simTime ?? "").trim();
  if (cleaned.toUpperCase() === "WEEKEND") {
    return { hour: 10, minute: 0, isWeekday: false };
  }
  const simMatch = SIM_TIME_REGEX.exec(cleaned);
  if (simMatch) {
    return {
      hour: Number.parseInt(simMatch[1], 10),
      minute: Number.parseInt(simMatch[2], 10),
      isWeekday: true,
    };
  }

  const parts = new Intl.DateTimeFormat("en-US", {
    timeZone: "Asia/Shanghai",
    weekday: "short",
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
  }).formatToParts(baseDate);

  const weekdayPart = parts.find((p) => p.type === "weekday")?.value ?? "Mon";
  const hourRaw = Number.parseInt(
    parts.find((p) => p.type === "hour")?.value ?? "0",
    10
  );
  const minute = Number.parseInt(
    parts.find((p) => p.type === "minute")?.value ?? "0",
    10
  );
  const hour = hourRaw === 24 ? 0 : hourRaw;
  const isWeekday = weekdayPart !== "Sat" && weekdayPart !== "Sun";
  return { hour, minute, isWeekday };
}

export function evaluateCheckinEligibilityLocal(
  totalVolumeMl: number,
  simTime?: string | null,
  hasExternal = false,
  baseDate: Date = new Date()
): CheckinEligibility {
  const vol = Math.max(0, Math.round(totalVolumeMl));
  const { hour, minute, isWeekday } = getShanghaiClock(simTime, baseDate);
  const currentTime = `${String(hour).padStart(2, "0")}:${String(
    minute
  ).padStart(2, "0")}`;
  const mins = hour * 60 + minute;

  const { latestTime, latestMins, slotLabel } = getLatestCheckinForVolume(vol);

  let currentSlotCapMl: number | null;
  let status: CheckinEligibilityStatus;
  let requiresReschedule: boolean;
  let headline: string;
  let message: string;

  if (!isWeekday) {
    currentSlotCapMl = 0;
    status = "OUTSIDE_HOURS";
    requiresReschedule = true;
    headline = "周末非日间化疗报到时段，请择期于工作日来院";
    message = `日间化疗中心正常报到时间为${CLINIC_HOURS_SUMMARY}。您本次预计补液总量约 ${vol} ml，建议择期于下一工作日上午 7:50–12:10（当日最晚报到时间 ${latestTime}）来院报到；如有疑问请致电 ${CLINIC_PHONE}。`;
  } else if (mins < MORNING_OPEN_MINS) {
    currentSlotCapMl = 0;
    status = "OUTSIDE_HOURS";
    requiresReschedule = false;
    headline = "尚未到日间化疗报到时间（07:50 开放）";
    message = `当前时间 ${currentTime}，日间化疗中心将于 07:50 开放报到。您本次预计补液总量约 ${vol} ml，今日最晚报到时间为 ${latestTime}（${slotLabel}），请在开放后按时前往护理台报到；如需咨询请致电 ${CLINIC_PHONE}。`;
  } else if (mins <= MORNING_CLOSE_MINS) {
    currentSlotCapMl = null;
    requiresReschedule = false;
    const remaining = latestMins - mins;
    if (remaining <= TIGHT_WINDOW_MINS) {
      status = "TIGHT";
      headline = `临近今日最晚报到截止时间（${latestTime}）`;
      message = `当前时间 ${currentTime}，您本次预计补液总量约 ${vol} ml，距离最晚报到时间 ${latestTime} 仅剩约 ${Math.max(
        0,
        remaining
      )} 分钟。请立即前往日间化疗中心护理台报到打签，若错过将需择期至下一工作日上午输液。`;
    } else {
      status = "OK";
      headline = "当前上午时段可正常报到输液";
      message = `您本次预计补液总量约 ${vol} ml，当前处于上午报到时段（无补液量上限），今日最晚报到时间为 ${latestTime}，请携带就诊卡或电子就诊码按流程前往护理台报到。`;
    }
  } else if (mins < AFTERNOON_OPEN_MINS) {
    currentSlotCapMl = 0;
    if (vol > 700) {
      status = "RESCHEDULE_REQUIRED";
      requiresReschedule = true;
      headline = "补液总量超过下午上限（700 ml），建议择期输液";
      message = `当前为午休时段（${currentTime}），您本次预计补液总量约 ${vol} ml，已超过下午最高报到限额（14:00 档上限 700 ml），今日下午无法安排全部输液。请择期于下一工作日上午 7:50–12:10 来院报到，如需调整排期请致电 ${CLINIC_PHONE}。`;
    } else {
      status = "OUTSIDE_HOURS";
      requiresReschedule = false;
      headline = "当前为午休时段，请于 14:00 后按时来院报到";
      message = `日间化疗中心下午报到时间为 14:00–16:20。您本次预计补液总量约 ${vol} ml，今日最晚报到时间为 ${latestTime}（${slotLabel}），请于 14:00 开放后尽早前往护理台报到；如需咨询请致电 ${CLINIC_PHONE}。`;
    }
  } else if (mins <= AFTERNOON_CLOSE_MINS) {
    const slot =
      AFTERNOON_VOLUME_SLOTS.find(
        (s) => mins >= s.startMins && mins <= s.endMins
      ) ?? AFTERNOON_VOLUME_SLOTS[AFTERNOON_VOLUME_SLOTS.length - 1];
    currentSlotCapMl = slot.maxVolumeMl;
    if (vol > slot.maxVolumeMl) {
      status = "RESCHEDULE_REQUIRED";
      requiresReschedule = true;
      headline = `当前时段补液量超限（${vol} ml > ${slot.maxVolumeMl} ml），建议择期输液`;
      message = `当前时段（${slot.label}）单次报到补液量上限为 ${slot.maxVolumeMl} ml，您本次预计补液总量约 ${vol} ml（最晚报到时间为 ${latestTime}），为确保输液安全且当日能按时完成，请择期于下一工作日上午 7:50–12:10 来院报到；如需咨询或改约请致电 ${CLINIC_PHONE}。`;
    } else {
      requiresReschedule = false;
      const remaining = latestMins - mins;
      if (remaining <= TIGHT_WINDOW_MINS) {
        status = "TIGHT";
        headline = `当前可报到，但临近截止时间（${latestTime}）`;
        message = `当前时段（${slot.label}）补液量上限为 ${slot.maxVolumeMl} ml，您本次预计补液总量约 ${vol} ml 符合要求，但距离最晚报到截止时间 ${latestTime} 仅剩约 ${Math.max(
          0,
          remaining
        )} 分钟，请立即前往护理台报到以免错过当日输液。`;
      } else {
        status = "OK";
        headline = "当前下午时段符合补液量要求，可正常报到";
        message = `当前时段（${slot.label}）补液量上限为 ${slot.maxVolumeMl} ml，您本次预计补液总量约 ${vol} ml，今日最晚报到时间为 ${latestTime}，请尽快前往日间化疗中心护理台报到。`;
      }
    }
  } else {
    currentSlotCapMl = 0;
    status = "OUTSIDE_HOURS";
    requiresReschedule = true;
    headline = "已过今日最晚报到时间（16:20），请择期输液";
    message = `当前时间 ${currentTime}，已超过日间化疗中心今日最晚报到时间（16:20）。您本次预计补液总量约 ${vol} ml，请择期于下一工作日上午 7:50–12:10 来院报到；如需咨询或协助安排请致电 ${CLINIC_PHONE}。`;
  }

  if (
    hasExternal &&
    (status === "TIGHT" ||
      status === "RESCHEDULE_REQUIRED" ||
      status === "OUTSIDE_HOURS")
  ) {
    message = `${message} ${EXTERNAL_RESCHEDULE_NOTE}`;
  }

  return {
    total_volume_ml: vol,
    current_time: currentTime,
    is_weekday: isWeekday,
    current_slot_cap_ml: currentSlotCapMl,
    latest_checkin_time: latestTime,
    status,
    requires_reschedule: requiresReschedule,
    headline,
    message,
    clinic_hours_summary: CLINIC_HOURS_SUMMARY,
    clinic_phone: CLINIC_PHONE,
  };
}

export function getNextWeekdayShanghai(baseDate: Date = new Date()): string {
  const formatter = new Intl.DateTimeFormat("sv-SE", {
    timeZone: "Asia/Shanghai",
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
  });
  const todayIso = formatter.format(baseDate);
  const [y, m, d] = todayIso.split("-").map((n) => Number.parseInt(n, 10));
  const cursor = new Date(Date.UTC(y, m - 1, d));

  // Advance at least 1 day, skipping Saturday (6) and Sunday (0)
  do {
    cursor.setUTCDate(cursor.getUTCDate() + 1);
  } while (cursor.getUTCDay() === 0 || cursor.getUTCDay() === 6);

  const ny = cursor.getUTCFullYear();
  const nm = String(cursor.getUTCMonth() + 1).padStart(2, "0");
  const nd = String(cursor.getUTCDate()).padStart(2, "0");
  return `${ny}-${nm}-${nd}`;
}

export function normalizeSimTimeParam(raw: string | null): string | null {
  if (!raw) return null;
  const trimmed = raw.trim();
  if (!trimmed) return null;
  if (trimmed.toUpperCase() === "WEEKEND") return "WEEKEND";
  if (SIM_TIME_REGEX.test(trimmed)) return trimmed;
  return null;
}

export function buildSimTimeTooltip(eligibility: CheckinEligibility): string {
  if (
    eligibility.status === "RESCHEDULE_REQUIRED" &&
    eligibility.current_slot_cap_ml !== null &&
    eligibility.current_slot_cap_ml > 0
  ) {
    return `${eligibility.total_volume_ml}ml > ${eligibility.current_time} 限额 ${eligibility.current_slot_cap_ml}ml`;
  }
  return eligibility.headline;
}
