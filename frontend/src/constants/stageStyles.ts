import type { ExternalDeliveryStatus, Pathway } from "@/types/prescription";

export type StageActorType = "PATIENT" | "EXTERNAL" | "STAFF" | "COMPLETED";

export interface StageStyleConfig {
  progressId: number;
  title: string;
  actorType: StageActorType;
  actorTag: string;
  pillClass: string;
  dotClass: string;
  actorTagClass: string;
  stepIndex: Partial<Record<Pathway, number>>;
}

export interface PathwayStyleConfig {
  pathway: Pathway;
  label: string;
  badgeClass: string;
  totalSteps: number;
}

export interface ExternalDeliveryStyleConfig {
  status: ExternalDeliveryStatus;
  label: string;
  pillClass: string;
  dotClass: string;
}

export const MAIN_STAGE_SEQUENCE: number[] = [10, 20, 30, 40, 63, 70, 80];

export const PATHWAY_STAGE_SEQUENCES: Record<Pathway, number[]> = {
  IN_HOUSE: MAIN_STAGE_SEQUENCE,
  EXTERNAL: MAIN_STAGE_SEQUENCE,
  BOTH: MAIN_STAGE_SEQUENCE,
};

export const PATHWAY_STYLES: Record<Pathway, PathwayStyleConfig> = {
  IN_HOUSE: {
    pathway: "IN_HOUSE",
    label: "院内处方",
    badgeClass: "border-sky-200 bg-sky-50 text-sky-700 whitespace-nowrap",
    totalSteps: 7,
  },
  EXTERNAL: {
    pathway: "EXTERNAL",
    label: "外购药处方",
    badgeClass: "border-amber-200 bg-amber-50 text-amber-800 whitespace-nowrap",
    totalSteps: 7,
  },
  BOTH: {
    pathway: "BOTH",
    label: "院内+外购",
    badgeClass:
      "border-violet-200 bg-violet-50 text-violet-700 whitespace-nowrap",
    totalSteps: 7,
  },
};

export function getPathwayStyle(pathway: Pathway): PathwayStyleConfig {
  return PATHWAY_STYLES[pathway] ?? PATHWAY_STYLES.IN_HOUSE;
}

export const EXTERNAL_DELIVERY_STYLES: Record<
  ExternalDeliveryStatus,
  ExternalDeliveryStyleConfig
> = {
  NOT_APPLICABLE: {
    status: "NOT_APPLICABLE",
    label: "院内发药",
    pillClass: "border-slate-200 bg-slate-50 text-slate-500 whitespace-nowrap",
    dotClass: "bg-slate-400",
  },
  PENDING_PAYMENT: {
    status: "PENDING_PAYMENT",
    label: "待缴费触发配送",
    pillClass:
      "border-dashed border-slate-300 bg-slate-100 text-slate-600 whitespace-nowrap",
    dotClass: "bg-slate-400",
  },
  DELIVERING: {
    status: "DELIVERING",
    label: "外购药配送中",
    pillClass:
      "border-amber-300 bg-amber-50 text-amber-800 whitespace-nowrap",
    dotClass: "bg-amber-500",
  },
  ARRIVED: {
    status: "ARRIVED",
    label: "自备药已检收",
    pillClass:
      "border-emerald-300 bg-emerald-50 text-emerald-700 whitespace-nowrap",
    dotClass: "bg-emerald-500",
  },
  PRE_ARRANGED: {
    status: "PRE_ARRANGED",
    label: "改日输液·已备药",
    pillClass: "border-teal-300 bg-teal-50 text-teal-800 whitespace-nowrap",
    dotClass: "bg-teal-500",
  },
};

export function getExternalDeliveryStyle(
  status: ExternalDeliveryStatus
): ExternalDeliveryStyleConfig {
  return (
    EXTERNAL_DELIVERY_STYLES[status] ?? EXTERNAL_DELIVERY_STYLES.NOT_APPLICABLE
  );
}

