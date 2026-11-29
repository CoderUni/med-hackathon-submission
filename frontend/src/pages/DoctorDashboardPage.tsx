import { useEffect, useRef, useState } from "react";
import { useSearchParams } from "react-router-dom";
import {
  AlertTriangle,
  ArrowRight,
  CalendarClock,
  CheckCircle2,
  Clock,
  Droplets,
  Filter,
  Loader2,
  PackageCheck,
  Pencil,
  QrCode,
  RotateCcw,
  Search,
  Truck,
  Undo2,
  X,
} from "lucide-react";
import { DoctorLayout } from "@/components/DoctorLayout";
import { EditPrescriptionModal } from "@/components/EditPrescriptionModal";
import { PatientQrDialog } from "@/components/PatientQrDialog";
import { SimTimeSelector } from "@/components/SimTimeSelector";
import { Alert } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { Tabs, TabsList, TabsTrigger } from "@/components/ui/tabs";
import {
  getExternalDeliveryStyle,
  getPathwayStyle,
  getStageStepProgress,
  getStageStyle,
  isStaffActionStage,
} from "@/constants/stageStyles";
import {
  useAdvancePrescription,
  usePrescriptions,
  useSimulateDelay,
  useUndoPrescription,
  useUpdateExternalDelivery,
} from "@/hooks/usePrescriptions";
import { cn } from "@/lib/utils";
import type { Prescription } from "@/types/prescription";
import {
  buildSimTimeTooltip,
  normalizeSimTimeParam,
} from "@/utils/checkinPolicy";

interface RowFeedback {
  type: "advance" | "undo" | "edit" | "delivery";
}

interface TransitionToast {
  id: number;
  type: "advance" | "undo" | "delay" | "edit" | "delivery" | "error";
  message: string;
}

interface PendingRowAction {
  id: number;
  action: "advance" | "undo" | "delay" | "delivery";
}

