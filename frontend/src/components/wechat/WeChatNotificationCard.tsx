import { AlertCircle, ChevronRight, Clock, MoreHorizontal } from "lucide-react";
import { cn } from "@/lib/utils";
import type { PatientNotification } from "@/types/prescription";

interface WeChatNotificationCardProps {
  notification: PatientNotification;
  isFreshPush?: boolean;
  liveVolumeTip?: string | null;
  onViewDetail: (prescriptionId: number) => void;
}

export function WeChatNotificationCard({
  notification,
  isFreshPush = false,
  liveVolumeTip,
  onViewDetail,
}: WeChatNotificationCardProps) {
  const payload = notification.card_payload;
  const rows = payload?.rows ?? [];
  const externalTip = payload?.external_tip ?? null;
  const volumeTip = liveVolumeTip ?? payload?.volume_tip ?? null;
  const showNewBadge = isFreshPush || !notification.is_read;
  const isUndo = notification.event_type === "UNDO";
  const isDelay = notification.event_type === "DELAY";
  const delayReason =
    payload?.delay_reason ??
    (isDelay ? rows.find((r) => r.label === "延迟原因")?.value ?? null : null);
  const displayRows =
    isDelay && delayReason
      ? rows.filter((r) => r.label !== "延迟原因")
      : rows;

  return (
    <article
      data-testid={`wechat-card-${notification.id}`}
      className={cn(
        "overflow-hidden rounded-[8px] bg-white shadow-[0_1px_2px_rgba(0,0,0,0.04)] transition-shadow duration-500",
        (isUndo || isDelay) && "border-l-[3px] border-l-amber-400",
        isFreshPush &&
          (isUndo || isDelay
            ? "animate-wechat-card-in ring-2 ring-amber-400/70 shadow-md"
            : "animate-wechat-card-in ring-2 ring-[#07C160]/50 shadow-md")
      )}
    >
      {/* Header */}
      <div className="flex items-start justify-between gap-2 px-4 pt-3.5 pb-1">
        <div className="flex min-w-0 flex-wrap items-center gap-2">
          <h2 className="text-[16px] font-semibold leading-snug text-[#191919]">
            {notification.title}
          </h2>
          {isUndo && (
            <span className="inline-flex items-center gap-1 rounded-full border border-amber-200/90 bg-amber-50 px-1.5 py-0.5 text-[10px] font-medium text-amber-800">
              <span className="h-1.5 w-1.5 rounded-full bg-amber-500" />
              进度调整
            </span>
          )}
          {isDelay && (
            <span className="inline-flex items-center gap-1 rounded-full border border-amber-200/90 bg-amber-50 px-1.5 py-0.5 text-[10px] font-medium text-amber-800">
              <span className="h-1.5 w-1.5 rounded-full bg-amber-500" />
              延迟说明
            </span>
          )}
          {showNewBadge && (
            <span className="inline-flex items-center gap-1 rounded-full bg-[#07C160]/10 px-1.5 py-0.5 text-[10px] font-medium text-[#07C160]">
              <span className="h-1.5 w-1.5 rounded-full bg-[#07C160]" />
              新通知
            </span>
          )}
        </div>
        <span
          aria-hidden="true"
          className="mt-0.5 shrink-0 text-[#B2B2B2]"
        >
          <MoreHorizontal className="h-4 w-4" />
        </span>
      </div>

      {/* Body */}
      <div className="space-y-2.5 px-4 pt-2 pb-3.5">
        {displayRows.length > 0 ? (
          <dl className="space-y-1.5">
            {displayRows.map((row, idx) => (
              <div
                key={`${row.label}-${idx}`}
                className="flex items-start gap-2 text-[14px] leading-[1.55]"
              >
                <dt className="w-[84px] shrink-0 text-[#888888]">
                  {row.label}：
                </dt>
                <dd
                  className={cn(
                    "min-w-0 flex-1 break-words",
                    row.highlight
                      ? isUndo && row.label === "撤回详情"
                        ? "rounded bg-amber-50/90 px-1.5 py-0.5 -mx-1.5 font-semibold text-amber-900"
                        : "font-semibold text-sky-700"
                      : "text-[#191919]"
                  )}
                >
                  {row.value}
                </dd>
              </div>
            ))}
          </dl>
        ) : (
          <p className="text-[14px] leading-relaxed text-[#333333] break-words">
            {notification.message}
          </p>
        )}

        {delayReason && (
          <div className="flex items-start gap-2 rounded-md border border-amber-200/70 bg-amber-50/80 px-2.5 py-2 text-[13px] leading-relaxed text-amber-900">
            <AlertCircle className="mt-0.5 h-3.5 w-3.5 shrink-0 text-amber-600" />
            <p className="min-w-0 flex-1 break-words">
              <span className="font-semibold">延迟原因：</span>
              {delayReason}
            </p>
          </div>
        )}

        {externalTip && (
          <div className="flex items-start gap-2 rounded-md border border-amber-200/70 bg-amber-50/80 px-2.5 py-2 text-[13px] leading-relaxed text-amber-900">
            <AlertCircle className="mt-0.5 h-3.5 w-3.5 shrink-0 text-amber-600" />
            <p className="min-w-0 flex-1 break-words">{externalTip}</p>
          </div>
        )}

        {volumeTip && (
          <div className="flex items-start gap-2 rounded-md border border-rose-200/80 bg-rose-50/85 px-2.5 py-2 text-[13px] leading-relaxed text-rose-900">
            <Clock className="mt-0.5 h-3.5 w-3.5 shrink-0 text-rose-600" />
            <p className="min-w-0 flex-1 break-words">{volumeTip}</p>
          </div>
        )}
      </div>

      {/* Footer */}
      <button
        type="button"
        onClick={() => onViewDetail(notification.prescription_id)}
        className="flex w-full items-center justify-between border-t border-[#F0F0F0] px-4 py-2.5 text-left text-[14px] text-[#191919] transition-colors hover:bg-gray-50/80 active:bg-gray-100/80"
      >
        <span>查看详情</span>
        <ChevronRight className="h-4 w-4 text-[#B2B2B2]" />
      </button>
    </article>
  );
}
