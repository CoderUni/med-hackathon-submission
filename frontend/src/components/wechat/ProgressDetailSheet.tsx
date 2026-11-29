import {
  CheckCircle2,
  Clock,
  Droplets,
  FilePenLine,
  Pill,
  Sparkles,
} from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { WorkflowStepper } from "@/components/WorkflowStepper";
import { getPathwayStyle, getStageStyle } from "@/constants/stageStyles";
import { cn } from "@/lib/utils";
import type { Prescription } from "@/types/prescription";

interface ProgressDetailSheetProps {
  prescriptions: Prescription[];
  selectedPrescriptionId: number | null;
  onSelectPrescription: (id: number) => void;
}

function formatEstimatedReadyTime(
  checkinIso: string | null,
  totalWaitMins: number | null
): string | null {
  if (!checkinIso || totalWaitMins === null) return null;
  const checkinDate = new Date(checkinIso);
  if (Number.isNaN(checkinDate.getTime())) return null;
  const readyDate = new Date(
    checkinDate.getTime() + Math.round(totalWaitMins) * 60 * 1000
  );
  return new Intl.DateTimeFormat("zh-CN", {
    timeZone: "Asia/Shanghai",
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
  }).format(readyDate);
}

export function ProgressDetailSheet({
  prescriptions,
  selectedPrescriptionId,
  onSelectPrescription,
}: ProgressDetailSheetProps) {
  if (prescriptions.length === 0) {
    return (
      <div className="py-10 text-center text-sm text-slate-500">
        暂无关联的日间化疗处方记录
      </div>
    );
  }

  const rx =
    prescriptions.find((item) => item.id === selectedPrescriptionId) ??
    prescriptions[0];
  const pathwayStyle = getPathwayStyle(rx.pathway);
  const stageStyle = getStageStyle(rx.progress_id, rx.stage_name);
  const readyTime = formatEstimatedReadyTime(
    rx.checkin_time,
    rx.predicted_total_wait_mins
  );

  return (
    <div className="space-y-4 pb-2">
      {/* Multi-prescription switcher if patient has > 1 prescription */}
      {prescriptions.length > 1 && (
        <div className="flex flex-wrap gap-1.5">
          {prescriptions.map((item) => (
            <button
              key={item.id}
              type="button"
              onClick={() => onSelectPrescription(item.id)}
              className={cn(
                "rounded-full border px-3 py-1 font-mono text-xs font-medium transition-colors",
                item.id === rx.id
                  ? "border-sky-600 bg-sky-600 text-white"
                  : "border-slate-200 bg-slate-50 text-slate-600 hover:bg-slate-100"
              )}
            >
              {item.prescription_no}
            </button>
          ))}
        </div>
      )}

      {/* Header summary */}
      <div className="rounded-xl border border-slate-200 bg-slate-50/70 p-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex flex-wrap items-center gap-1.5">
            <span className="font-mono text-sm font-bold text-slate-900">
              {rx.prescription_no}
            </span>
            <Badge className={pathwayStyle.badgeClass}>
              {pathwayStyle.label}
            </Badge>
            {rx.is_prescription_edited && (
              <span className="inline-flex items-center gap-1 rounded-full border border-indigo-200 bg-indigo-50 px-2 py-0.5 text-[11px] font-semibold text-indigo-700 whitespace-nowrap">
                <FilePenLine className="h-3 w-3" />
                处方已调整
              </span>
            )}
          </div>
          {rx.is_completed ? (
            <Badge variant="success" className="px-2 py-0.5 whitespace-nowrap">
              <CheckCircle2 className="h-3 w-3" />
              已完成用药
            </Badge>
          ) : (
            <span
              className={cn(
                "inline-flex items-center gap-1.5 rounded-full border px-2 py-0.5 text-[11px] font-semibold whitespace-nowrap",
                stageStyle.pillClass
              )}
            >
              <span
                className={cn(
                  "h-1.5 w-1.5 shrink-0 rounded-full",
                  stageStyle.dotClass
                )}
              />
              {stageStyle.title}
            </span>
          )}
        </div>
        <div className="mt-1.5 flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-slate-500">
          {rx.medication_date && <span>用药日期：{rx.medication_date}</span>}
          <span className="inline-flex items-center gap-1">
            <Droplets className="h-3 w-3 text-sky-600" />
            补液总量：{rx.volume_ml ?? 0} ml
          </span>
        </div>
      </div>

      {/* Prescription Edit Notice if edited */}
      {rx.is_prescription_edited && rx.edit_summary && (
        <div className="rounded-xl border border-indigo-200 bg-indigo-50/75 px-3 py-2.5 text-xs text-indigo-950">
          <p className="flex items-center gap-1.5 font-semibold text-indigo-800">
            <FilePenLine className="h-3.5 w-3.5 shrink-0" />
            最新处方变更说明
          </p>
          <p className="mt-1 leading-relaxed break-words">{rx.edit_summary}</p>
        </div>
      )}

      {/* Dual Wait-Time Summary */}
      {rx.progress_id === 40 || rx.progress_id === 63 ? (
        <div className="space-y-2.5">
          <div className="rounded-xl border border-sky-200 bg-gradient-to-br from-sky-50 via-indigo-50/60 to-white p-3.5">
            <div className="flex flex-wrap items-center justify-between gap-1.5">
              <span className="flex items-center gap-1.5 text-xs font-semibold text-sky-900">
                <Sparkles className="h-3.5 w-3.5 shrink-0 text-sky-600" />
                {rx.progress_id === 40
                  ? "总共预计等待时间（AI 预测）"
                  : "调配中 · 预计剩余等待"}
              </span>
              {rx.is_rescheduled &&
                (rx.pathway === "EXTERNAL" || rx.pathway === "BOTH") && (
                  <span className="inline-flex items-center rounded-full border border-emerald-200 bg-emerald-50 px-2 py-0.5 text-[10px] font-bold text-emerald-700 whitespace-nowrap">
                    改日输液 · 免等送药
                  </span>
                )}
            </div>

            {rx.progress_id === 40 ? (
              <div className="mt-2 flex flex-wrap items-baseline justify-between gap-2">
                <p className="text-2xl font-extrabold tracking-tight text-sky-950">
                  {rx.predicted_total_wait_mins !== null
                    ? `约 ${Math.round(rx.predicted_total_wait_mins)} 分钟`
                    : "正在计算"}
                </p>
                {readyTime && (
                  <span className="inline-flex items-center gap-1 rounded-lg border border-sky-200 bg-white px-2 py-1 text-xs font-semibold text-sky-800 whitespace-nowrap">
                    <Clock className="h-3 w-3 text-sky-600" />
                    预计 {readyTime} 左右可输液
                  </span>
                )}
              </div>
            ) : (
              <div className="mt-2 space-y-1">
                <p className="text-xl font-extrabold tracking-tight text-sky-950">
                  {rx.predicted_wait_mins !== null
                    ? `约 ${Math.round(rx.predicted_wait_mins)} 分钟后复核完成`
                    : "正在无菌调配中"}
                </p>
                {rx.predicted_total_wait_mins !== null && (
                  <p className="text-[11px] text-slate-600">
                    原报到全程预估约{" "}
                    <span className="font-semibold text-slate-800">
                      {Math.round(rx.predicted_total_wait_mins)} 分钟
                    </span>
                    （静配中心正在加紧调配）
                  </p>
                )}
              </div>
            )}
          </div>

          <div className="grid grid-cols-2 gap-2">
            <div className="min-w-0 rounded-lg border border-slate-200 bg-slate-50 p-2.5">
              <p className="truncate text-[11px] font-medium text-slate-500">
                {rx.progress_id === 40
                  ? "等待调配预估"
                  : "调配至复核预估"}
              </p>
              <p className="mt-1 text-sm font-bold text-slate-900">
                {rx.predicted_wait_mins !== null
                  ? `约 ${Math.round(rx.predicted_wait_mins)} 分钟`
                  : "正在计算"}
              </p>
            </div>
            <div className="min-w-0 rounded-lg border border-slate-200 bg-slate-50 p-2.5">
              <p className="truncate text-[11px] font-medium text-slate-500">
                当前环节已耗时
              </p>
              <p className="mt-1 text-sm font-bold text-slate-900">
                {Math.round(rx.elapsed_mins)} 分钟
              </p>
            </div>
          </div>
        </div>
      ) : rx.progress_id < 40 ? (
        <div className="rounded-xl border border-slate-200 bg-slate-50 px-3.5 py-3">
          <p className="flex items-center gap-1.5 text-xs font-semibold text-slate-700">
            <Clock className="h-3.5 w-3.5 shrink-0 text-sky-600" />
            报到后自动计算全程预计等待时间
          </p>
          <p className="mt-1 text-[11px] leading-relaxed text-slate-500">
            前往日间化疗中心护理台报到并打印输液标签后，系统将实时推送 AI
            预估总等待时长及预计可输液时间。
          </p>
        </div>
      ) : (
        <div className="flex items-center gap-2.5 rounded-xl border border-emerald-200 bg-emerald-50/80 px-3.5 py-3 text-emerald-950">
          <CheckCircle2 className="h-5 w-5 shrink-0 text-emerald-600" />
          <div className="min-w-0 text-xs">
            <p className="font-bold">
              {rx.progress_id === 80
                ? "本次输液治疗已完成"
                : "药品已复核，正配送至治疗区"}
            </p>
            <p className="mt-0.5 text-emerald-800/85">
              {rx.progress_id === 80
                ? "请遵医嘱留观并注意休息，祝您早日康复。"
                : "请您在日间治疗区就座，配合责任护士核对后开始输液。"}
            </p>
          </div>
        </div>
      )}

      {/* Parallel Workflow Diagram */}
      <div>
        <p className="mb-2.5 text-xs font-semibold text-slate-700">
          全流程进度追踪（{pathwayStyle.label} ·{" "}
          {rx.pathway === "IN_HOUSE"
            ? "7 步主流程"
            : "7 步主线 + 院外并行配送"}
          ）
        </p>
        <WorkflowStepper
          stages={rx.pathway_stages}
          currentProgressId={rx.progress_id}
          pathway={rx.pathway}
          externalDeliveryStatus={rx.external_delivery_status}
          externalArrivedAt={rx.external_arrived_at}
          isRescheduled={rx.is_rescheduled}
          vertical
        />
      </div>

      {/* Prescription Drug List */}
      <div>
        <div className="mb-2 flex items-center justify-between gap-2">
          <p className="flex items-center gap-1.5 text-xs font-semibold text-slate-700">
            <Pill className="h-3.5 w-3.5 text-slate-500" />
            药品明细（共 {rx.items.length} 项）
          </p>
          <span className="text-[11px] font-medium text-slate-500">
            预计补液总量 {rx.volume_ml ?? 0} ml
          </span>
        </div>
        <div className="space-y-1.5">
          {rx.items.map((item) => (
            <div
              key={item.id}
              className="flex items-center justify-between gap-2 rounded-lg border border-slate-100 bg-slate-50/80 px-3 py-2 text-xs"
            >
              <div className="min-w-0 flex-1">
                <p className="font-medium text-slate-800 break-words">
                  {item.drug_name}
                </p>
                {item.specification && (
                  <p className="mt-0.5 text-[11px] text-slate-500">
                    规格：{item.specification}
                  </p>
                )}
              </div>
              <Badge
                variant={item.is_external ? "warning" : "secondary"}
                className="shrink-0 whitespace-nowrap text-[10px]"
              >
                {item.is_external ? "院外自备" : "院内药品"}
              </Badge>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}
