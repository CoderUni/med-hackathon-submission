import { ArrowDown, Check, GitMerge, PackageCheck, Truck } from "lucide-react";
import { cn } from "@/lib/utils";
import type {
  ExternalDeliveryStatus,
  Pathway,
  PathwayStageMeta,
} from "@/types/prescription";

interface WorkflowStepperProps {
  stages: PathwayStageMeta[];
  currentProgressId: number;
  pathway?: Pathway;
  externalDeliveryStatus?: ExternalDeliveryStatus;
  externalArrivedAt?: string | null;
  isRescheduled?: boolean;
  vertical?: boolean;
}

function formatShanghaiHHMM(iso?: string | null): string {
  if (!iso) return "";
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return "";
  return new Intl.DateTimeFormat("zh-CN", {
    timeZone: "Asia/Shanghai",
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
  }).format(date);
}

function StepRow({
  stepNumber,
  name,
  isCompleted,
  isCurrent,
  showConnector = true,
  note,
}: {
  stepNumber: number;
  name: string;
  isCompleted: boolean;
  isCurrent: boolean;
  showConnector?: boolean;
  note?: string;
}) {
  return (
    <div className="relative flex gap-3 pb-3.5 last:pb-0">
      {showConnector && (
        <span
          aria-hidden="true"
          className={cn(
            "absolute left-3.5 top-7 h-[calc(100%-1.25rem)] w-0.5",
            isCompleted ? "bg-emerald-500" : "bg-slate-200"
          )}
        />
      )}
      <div
        className={cn(
          "relative z-10 flex h-7 w-7 shrink-0 items-center justify-center rounded-full border text-xs font-semibold",
          isCompleted && "border-emerald-500 bg-emerald-500 text-white",
          isCurrent &&
            "border-primary bg-primary text-white ring-4 ring-primary/15",
          !isCompleted &&
            !isCurrent &&
            "border-slate-300 bg-white text-slate-400"
        )}
      >
        {isCompleted ? <Check className="h-3.5 w-3.5" /> : stepNumber}
      </div>
      <div className="min-w-0 flex-1 pt-0.5">
        <div className="flex flex-wrap items-center gap-1.5">
          <span
            className={cn(
              "text-sm font-medium leading-snug",
              isCurrent
                ? "font-semibold text-primary"
                : isCompleted
                ? "text-slate-800"
                : "text-slate-400"
            )}
          >
            {name}
          </span>
          {isCurrent && (
            <span className="rounded bg-primary/10 px-1.5 py-0.5 text-[11px] font-semibold text-primary whitespace-nowrap">
              当前节点
            </span>
          )}
        </div>
        {note && (
          <p className="mt-1 text-[11px] leading-relaxed text-slate-500">
            {note}
          </p>
        )}
      </div>
    </div>
  );
}