export function DoctorDashboardPage() {
  const [searchParams, setSearchParams] = useSearchParams();
  const simTime = normalizeSimTimeParam(searchParams.get("sim_time"));

  const handleSimTimeChange = (next: string | null) => {
    const updated = new URLSearchParams(searchParams);
    if (next) {
      updated.set("sim_time", next);
    } else {
      updated.delete("sim_time");
    }
    setSearchParams(updated, { replace: true });
  };

  const [statusTab, setStatusTab] = useState<"pending" | "completed" | "all">(
    "pending"
  );
  const [pathwayFilter, setPathwayFilter] = useState<string>("");
  const [staffOnlyFilter, setStaffOnlyFilter] = useState<boolean>(false);
  const [searchQuery, setSearchQuery] = useState(
    () => searchParams.get("q") ?? ""
  );
  const [qrTarget, setQrTarget] = useState<Prescription | null>(null);
  const [editTarget, setEditTarget] = useState<Prescription | null>(null);

  // Transient UI state for row flash, badge pop, per-row spinner, and toasts
  const [rowFeedback, setRowFeedback] = useState<Record<number, RowFeedback>>(
    {}
  );
  const [toasts, setToasts] = useState<TransitionToast[]>([]);
  const [pendingAction, setPendingAction] = useState<PendingRowAction | null>(
    null
  );

  const rowTimersRef = useRef<Record<number, number>>({});
  const toastTimersRef = useRef<Record<number, number>>({});
  const toastSeqRef = useRef<number>(1);

  useEffect(() => {
    return () => {
      Object.values(rowTimersRef.current).forEach((t) => window.clearTimeout(t));
      Object.values(toastTimersRef.current).forEach((t) =>
        window.clearTimeout(t)
      );
    };
  }, []);

  const { data, isLoading, isError, error, dataUpdatedAt, refetch } = usePrescriptions({
    status: statusTab,
    q: searchQuery.trim() || undefined,
    pathway: pathwayFilter || undefined,
    multiplier: 1.5,
    sim_time: simTime,
  });

  const advanceMutation = useAdvancePrescription();
  const undoMutation = useUndoPrescription();
  const delayMutation = useSimulateDelay();
  const deliveryMutation = useUpdateExternalDelivery();

  const triggerRowFeedback = (id: number, type: RowFeedback["type"]) => {
    if (rowTimersRef.current[id]) {
      window.clearTimeout(rowTimersRef.current[id]);
    }
    setRowFeedback((prev) => ({ ...prev, [id]: { type } }));
    rowTimersRef.current[id] = window.setTimeout(() => {
      setRowFeedback((prev) => {
        const next = { ...prev };
        delete next[id];
        return next;
      });
      delete rowTimersRef.current[id];
    }, 1800);
  };

  const dismissToast = (toastId: number) => {
    if (toastTimersRef.current[toastId]) {
      window.clearTimeout(toastTimersRef.current[toastId]);
      delete toastTimersRef.current[toastId];
    }
    setToasts((prev) => prev.filter((t) => t.id !== toastId));
  };

  const pushToast = (type: TransitionToast["type"], message: string) => {
    const id = toastSeqRef.current++;
    setToasts((prev) => [...prev.slice(-3), { id, type, message }]);
    toastTimersRef.current[id] = window.setTimeout(() => {
      dismissToast(id);
    }, 3500);
  };

  const handleAdvance = (rx: Prescription) => {
    const oldStageName = getStageStyle(rx.progress_id, rx.stage_name).title;
    setPendingAction({ id: rx.id, action: "advance" });
    advanceMutation.mutate(rx.id, {
      onSuccess: (res) => {
        const updated = res.prescription;
        const newStageName = getStageStyle(
          updated.progress_id,
          updated.stage_name
        ).title;
        triggerRowFeedback(rx.id, "advance");
        pushToast(
          "advance",
          `✓ 处方 ${rx.prescription_no} 状态已更新：${oldStageName} → ${newStageName}`
        );
      },
      onError: (error) => pushToast("error", `推进失败：${error.message}`),
      onSettled: () => {
        setPendingAction((cur) =>
          cur?.id === rx.id && cur.action === "advance" ? null : cur
        );
      },
    });
  };

  const handleUndo = (rx: Prescription) => {
    const oldStageName = getStageStyle(rx.progress_id, rx.stage_name).title;
    setPendingAction({ id: rx.id, action: "undo" });
    undoMutation.mutate(rx.id, {
      onSuccess: (res) => {
        const updated = res.prescription;
        const newStageName = getStageStyle(
          updated.progress_id,
          updated.stage_name
        ).title;
        triggerRowFeedback(rx.id, "undo");
        pushToast(
          "undo",
          `↺ 处方 ${rx.prescription_no} 进度已撤回：${oldStageName} → ${newStageName}`
        );
      },
      onError: (error) => pushToast("error", `撤回失败：${error.message}`),
      onSettled: () => {
        setPendingAction((cur) =>
          cur?.id === rx.id && cur.action === "undo" ? null : cur
        );
      },
    });
  };

  const handleSimulateDelay = (rx: Prescription) => {
    setPendingAction({ id: rx.id, action: "delay" });
    delayMutation.mutate(
      { id: rx.id, minutes: 30 },
      {
        onSuccess: () => {
          pushToast(
            "delay",
            `⏱ 处方 ${rx.prescription_no} 当前环节耗时已模拟增加 30 分钟`
          );
        },
        onError: (error) => pushToast("error", `模拟超时失败：${error.message}`),
        onSettled: () => {
          setPendingAction((cur) =>
            cur?.id === rx.id && cur.action === "delay" ? null : cur
          );
        },
      }
    );
  };

  const handleToggleExternalDelivery = (
    rx: Prescription,
    nextStatus: "ARRIVED" | "DELIVERING"
  ) => {
    setPendingAction({ id: rx.id, action: "delivery" });
    deliveryMutation.mutate(
      { id: rx.id, status: nextStatus, simTime },
      {
        onSuccess: () => {
          triggerRowFeedback(rx.id, "delivery");
          pushToast(
            "delivery",
            nextStatus === "ARRIVED"
              ? `✓ 处方 ${rx.prescription_no} 院外自备药已确认到院检收`
              : `↺ 处方 ${rx.prescription_no} 自备药状态已退回「配送中」`
          );
        },
        onError: (error) =>
          pushToast("error", `更新配送状态失败：${error.message}`),
        onSettled: () => {
          setPendingAction((cur) =>
            cur?.id === rx.id && cur.action === "delivery" ? null : cur
          );
        },
      }
    );
  };

  const allPrescriptions = data?.prescriptions ?? [];
  const staffActionCount = allPrescriptions.filter((p) =>
    isStaffActionStage(p.progress_id)
  ).length;
  const prescriptions = staffOnlyFilter
    ? allPrescriptions.filter((p) => isStaffActionStage(p.progress_id))
    : allPrescriptions;

  const overdueCount = prescriptions.filter((p) => p.is_overdue).length;
  const externalCount = prescriptions.filter(
    (p) => p.pathway === "EXTERNAL" || p.pathway === "BOTH"
  ).length;

  return (
    <DoctorLayout>
      {/* Top-right auto-dismissing transition toasts */}
      <div
        aria-live="polite"
        className="pointer-events-none fixed right-5 top-5 z-50 flex max-w-md flex-col gap-2"
      >
        {toasts.map((toast) => (
          <div
            key={toast.id}
            className={cn(
              "pointer-events-auto flex items-center gap-2.5 rounded-lg border px-4 py-3 text-sm font-medium shadow-lg backdrop-blur transition-all duration-300",
              toast.type === "advance" &&
                "border-emerald-300 bg-emerald-50/95 text-emerald-900",
              toast.type === "delivery" &&
                "border-teal-300 bg-teal-50/95 text-teal-900",
              toast.type === "undo" &&
                "border-amber-300 bg-amber-50/95 text-amber-900",
              toast.type === "delay" &&
                "border-sky-300 bg-sky-50/95 text-sky-900",
              toast.type === "edit" &&
                "border-indigo-300 bg-indigo-50/95 text-indigo-900",
              toast.type === "error" &&
                "border-red-300 bg-red-50/95 text-red-900"
            )}
          >
            {toast.type === "advance" && (
              <CheckCircle2 className="h-4 w-4 shrink-0 text-emerald-600" />
            )}
            {toast.type === "delivery" && (
              <PackageCheck className="h-4 w-4 shrink-0 text-teal-600" />
            )}
            {toast.type === "undo" && (
              <RotateCcw className="h-4 w-4 shrink-0 text-amber-600" />
            )}
            {toast.type === "delay" && (
              <Clock className="h-4 w-4 shrink-0 text-sky-600" />
            )}
            {toast.type === "edit" && (
              <CheckCircle2 className="h-4 w-4 shrink-0 text-indigo-600" />
            )}
            {toast.type === "error" && (
              <AlertTriangle className="h-4 w-4 shrink-0 text-red-600" />
            )}
            <span className="leading-snug">{toast.message}</span>
            <button
              type="button"
              onClick={() => dismissToast(toast.id)}
              aria-label="关闭通知"
              className="ml-1 rounded p-0.5 opacity-60 hover:opacity-100"
            >
              <X className="h-3.5 w-3.5" />
            </button>
          </div>
        ))}
      </div>

      <div className="space-y-6">
        <div className="flex flex-wrap items-center justify-between gap-4">
          <div>
            <h1 className="text-2xl font-bold text-slate-900">
              处方全流程看板
            </h1>
            <p className="mt-1 text-sm text-slate-500">
              实时追踪院内与外购药处方流转状态、PIVAS等待时间预测及超时风险（每 3 秒自动刷新）
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-3 text-sm">
            <div className="rounded-lg border border-slate-200 bg-white px-3.5 py-2 shadow-sm">
              <span className="text-slate-500">当前列表：</span>
              <span className="font-bold text-slate-900">
                {isError && !data ? "—" : prescriptions.length} 张
              </span>
            </div>
            <div className="rounded-lg border border-blue-200 bg-blue-50 px-3.5 py-2 shadow-sm">
              <span className="text-blue-700">医护待办：</span>
              <span className="font-bold text-blue-900">
                {isError && !data ? "—" : staffActionCount} 张
              </span>
            </div>
            <div className="rounded-lg border border-amber-200 bg-amber-50 px-3.5 py-2 shadow-sm">
              <span className="text-amber-800">含外购药：</span>
              <span className="font-bold text-amber-900">{isError && !data ? "—" : externalCount} 张</span>
            </div>
            <div className="rounded-lg border border-red-200 bg-red-50 px-3.5 py-2 shadow-sm">
              <span className="text-red-700">超时预警：</span>
              <span className="font-bold text-red-800">{isError && !data ? "—" : overdueCount} 张</span>
            </div>
          </div>
        </div>

        <Card>
          <CardContent className="flex flex-wrap items-center justify-between gap-2.5 p-3.5 xl:p-4">
            <div className="flex flex-wrap items-center gap-2">
              <Tabs
                value={statusTab}
                onValueChange={(val) =>
                  setStatusTab(val as "pending" | "completed" | "all")
                }
              >
                <TabsList>
                  <TabsTrigger value="pending">进行中</TabsTrigger>
                  <TabsTrigger value="completed">已完成</TabsTrigger>
                  <TabsTrigger value="all">全部处方</TabsTrigger>
                </TabsList>
              </Tabs>

              <button
                type="button"
                role="switch"
                aria-checked={staffOnlyFilter}
                onClick={() => setStaffOnlyFilter((prev) => !prev)}
                className={cn(
                  "inline-flex items-center gap-1.5 rounded-lg border px-2.5 py-1.5 text-xs font-semibold transition-all whitespace-nowrap",
                  staffOnlyFilter
                    ? "border-blue-500 bg-blue-600 text-white shadow-sm"
                    : "border-slate-200 bg-white text-slate-700 hover:border-blue-300 hover:bg-blue-50/50"
                )}
              >
                <Filter className="h-3.5 w-3.5" />
                <span>仅看医护待办</span>
                <span
                  className={cn(
                    "rounded-full px-1.5 py-0.2 text-[11px]",
                    staffOnlyFilter
                      ? "bg-white/20 text-white"
                      : "bg-slate-100 text-slate-600"
                  )}
                >
                  {staffActionCount}
                </span>
              </button>
            </div>

            <div className="flex min-w-0 flex-1 flex-wrap items-center justify-end gap-2">
              <SimTimeSelector
                value={simTime}
                onChange={handleSimTimeChange}
              />

              <div className="flex flex-wrap rounded-lg border border-slate-200 bg-slate-50 p-0.5 text-xs">
                {[
                  { value: "", label: "全部路径" },
                  { value: "IN_HOUSE", label: "院内处方" },
                  { value: "EXTERNAL", label: "外购药处方" },
                  { value: "BOTH", label: "院内+外购" },
                ].map((opt) => (
                  <button
                    key={opt.value}
                    type="button"
                    onClick={() => setPathwayFilter(opt.value)}
                    className={`rounded-md px-2 py-1.5 font-medium whitespace-nowrap transition-colors ${
                      pathwayFilter === opt.value
                        ? "bg-white text-slate-900 shadow-sm"
                        : "text-slate-500 hover:text-slate-800"
                    }`}
                  >
                    {opt.label}
                  </button>
                ))}
              </div>

              <div className="relative w-full min-w-[180px] sm:w-56 xl:w-64">
                <Search className="pointer-events-none absolute left-3 top-2.5 h-4 w-4 text-slate-400" />
                <Input
                  id="dashboard-search"
                  name="q"
                  aria-label="搜索处方号、病人号、姓名或药品"
                  value={searchQuery}
                  onChange={(e) => setSearchQuery(e.target.value)}
                  placeholder="搜索处方号 / 病人号 / 姓名 / 药品"
                  className="pl-9"
                />
              </div>
            </div>
          </CardContent>
        </Card>

        {isError && (
          <Alert variant="danger">
            <p>获取处方失败：{error.message}</p>
            <p className="mt-1 text-xs">
              {data
                ? `当前显示旧数据，上次成功更新：${new Date(dataUpdatedAt).toLocaleTimeString("zh-CN")}`
                : "暂时无法确认处方状态，请检查网络后重试。"}
            </p>
            <Button className="mt-2" size="sm" variant="outline" onClick={() => void refetch()}>
              重试
            </Button>
          </Alert>
        )}

        <Card className="overflow-hidden">
          {isLoading ? (
            <div className="p-10 text-center text-sm text-slate-500">
              正在加载处方数据...
            </div>
          ) : isError && prescriptions.length === 0 ? null : prescriptions.length === 0 ? (
            <div className="p-10 text-center text-sm text-slate-500">
              {staffOnlyFilter
                ? "当前筛选条件下暂无医护待办处方"
                : "当前筛选条件下暂无处方记录"}
            </div>
          ) : (
            <Table
              wrapperClassName="w-full overflow-x-hidden"
              className="w-full table-fixed border-collapse"
            >
              <colgroup>
                <col className="w-[15%]" />
                <col className="w-[25%]" />
                <col className="w-[11%]" />
                <col className="w-[21%]" />
                <col className="w-[12%]" />
                <col className="w-[16%]" />
              </colgroup>
              <TableHeader>
                <TableRow>
                  <TableHead className="px-2.5 xl:px-3.5">处方 / 患者信息</TableHead>
                  <TableHead className="px-2.5 xl:px-3.5">药品明细</TableHead>
                  <TableHead className="px-2.5 xl:px-3.5">途径 / 补液</TableHead>
                  <TableHead className="px-2.5 xl:px-3.5">当前环节 / 进度</TableHead>
                  <TableHead className="px-2.5 xl:px-3.5">预估 / 已耗时</TableHead>
                  <TableHead className="px-2.5 xl:px-3.5 text-right">操作</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {prescriptions.map((rx) => {
                  const pathwayStyle = getPathwayStyle(rx.pathway);
                  const stageStyle = getStageStyle(
                    rx.progress_id,
                    rx.stage_name
                  );
                  const stepProgress = getStageStepProgress(
                    rx.pathway,
                    rx.progress_id
                  );
                  const isWaitingExternalOrPatient =
                    stageStyle.actorType === "PATIENT" ||
                    stageStyle.actorType === "EXTERNAL";
                  const nextStageTitle = rx.next_progress_id
                    ? getStageStyle(
                        rx.next_progress_id,
                        rx.next_stage_name ?? undefined
                      ).title
                    : null;

                  const feedback = rowFeedback[rx.id];
                  const isRowAdvancing =
                    pendingAction?.id === rx.id &&
                    pendingAction.action === "advance";
                  const isRowUndoing =
                    pendingAction?.id === rx.id &&
                    pendingAction.action === "undo";
                  const isRowDelaying =
                    pendingAction?.id === rx.id &&
                    pendingAction.action === "delay";
                  const isRowDeliveryUpdating =
                    pendingAction?.id === rx.id &&
                    pendingAction.action === "delivery";
                  const isRowBusy = pendingAction?.id === rx.id;
                  const deliveryStyle = getExternalDeliveryStyle(
                    rx.external_delivery_status
                  );
                  const showParallelDeliveryControl =
                    (rx.pathway === "EXTERNAL" || rx.pathway === "BOTH") &&
                    (rx.progress_id === 20 ||
                      rx.progress_id === 30 ||
                      rx.progress_id === 40);

                  return (
                    <TableRow
                      key={rx.id}
                      className={cn(
                        "border-l-4 transition-colors duration-300",
                        rx.is_overdue
                          ? "border-l-red-500"
                          : "border-l-transparent",
                        feedback?.type === "advance" ||
                          feedback?.type === "delivery"
                          ? "bg-emerald-50/90 hover:bg-emerald-50"
                          : feedback?.type === "undo"
                          ? "bg-amber-50/90 hover:bg-amber-50"
                          : feedback?.type === "edit"
                          ? "bg-indigo-50/90 hover:bg-indigo-50"
                          : rx.is_overdue
                          ? "bg-red-50/35 hover:bg-red-50/60"
                          : ""
                      )}
                    >
                      {/* Col 1: 处方 / 患者信息 (~15%) */}
                      <TableCell className="px-2.5 py-2.5 align-top xl:px-3.5">
                        <div className="min-w-0 space-y-0.5">
                          <div className="flex flex-wrap items-center gap-1">
                            <span
                              title={rx.patient_name || "未填姓名"}
                              className="truncate text-sm font-semibold text-slate-900"
                            >
                              {rx.patient_name || "未填姓名"}
                            </span>
                            {rx.is_prescription_edited && (
                              <span
                                title={rx.edit_summary || "医生已调整处方"}
                                className="inline-flex shrink-0 items-center rounded border border-indigo-200 bg-indigo-50 px-1.5 py-0.5 text-[10px] font-semibold text-indigo-700"
                              >
                                已修改
                              </span>
                            )}
                          </div>
                          <div
                            title={`病人号：${rx.patient_no}`}
                            className="truncate font-mono text-xs font-medium text-slate-600"
                          >
                            {rx.patient_no}
                          </div>
                          <div
                            title={`处方号：${rx.prescription_no}`}
                            className="truncate font-mono text-[11px] font-semibold text-slate-800"
                          >
                            {rx.prescription_no}
                          </div>
                          <div className="truncate text-[11px] text-slate-400">
                            {rx.medication_date ?? "—"}
                          </div>
                        </div>
                      </TableCell>

                      {/* Col 2: 药品明细 (~25%) */}
                      <TableCell className="px-2.5 py-2.5 align-top xl:px-3.5">
                        <div className="min-w-0 space-y-1 text-xs text-slate-700">
                          {rx.items.map((item) => (
                            <div
                              key={item.id}
                              className="flex items-start gap-1 leading-snug"
                            >
                              <span
                                className={cn(
                                  "mt-0.5 inline-flex shrink-0 rounded px-1 py-0.2 text-[10px] font-semibold whitespace-nowrap",
                                  item.is_external
                                    ? "bg-amber-100 text-amber-800"
                                    : "bg-slate-100 text-slate-600"
                                )}
                              >
                                {item.is_external ? "自备" : "院内"}
                              </span>
                              <span
                                title={
                                  item.specification
                                    ? `${item.drug_name}（${item.specification}）`
                                    : item.drug_name
                                }
                                className="min-w-0 flex-1 whitespace-normal break-words"
                              >
                                {item.drug_name}
                              </span>
                            </div>
                          ))}
                        </div>
                        {rx.progress_id < 80 && (
                          <div className="mt-2">
                            <button
                              type="button"
                              disabled={isRowBusy}
                              onClick={() => setEditTarget(rx)}
                              className="inline-flex items-center gap-1 rounded-md border border-indigo-200 bg-white px-2 py-0.5 text-[11px] font-medium text-indigo-700 transition-colors hover:border-indigo-300 hover:bg-indigo-50 disabled:opacity-50 whitespace-nowrap"
                            >
                              <Pencil className="h-3 w-3 shrink-0" />
                              编辑处方
                            </button>
                          </div>
                        )}
                      </TableCell>

                      {/* Col 3: 途径 / 补液 (~11%) */}
                      <TableCell className="px-2.5 py-2.5 align-top xl:px-3.5">
                        <div className="flex flex-col items-start gap-1">
                          <Badge
                            className={cn(
                              "px-2 py-0.5 text-[11px]",
                              pathwayStyle.badgeClass
                            )}
                          >
                            {pathwayStyle.label}
                          </Badge>
                          {rx.is_rescheduled && (
                            <span className="inline-flex items-center rounded-full border border-teal-200 bg-teal-50 px-2 py-0.5 text-[11px] font-semibold text-teal-800 whitespace-nowrap">
                              改日输液
                            </span>
                          )}
                          {rx.volume_ml !== undefined && rx.volume_ml > 0 && (
                            <span
                              title={`该处方预计补液量 ${rx.volume_ml} ml`}
                              className="inline-flex items-center gap-1 rounded-md border border-sky-200 bg-sky-50 px-1.5 py-0.5 text-[11px] font-medium text-sky-800 whitespace-nowrap"
                            >
                              <Droplets className="h-3 w-3 shrink-0 text-sky-600" />
                              {rx.volume_ml} ml
                            </span>
                          )}
                          {rx.progress_id < 40 &&
                            rx.checkin_eligibility?.requires_reschedule && (
                              <span
                                title={buildSimTimeTooltip(
                                  rx.checkin_eligibility
                                )}
                                className="inline-flex items-center gap-1 rounded-full border border-rose-300 bg-rose-50 px-2 py-0.5 text-[11px] font-semibold text-rose-700 whitespace-nowrap"
                              >
                                <CalendarClock className="h-3 w-3 shrink-0" />
                                建议择期
                              </span>
                            )}
                          {rx.progress_id < 40 &&
                            rx.checkin_eligibility?.status === "TIGHT" && (
                              <span
                                title={rx.checkin_eligibility.headline}
                                className="inline-flex items-center gap-1 rounded-full border border-amber-300 bg-amber-50 px-2 py-0.5 text-[11px] font-semibold text-amber-800 whitespace-nowrap"
                              >
                                <Clock className="h-3 w-3 shrink-0" />
                                临近截止
                              </span>
                            )}
                        </div>
                      </TableCell>

                      {/* Col 4: 当前环节 / 进度 (~21%) */}
                      <TableCell className="px-2.5 py-2.5 align-top xl:px-3.5">
                        <div className="min-w-0 space-y-1.5">
                          <div className="flex flex-wrap items-center gap-1">
                            <span
                              className={cn(
                                "inline-flex max-w-full items-center gap-1.5 rounded-full border px-2.5 py-0.5 text-xs font-semibold leading-snug transition-all duration-300",
                                stageStyle.pillClass,
                                feedback?.type === "advance" &&
                                  "ring-2 ring-emerald-400 scale-[1.02]",
                                feedback?.type === "undo" &&
                                  "ring-2 ring-amber-400 scale-[1.02]",
                                feedback?.type === "edit" &&
                                  "ring-2 ring-indigo-400 scale-[1.02]"
                              )}
                            >
                              <span
                                className={cn(
                                  "h-1.5 w-1.5 shrink-0 rounded-full",
                                  stageStyle.dotClass
                                )}
                              />
                              <span className="break-words">
                                {stageStyle.title}
                              </span>
                            </span>

                            <span
                              className={cn(
                                "inline-flex items-center rounded-md px-1.5 py-0.5 text-[10px] font-medium whitespace-nowrap",
                                stageStyle.actorTagClass
                              )}
                            >
                              {stageStyle.actorTag}
                            </span>

                            {feedback && (
                              <span
                                className={cn(
                                  "inline-flex items-center rounded-full px-1.5 py-0.5 text-[10px] font-semibold text-white shadow-sm whitespace-nowrap",
                                  feedback.type === "advance" ||
                                    feedback.type === "delivery"
                                    ? "bg-emerald-600"
                                    : feedback.type === "edit"
                                    ? "bg-indigo-600"
                                    : "bg-amber-600"
                                )}
                              >
                                {feedback.type === "advance"
                                  ? "已更新"
                                  : feedback.type === "delivery"
                                  ? "配送已更新"
                                  : feedback.type === "edit"
                                  ? "已修改"
                                  : "已撤回"}
                              </span>
                            )}
                          </div>

                          <div className="flex flex-wrap items-center gap-1.5">
                            <div
                              className="flex items-center gap-0.5 xl:gap-1"
                              aria-label={`当前第 ${stepProgress.currentStep} 步，共 ${stepProgress.totalSteps} 步`}
                            >
                              {stepProgress.sequence.map((stageId, idx) => {
                                const isFilled = idx < stepProgress.currentStep;
                                return (
                                  <span
                                    key={stageId}
                                    className={cn(
                                      "h-1.5 w-2.5 xl:w-3.5 rounded-full transition-colors duration-300",
                                      isFilled
                                        ? stageStyle.dotClass
                                        : "bg-slate-200"
                                    )}
                                  />
                                );
                              })}
                            </div>
                            <span className="text-[11px] font-medium text-slate-500 whitespace-nowrap">
                              第 {stepProgress.currentStep}/{stepProgress.totalSteps} 步
                            </span>
                          </div>

                          {/* Parallel External-Drug Delivery Control */}
                          {showParallelDeliveryControl && (
                            <div className="flex flex-wrap items-center gap-1 pt-0.5">
                              {rx.is_rescheduled ||
                              rx.external_delivery_status === "PRE_ARRANGED" ? (
                                <span
                                  className={cn(
                                    "inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-[11px] font-semibold",
                                    deliveryStyle.pillClass
                                  )}
                                >
                                  <PackageCheck className="h-3 w-3 shrink-0" />
                                  {deliveryStyle.label}
                                </span>
                              ) : rx.external_delivery_status === "DELIVERING" ? (
                                <>
                                  <span
                                    className={cn(
                                      "inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-[11px] font-semibold",
                                      deliveryStyle.pillClass
                                    )}
                                  >
                                    <Truck className="h-3 w-3 shrink-0" />
                                    {deliveryStyle.label}
                                  </span>
                                  <button
                                    type="button"
                                    disabled={isRowBusy}
                                    onClick={() =>
                                      handleToggleExternalDelivery(rx, "ARRIVED")
                                    }
                                    className="inline-flex items-center gap-1 rounded-md border border-emerald-300 bg-emerald-50 px-2 py-0.5 text-[11px] font-semibold text-emerald-800 transition-colors hover:bg-emerald-100 disabled:opacity-50 whitespace-nowrap"
                                  >
                                    {isRowDeliveryUpdating ? (
                                      <Loader2 className="h-3 w-3 animate-spin" />
                                    ) : (
                                      <PackageCheck className="h-3 w-3" />
                                    )}
                                    确认到院
                                  </button>
                                </>
                              ) : rx.external_delivery_status === "ARRIVED" ? (
                                <>
                                  <span
                                    className={cn(
                                      "inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-[11px] font-semibold",
                                      deliveryStyle.pillClass
                                    )}
                                  >
                                    ✓ {deliveryStyle.label}
                                  </span>
                                  <button
                                    type="button"
                                    disabled={isRowBusy}
                                    onClick={() =>
                                      handleToggleExternalDelivery(
                                        rx,
                                        "DELIVERING"
                                      )
                                    }
                                    title="退回至外购药配送中"
                                    className="inline-flex items-center gap-0.5 rounded px-1.5 py-0.5 text-[10px] font-medium text-slate-400 transition-colors hover:bg-slate-100 hover:text-slate-600 disabled:opacity-50 whitespace-nowrap"
                                  >
                                    <Undo2 className="h-2.5 w-2.5" />
                                    撤回
                                  </button>
                                </>
                              ) : (
                                <span
                                  className={cn(
                                    "inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-[11px] font-medium",
                                    deliveryStyle.pillClass
                                  )}
                                >
                                  {deliveryStyle.label}
                                </span>
                              )}
                            </div>
                          )}
                        </div>
                      </TableCell>

                      {/* Col 5: 预估 / 已耗时 (~12%) */}
                      <TableCell className="px-2.5 py-2.5 align-top xl:px-3.5">
                        <div className="space-y-1 text-xs">
                          <div className="flex items-center gap-1 whitespace-nowrap">
                            {rx.is_overdue && (
                              <span
                                title="已超出本环节预估等待阈值"
                                className="inline-flex shrink-0 items-center text-red-600"
                              >
                                <AlertTriangle className="h-3.5 w-3.5" />
                              </span>
                            )}
                            <span
                              className={cn(
                                "whitespace-nowrap",
                                rx.is_overdue
                                  ? "font-bold text-red-600"
                                  : "font-semibold text-slate-800"
                              )}
                            >
                              已耗时 {Math.round(rx.elapsed_mins)}m
                            </span>
                          </div>
                          {rx.predicted_total_wait_mins !== null ||
                          rx.predicted_wait_mins !== null ? (
                            <div className="flex flex-col gap-0.5 text-[11px]">
                              {rx.predicted_total_wait_mins !== null && (
                                <span className="font-semibold text-indigo-700 whitespace-nowrap">
                                  总预估 {Math.round(rx.predicted_total_wait_mins)}m
                                </span>
                              )}
                              {rx.predicted_wait_mins !== null && (
                                <span className="text-slate-500 whitespace-nowrap">
                                  本环节 {Math.round(rx.predicted_wait_mins)}m
                                </span>
                              )}
                            </div>
                          ) : (
                            <span className="block text-[11px] text-slate-400 whitespace-nowrap">
                              {rx.progress_id < 40 ? "报到后计算" : "已复核"}
                            </span>
                          )}
                          {rx.is_overdue && (
                            <span className="inline-block rounded bg-red-100 px-1.5 py-0.5 text-[10px] font-semibold text-red-700 whitespace-nowrap">
                              超时 {rx.overdue_ratio.toFixed(1)}x
                            </span>
                          )}
                        </div>
                      </TableCell>

                      {/* Col 6: 操作 (~16%) */}
                      <TableCell className="px-2.5 py-2.5 align-top xl:px-3.5">
                        <div className="flex flex-col items-stretch gap-1.5">
                          {isWaitingExternalOrPatient ? (
                            <Button
                              size="sm"
                              variant="outline"
                              disabled={!rx.can_advance || isRowBusy}
                              onClick={() => handleAdvance(rx)}
                              className="h-8 w-full border border-slate-300 bg-white px-2 text-xs text-slate-700 hover:bg-slate-50 whitespace-nowrap"
                            >
                              {isRowAdvancing && (
                                <Loader2 className="h-3.5 w-3.5 animate-spin" />
                              )}
                              确认已完成
                              {!isRowAdvancing && (
                                <ArrowRight className="h-3.5 w-3.5" />
                              )}
                            </Button>
                          ) : (
                            <Button
                              size="sm"
                              disabled={!rx.can_advance || isRowBusy}
                              onClick={() => handleAdvance(rx)}
                              className={cn(
                                "h-8 w-full px-2 text-xs whitespace-nowrap",
                                rx.can_advance &&
                                  "bg-blue-600 text-white hover:bg-blue-700"
                              )}
                            >
                              {isRowAdvancing && (
                                <Loader2 className="h-3.5 w-3.5 animate-spin" />
                              )}
                              {rx.next_progress_id === 80
                                ? "完成用药"
                                : "下一步"}
                              {!isRowAdvancing && (
                                <ArrowRight className="h-3.5 w-3.5" />
                              )}
                            </Button>
                          )}

                          <div className="flex flex-wrap items-center justify-end gap-1">
                            <Button
                              size="sm"
                              variant="outline"
                              disabled={!rx.can_undo || isRowBusy}
                              onClick={() => handleUndo(rx)}
                              className="h-7 px-2 text-[11px] whitespace-nowrap"
                            >
                              {isRowUndoing ? (
                                <Loader2 className="h-3 w-3 animate-spin" />
                              ) : (
                                <Undo2 className="h-3 w-3" />
                              )}
                              撤回
                            </Button>

                            <Button
                              size="sm"
                              variant="outline"
                              onClick={() => setQrTarget(rx)}
                              title="查看患者查询二维码"
                              className="h-7 px-2 text-[11px] whitespace-nowrap"
                            >
                              <QrCode className="h-3 w-3" />
                              二维码
                            </Button>

                            <Button
                              size="sm"
                              variant="ghost"
                              disabled={rx.is_completed || isRowBusy}
                              onClick={() => handleSimulateDelay(rx)}
                              title="演示工具：将该处方当前环节耗时增加 30 分钟"
                              className="h-7 px-1.5 text-[11px] text-amber-700 hover:bg-amber-50 hover:text-amber-800 whitespace-nowrap"
                            >
                              {isRowDelaying ? (
                                <Loader2 className="h-3 w-3 animate-spin" />
                              ) : (
                                <Clock className="h-3 w-3" />
                              )}
                              +30m
                            </Button>
                          </div>

                          {!rx.is_completed && (
                            <div className="min-w-0 text-right text-[11px]">
                              {isWaitingExternalOrPatient ? (
                                <span className="block truncate text-slate-400">
                                  当前无需医护操作
                                </span>
                              ) : (
                                nextStageTitle && (
                                  <span
                                    title={`下一环节：${nextStageTitle}`}
                                    className="block truncate text-slate-500"
                                  >
                                    下一环节：{nextStageTitle}
                                  </span>
                                )
                              )}
                            </div>
                          )}
                        </div>
                      </TableCell>
                    </TableRow>
                  );
                })}
              </TableBody>
            </Table>
          )}
        </Card>
      </div>

      {editTarget && (
        <EditPrescriptionModal
          key={editTarget.id}
          open={Boolean(editTarget)}
          onOpenChange={(open) => !open && setEditTarget(null)}
          prescription={editTarget}
          otherSameVisitVolumeMl={allPrescriptions
            .filter(
              (p) =>
                p.id !== editTarget.id &&
                p.patient_no === editTarget.patient_no &&
                p.medication_date === editTarget.medication_date &&
                p.progress_id < 80
            )
            .reduce((sum, p) => sum + (p.volume_ml ?? 0), 0)}
          simTime={simTime}
          onSuccess={(updated) => {
            setEditTarget(null);
            triggerRowFeedback(updated.id, "edit");
            pushToast(
              "edit",
              `✓ 处方 ${updated.prescription_no} 已更新（已同步刷新预估耗时与补液规则）`
            );
          }}
        />
      )}

      {qrTarget && (
        <PatientQrDialog
          open={Boolean(qrTarget)}
          onOpenChange={(open) => !open && setQrTarget(null)}
          patientNo={qrTarget.patient_no}
          patientName={qrTarget.patient_name}
          prescriptionNos={[qrTarget.prescription_no]}
          pathway={qrTarget.pathway}
          simTime={simTime}
        />
      )}
    </DoctorLayout>
  );
}
