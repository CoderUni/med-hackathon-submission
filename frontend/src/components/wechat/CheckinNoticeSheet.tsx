import { CalendarClock, Droplets, Phone } from "lucide-react";
import { cn } from "@/lib/utils";
import type { CheckinEligibility } from "@/types/prescription";
import { AFTERNOON_VOLUME_SLOTS, CLINIC_PHONE } from "@/utils/checkinPolicy";

interface CheckinNoticeSheetProps {
  eligibility?: CheckinEligibility | null;
  simTime?: string | null;
}

export function CheckinNoticeSheet({
  eligibility,
  simTime,
}: CheckinNoticeSheetProps) {
  const phone = eligibility?.clinic_phone || CLINIC_PHONE;
  const totalVolume = eligibility?.total_volume_ml ?? 0;

  return (
    <div className="space-y-4 pb-2">
      {eligibility && (
        <div
          className={cn(
            "rounded-xl border p-3.5",
            eligibility.status === "OK" &&
              "border-emerald-200 bg-emerald-50/80 text-emerald-950",
            eligibility.status === "TIGHT" &&
              "border-amber-300 bg-amber-50 text-amber-950",
            (eligibility.status === "RESCHEDULE_REQUIRED" ||
              eligibility.status === "OUTSIDE_HOURS") &&
              (eligibility.requires_reschedule
                ? "border-rose-300 bg-rose-50 text-rose-950"
                : "border-amber-300 bg-amber-50 text-amber-950")
          )}
        >
          <div className="flex flex-wrap items-center justify-between gap-2">
            <span className="inline-flex items-center gap-1.5 text-xs font-semibold">
              <CalendarClock className="h-4 w-4 shrink-0" />
              当前报到状态（{eligibility.current_time}
              {simTime ? " · 模拟时段" : ""}）
            </span>
            <span className="inline-flex items-center gap-1 rounded-full bg-white/85 px-2 py-0.5 text-xs font-bold text-slate-800">
              <Droplets className="h-3 w-3 text-sky-600" />
              {totalVolume} ml
            </span>
          </div>
          <p className="mt-2 text-sm font-bold leading-snug">
            {eligibility.headline}
          </p>
          <p className="mt-1 text-xs leading-relaxed opacity-90">
            {eligibility.message}
          </p>
          <div className="mt-2.5 grid grid-cols-2 gap-2 rounded-lg border border-black/5 bg-white/80 p-2 text-xs">
            <div>
              <span className="text-[11px] text-slate-500">本次预计补液量</span>
              <p className="mt-0.5 font-bold text-slate-900">
                约 {totalVolume} ml
              </p>
            </div>
            <div>
              <span className="text-[11px] text-slate-500">当日最晚报到</span>
              <p className="mt-0.5 font-bold text-slate-900">
                {eligibility.latest_checkin_time}
                {totalVolume > 700 ? "（仅限上午）" : ""}
              </p>
            </div>
          </div>
        </div>
      )}

      {/* Normal weekday hours */}
      <div className="rounded-xl border border-slate-200 bg-slate-50/70 p-3.5 text-xs text-slate-700 space-y-1.5">
        <p className="font-semibold text-slate-900">日间化疗中心正常报到时间</p>
        <p>周一至周五（工作日）：</p>
        <p className="font-medium text-slate-900">
          上午 07:50 – 12:10（补液量不限）
        </p>
        <p className="font-medium text-slate-900">
          下午 14:00 – 16:20（实行分时段补液总量限额）
        </p>
      </div>

      {/* Sliding Afternoon Fluid Cap Table */}
      <div className="overflow-hidden rounded-xl border border-slate-200 bg-white text-xs">
        <div className="border-b border-slate-100 bg-slate-50 px-3 py-2 font-semibold text-slate-800">
          下午分时段单次报到补液总量上限表
        </div>
        <table className="w-full text-left">
          <thead>
            <tr className="border-b border-slate-100 text-[11px] text-slate-500">
              <th className="px-3 py-2 font-medium">报到时段</th>
              <th className="px-3 py-2 text-right font-medium">补液总量上限</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100 text-slate-700">
            <tr
              className={cn(
                totalVolume > 700 && "bg-amber-50/80 font-semibold text-amber-900"
              )}
            >
              <td className="px-3 py-2">上午 07:50 – 12:10</td>
              <td className="px-3 py-2 text-right">不限（&gt;700 ml 仅限上午）</td>
            </tr>
            {AFTERNOON_VOLUME_SLOTS.map((slot) => {
              const isCurrentSlot =
                eligibility?.current_slot_cap_ml === slot.maxVolumeMl;
              return (
                <tr
                  key={slot.label}
                  className={cn(
                    isCurrentSlot && "bg-rose-50 font-semibold text-rose-900"
                  )}
                >
                  <td className="px-3 py-2">
                    {slot.label}
                    {isCurrentSlot ? "（当前）" : ""}
                  </td>
                  <td className="px-3 py-2 text-right">
                    ≤ {slot.maxVolumeMl} ml
                  </td>
                </tr>
              );
            })}
            <tr
              className={cn(
                eligibility?.status === "OUTSIDE_HOURS" &&
                  eligibility?.requires_reschedule &&
                  "bg-rose-50 font-semibold text-rose-900"
              )}
            >
              <td className="px-3 py-2">16:20 后 / 周末</td>
              <td className="px-3 py-2 text-right">停止报到（择期改日）</td>
            </tr>
          </tbody>
        </table>
      </div>

      {/* Phone CTA */}
      <a
        href={`tel:${phone}`}
        className="flex w-full items-center justify-center gap-2 rounded-xl border border-[#07C160]/30 bg-[#07C160]/10 px-4 py-2.5 text-sm font-semibold text-[#06AE56] transition-colors hover:bg-[#07C160]/15"
      >
        <Phone className="h-4 w-4" />
        拨打日间化疗中心咨询电话：{phone}
      </a>
    </div>
  );
}