export function WorkflowStepper({
  stages,
  currentProgressId,
  pathway = "IN_HOUSE",
  externalDeliveryStatus = "NOT_APPLICABLE",
  externalArrivedAt,
  isRescheduled = false,
  vertical = false,
}: WorkflowStepperProps) {
  const currentIdx = stages.findIndex(
    (s) => s.progress_id === currentProgressId
  );

  const isStageCompleted = (progressId: number) => {
    const idx = stages.findIndex((s) => s.progress_id === progressId);
    if (idx < 0) return false;
    return currentProgressId === 80 ? idx <= currentIdx : idx < currentIdx;
  };

  const isStageCurrent = (progressId: number) =>
    progressId === currentProgressId && currentProgressId !== 80;

  // Parallel Branch Visualization for EXTERNAL and BOTH prescriptions in vertical patient view
  if (vertical && (pathway === "EXTERNAL" || pathway === "BOTH")) {
    const stageById = new Map(stages.map((s) => [s.progress_id, s]));
    const preStages = [10, 20]
      .map((id) => stageById.get(id))
      .filter((s): s is PathwayStageMeta => Boolean(s));
    const branchMainStages = [30, 40]
      .map((id) => stageById.get(id))
      .filter((s): s is PathwayStageMeta => Boolean(s));
    const postStages = [63, 70, 80]
      .map((id) => stageById.get(id))
      .filter((s): s is PathwayStageMeta => Boolean(s));

    const isPreArranged =
      isRescheduled || externalDeliveryStatus === "PRE_ARRANGED";
    const isArrived =
      externalDeliveryStatus === "ARRIVED" || currentProgressId >= 63;
    const isDelivering = externalDeliveryStatus === "DELIVERING" && !isArrived;
    const paymentTriggered =
      isArrived || isDelivering || currentProgressId >= 30;
    const arrivedHHMM = formatShanghaiHHMM(externalArrivedAt);

    return (
      <div className="space-y-2.5">
        {/* Top Shared Pre-Branch: 10 -> 20 */}
        <div className="space-y-0">
          {preStages.map((stage, idx) => (
            <StepRow
              key={stage.progress_id}
              stepNumber={idx + 1}
              name={stage.name}
              isCompleted={isStageCompleted(stage.progress_id)}
              isCurrent={isStageCurrent(stage.progress_id)}
              showConnector={idx < preStages.length - 1}
            />
          ))}
        </div>

        {/* Visual Split Indicator */}
        <div className="flex items-center gap-2 px-1">
          <div className="h-px flex-1 bg-slate-200" />
          <span className="inline-flex items-center gap-1 rounded-full border border-slate-200 bg-slate-50 px-2.5 py-0.5 text-[11px] font-medium text-slate-600">
            <ArrowDown className="h-3 w-3 text-slate-400" />
            缴费后双轨并行
          </span>
          <div className="h-px flex-1 bg-slate-200" />
        </div>

        {/* 2-Column Parallel Branch Zone (fits cleanly in 390px mobile without overflow) */}
        <div className="grid grid-cols-2 gap-2">
          {/* Left Track: Main Clinical Flow (30 -> 40) */}
          <div className="min-w-0 rounded-xl border border-sky-200/90 bg-sky-50/40 p-2.5">
            <p className="mb-2 text-[11px] font-bold text-sky-900">
              就诊主线
            </p>
            <div className="space-y-2.5">
              {branchMainStages.map((stage, idx) => {
                const stepNum = idx + 3;
                const done = isStageCompleted(stage.progress_id);
                const curr = isStageCurrent(stage.progress_id);
                return (
                  <div
                    key={stage.progress_id}
                    className="flex items-start gap-2"
                  >
                    <div
                      className={cn(
                        "mt-0.5 flex h-5 w-5 shrink-0 items-center justify-center rounded-full border text-[10px] font-bold",
                        done && "border-emerald-500 bg-emerald-500 text-white",
                        curr &&
                          "border-primary bg-primary text-white ring-2 ring-primary/20",
                        !done &&
                          !curr &&
                          "border-slate-300 bg-white text-slate-400"
                      )}
                    >
                      {done ? <Check className="h-3 w-3" /> : stepNum}
                    </div>
                    <div className="min-w-0 flex-1">
                      <p
                        className={cn(
                          "text-xs leading-snug break-words",
                          curr
                            ? "font-bold text-primary"
                            : done
                            ? "font-medium text-slate-800"
                            : "text-slate-500"
                        )}
                      >
                        {stage.progress_id === 40
                          ? "患者报到 / 打签"
                          : stage.name}
                      </p>
                      {curr && (
                        <span className="mt-0.5 inline-block rounded bg-primary/10 px-1.5 py-0.5 text-[10px] font-semibold text-primary">
                          当前节点
                        </span>
                      )}
                    </div>
                  </div>
                );
              })}
            </div>
          </div>

          {/* Right Track: Parallel External Pharmacy Delivery */}
          <div
            className={cn(
              "min-w-0 rounded-xl border p-2.5",
              isPreArranged
                ? "border-teal-200 bg-teal-50/60"
                : isArrived
                ? "border-emerald-200 bg-emerald-50/60"
                : isDelivering
                ? "border-amber-300 bg-amber-50/70"
                : "border-dashed border-slate-300 bg-slate-50/80"
            )}
          >
            <p
              className={cn(
                "mb-2 flex items-center gap-1 text-[11px] font-bold",
                isPreArranged
                  ? "text-teal-900"
                  : isArrived
                  ? "text-emerald-900"
                  : isDelivering
                  ? "text-amber-900"
                  : "text-slate-700"
              )}
            >
              {isPreArranged || isArrived ? (
                <PackageCheck className="h-3.5 w-3.5 shrink-0" />
              ) : (
                <Truck className="h-3.5 w-3.5 shrink-0" />
              )}
              <span className="truncate">院外药房并行配送</span>
            </p>

            {isPreArranged ? (
              <div className="space-y-1.5">
                <span className="inline-flex items-center gap-1 rounded-full bg-teal-600 px-2 py-0.5 text-[10px] font-bold text-white">
                  改日输液 · 已提前备药
                </span>
                <p className="text-[11px] leading-relaxed text-teal-900/90">
                  外购药已提前安排，您报到后无需等待送药，直接进入调配
                </p>
              </div>
            ) : (
              <div className="space-y-2">
                {[
                  {
                    key: "pay",
                    label: "缴费同步触发配送",
                    done: paymentTriggered,
                    active: !paymentTriggered,
                  },
                  {
                    key: "ship",
                    label: "院外药房配送中",
                    done: isArrived,
                    active: isDelivering,
                  },
                  {
                    key: "arrived",
                    label: arrivedHHMM
                      ? `静配检收完成 (${arrivedHHMM})`
                      : "静配检收完成",
                    done: isArrived,
                    active: false,
                  },
                ].map((m) => (
                  <div key={m.key} className="flex items-start gap-1.5">
                    <span
                      className={cn(
                        "mt-0.5 flex h-4 w-4 shrink-0 items-center justify-center rounded-full border text-[9px] font-bold",
                        m.done &&
                          "border-emerald-500 bg-emerald-500 text-white",
                        !m.done &&
                          m.active &&
                          "border-amber-500 bg-amber-500 text-white ring-2 ring-amber-200",
                        !m.done &&
                          !m.active &&
                          "border-slate-300 bg-white text-slate-400"
                      )}
                    >
                      {m.done ? <Check className="h-2.5 w-2.5" /> : "•"}
                    </span>
                    <span
                      className={cn(
                        "min-w-0 flex-1 text-[11px] leading-snug break-words",
                        m.done
                          ? "font-semibold text-emerald-900"
                          : m.active
                          ? "font-bold text-amber-900"
                          : "text-slate-500"
                      )}
                    >
                      {m.label}
                    </span>
                  </div>
                ))}
              </div>
            )}
          </div>
        </div>

        {/* Visual Convergence Connector */}
        <div className="flex items-center gap-2 px-1">
          <div className="h-px flex-1 bg-slate-200" />
          <span className="inline-flex items-center gap-1 rounded-full border border-teal-200 bg-teal-50 px-2.5 py-0.5 text-[11px] font-semibold text-teal-800">
            <GitMerge className="h-3 w-3" />
            汇合进入调配
          </span>
          <div className="h-px flex-1 bg-slate-200" />
        </div>

        {/* Post-Convergence Main Flow: 63 -> 70 -> 80 */}
        <div className="space-y-0">
          {postStages.map((stage, idx) => (
            <StepRow
              key={stage.progress_id}
              stepNumber={idx + 5}
              name={stage.name}
              isCompleted={isStageCompleted(stage.progress_id)}
              isCurrent={isStageCurrent(stage.progress_id)}
              showConnector={idx < postStages.length - 1}
            />
          ))}
        </div>
      </div>
    );
  }

  // Standard 7-step vertical timeline (IN_HOUSE)
  if (vertical) {
    return (
      <div className="space-y-0">
        {stages.map((stage, idx) => (
          <StepRow
            key={stage.progress_id}
            stepNumber={idx + 1}
            name={stage.name}
            isCompleted={isStageCompleted(stage.progress_id)}
            isCurrent={isStageCurrent(stage.progress_id)}
            showConnector={idx < stages.length - 1}
            note={
              stage.progress_id === 40 && pathway === "IN_HOUSE"
                ? "院内药品报到后直接进入调配，无需等待院外送药"
                : undefined
            }
          />
        ))}
      </div>
    );
  }

  return (
    <div className="flex flex-wrap items-center gap-1.5">
      {stages.map((stage, idx) => {
        const isCompleted = isStageCompleted(stage.progress_id);
        const isCurrent = isStageCurrent(stage.progress_id);
        return (
          <div key={stage.progress_id} className="flex items-center gap-1.5">
            <span
              className={cn(
                "rounded-md px-2 py-0.5 text-xs font-medium",
                isCompleted && "bg-emerald-50 text-emerald-700",
                isCurrent && "bg-primary text-white shadow-sm",
                !isCompleted && !isCurrent && "bg-slate-100 text-slate-400"
              )}
            >
              {stage.short_name}
            </span>
            {idx < stages.length - 1 && (
              <span className="text-xs text-slate-300">→</span>
            )}
          </div>
        );
      })}
    </div>
  );
}