export const STAGE_STYLES: Record<number, StageStyleConfig> = {
  10: {
    progressId: 10,
    title: "医生开医嘱",
    actorType: "STAFF",
    actorTag: "医护待办",
    pillClass: "bg-blue-50 text-blue-700 border-solid border-blue-300",
    dotClass: "bg-blue-500",
    actorTagClass: "bg-blue-100/80 text-blue-700 border border-blue-200/80",
    stepIndex: { IN_HOUSE: 1, EXTERNAL: 1, BOTH: 1 },
  },
  20: {
    progressId: 20,
    title: "患者缴费",
    actorType: "PATIENT",
    actorTag: "等待患者",
    pillClass: "bg-slate-100 text-slate-500 border-dashed border-slate-300",
    dotClass: "bg-slate-400",
    actorTagClass: "bg-slate-100 text-slate-500 border border-slate-200",
    stepIndex: { IN_HOUSE: 2, EXTERNAL: 2, BOTH: 2 },
  },
  30: {
    progressId: 30,
    title: "药师处方审核",
    actorType: "STAFF",
    actorTag: "药师待办",
    pillClass: "bg-indigo-50 text-indigo-700 border-solid border-indigo-300",
    dotClass: "bg-indigo-500",
    actorTagClass:
      "bg-indigo-100/80 text-indigo-700 border border-indigo-200/80",
    stepIndex: { IN_HOUSE: 3, EXTERNAL: 3, BOTH: 3 },
  },
  40: {
    progressId: 40,
    title: "患者报到 / 打印输液标签",
    actorType: "STAFF",
    actorTag: "静配/护理",
    pillClass: "bg-cyan-50 text-cyan-800 border-solid border-cyan-300",
    dotClass: "bg-cyan-500",
    actorTagClass: "bg-cyan-100/80 text-cyan-800 border border-cyan-200/80",
    stepIndex: { IN_HOUSE: 4, EXTERNAL: 4, BOTH: 4 },
  },
  63: {
    progressId: 63,
    title: "输液调配",
    actorType: "STAFF",
    actorTag: "静配调配",
    pillClass: "bg-teal-50 text-teal-800 border-solid border-teal-300",
    dotClass: "bg-teal-500",
    actorTagClass: "bg-teal-100/80 text-teal-800 border border-teal-200/80",
    stepIndex: { IN_HOUSE: 5, EXTERNAL: 5, BOTH: 5 },
  },
  70: {
    progressId: 70,
    title: "成品输液复核与送达",
    actorType: "STAFF",
    actorTag: "复核送达",
    pillClass: "bg-sky-50 text-sky-800 border-solid border-sky-300",
    dotClass: "bg-sky-500",
    actorTagClass: "bg-sky-100/80 text-sky-800 border border-sky-200/80",
    stepIndex: { IN_HOUSE: 6, EXTERNAL: 6, BOTH: 6 },
  },
  80: {
    progressId: 80,
    title: "患者用药",
    actorType: "COMPLETED",
    actorTag: "已完成",
    pillClass: "bg-emerald-50 text-emerald-700 border-solid border-emerald-300",
    dotClass: "bg-emerald-500",
    actorTagClass:
      "bg-emerald-100/80 text-emerald-700 border border-emerald-200/80",
    stepIndex: { IN_HOUSE: 7, EXTERNAL: 7, BOTH: 7 },
  },
};

export function getStageStyle(
  progressId: number,
  fallbackTitle?: string
): StageStyleConfig {
  const found = STAGE_STYLES[progressId];
  if (found) {
    return found;
  }
  return {
    progressId,
    title: fallbackTitle ?? `阶段 ${progressId}`,
    actorType: "STAFF",
    actorTag: "处理中",
    pillClass: "bg-slate-100 text-slate-700 border-solid border-slate-300",
    dotClass: "bg-slate-500",
    actorTagClass: "bg-slate-100 text-slate-600 border border-slate-200",
    stepIndex: {},
  };
}

export function getStageStepProgress(
  pathway: Pathway,
  progressId: number
): { currentStep: number; totalSteps: number; sequence: number[] } {
  const sequence =
    PATHWAY_STAGE_SEQUENCES[pathway] ?? PATHWAY_STAGE_SEQUENCES.IN_HOUSE;
  const idx = sequence.indexOf(progressId);
  const currentStep = idx >= 0 ? idx + 1 : 1;
  return {
    currentStep,
    totalSteps: sequence.length,
    sequence,
  };
}

export function isStaffActionStage(progressId: number): boolean {
  return getStageStyle(progressId).actorType === "STAFF";
}
