import { useEffect, useRef, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import {
  AlertTriangle,
  ArrowUpRight,
  BellRing,
  CheckCircle2,
  ClipboardCheck,
  Info,
  X,
} from "lucide-react";
import { DoctorLayout } from "@/components/DoctorLayout";
import { Alert } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Label, Textarea } from "@/components/ui/input";
import { getPathwayStyle, getStageStyle } from "@/constants/stageStyles";
import {
  useAcknowledgeNotification,
  useNotifications,
} from "@/hooks/usePrescriptions";
import type { Prescription } from "@/types/prescription";
import { normalizeSimTimeParam } from "@/utils/checkinPolicy";

const MULTIPLIERS = [1.0, 1.2, 1.5, 2.0];
const QUICK_NOTES = [
  "PIVAS 洁净舱高峰排队调配中",
  "外购药冷链配送在途延迟",
  "需双人复核高危化疗用药剂量",
  "患者临时调整输液床位",
];

export function DoctorNotificationsPage() {
  const [searchParams] = useSearchParams();
  const simTime = normalizeSimTimeParam(searchParams.get("sim_time"));
  const [multiplier, setMultiplier] = useState<number>(1.5);
  const [selectedRx, setSelectedRx] = useState<Prescription | null>(null);
  const [noteInput, setNoteInput] = useState("");
  const [toastMessage, setToastMessage] = useState<string | null>(null);
  const toastTimerRef = useRef<number | null>(null);

  useEffect(() => {
    return () => {
      if (toastTimerRef.current !== null) {
        window.clearTimeout(toastTimerRef.current);
      }
    };
  }, []);

  const showToast = (msg: string) => {
    if (toastTimerRef.current !== null) {
      window.clearTimeout(toastTimerRef.current);
    }
    setToastMessage(msg);
    toastTimerRef.current = window.setTimeout(() => {
      setToastMessage(null);
      toastTimerRef.current = null;
    }, 3500);
  };

  const { data, isLoading, isError, error, dataUpdatedAt, refetch } = useNotifications(multiplier);
  const ackMutation = useAcknowledgeNotification();

  const notifications = data?.notifications ?? [];

  const handleOpenAck = (rx: Prescription) => {
    ackMutation.reset();
    setSelectedRx(rx);
    setNoteInput(rx.exception_note ?? "");
  };

  const handleConfirmAck = () => {
    if (!selectedRx) return;
    const targetNo = selectedRx.prescription_no;
    ackMutation.mutate({
      id: selectedRx.id,
      exceptionNote: noteInput.trim(),
    }, {
      onSuccess: () => {
        setSelectedRx(null);
        setNoteInput("");
        showToast(`✓ 已确认处理（${targetNo}）并向患者推送延迟说明`);
      },
    });
  };

  return (
    <DoctorLayout>
      {toastMessage && (
        <div
          aria-live="polite"
          className="pointer-events-none fixed right-5 top-5 z-50 flex max-w-md flex-col gap-2"
        >
          <div className="pointer-events-auto flex items-center gap-2.5 rounded-lg border border-emerald-300 bg-emerald-50/95 px-4 py-3 text-sm font-medium text-emerald-900 shadow-lg backdrop-blur">
            <CheckCircle2 className="h-4 w-4 shrink-0 text-emerald-600" />
            <span className="leading-snug">{toastMessage}</span>
            <button
              type="button"
              aria-label="关闭通知"
              onClick={() => setToastMessage(null)}
              className="ml-1 rounded p-0.5 opacity-60 hover:opacity-100"
            >
              <X className="h-3.5 w-3.5" />
            </button>
          </div>
        </div>
      )}
      <div className="space-y-6">
        <div className="flex flex-wrap items-center justify-between gap-4">
          <div>
            <h1 className="flex items-center gap-2 text-2xl font-bold text-slate-900">
              <BellRing className="h-6 w-6 text-red-600" />
              智能超时预警中心
            </h1>
            <p className="mt-1 text-sm text-slate-500">
              动态监测当前停留时间超过 XGBoost 预估等待时间 k 倍的滞留处方，并按严重程度优先级排序
            </p>
          </div>

          <div className="flex items-center gap-2 rounded-xl border border-slate-200 bg-white p-1.5 shadow-sm">
            <span className="px-2 text-xs font-medium text-slate-500">
              预警阈值倍率 k：
            </span>
            {MULTIPLIERS.map((k) => (
              <button
                key={k}
                type="button"
                onClick={() => setMultiplier(k)}
                className={`rounded-lg px-3 py-1.5 text-xs font-semibold transition-colors ${
                  multiplier === k
                    ? "bg-primary text-white shadow-sm"
                    : "text-slate-600 hover:bg-slate-100"
                }`}
              >
                {k.toFixed(1)}x
              </button>
            ))}
          </div>
        </div>

        <div className="grid gap-4 sm:grid-cols-3">
          <Card>
            <CardContent className="p-4">
              <p className="text-xs text-slate-500">当前超时处方总数</p>
              <p className="mt-1 text-2xl font-bold text-red-600">
                {data?.total_count ?? (isError ? "—" : 0)}
              </p>
            </CardContent>
          </Card>
          <Card>
            <CardContent className="p-4">
              <p className="text-xs text-slate-500">待核查确认（未处理）</p>
              <p className="mt-1 text-2xl font-bold text-amber-600">
                {data?.unacknowledged_count ?? (isError ? "—" : 0)}
              </p>
            </CardContent>
          </Card>
          <Card>
            <CardContent className="p-4">
              <p className="text-xs text-slate-500">判定规则</p>
              <p className="mt-1 text-sm font-semibold text-slate-800">
                已耗时 &gt; 预估时间 × {multiplier.toFixed(1)}
              </p>
            </CardContent>
          </Card>
        </div>

        {isError && (
          <Alert variant="danger">
            <p>获取预警失败：{error.message}</p>
            <p className="mt-1 text-xs">
              {data
                ? `当前显示旧数据，上次成功更新：${new Date(dataUpdatedAt).toLocaleTimeString("zh-CN")}`
                : "暂时无法确认是否存在超时处方，请检查网络后重试。"}
            </p>
            <Button className="mt-2" size="sm" variant="outline" onClick={() => void refetch()}>
              重试
            </Button>
          </Alert>
        )}

        {isLoading ? (
          <Card>
            <CardContent className="py-12 text-center text-sm text-slate-500">
              正在扫描实时超时处方...
            </CardContent>
          </Card>
        ) : isError && notifications.length === 0 ? null : notifications.length === 0 ? (
          <Card>
            <CardContent className="py-12 text-center space-y-2">
              <CheckCircle2 className="mx-auto h-10 w-10 text-emerald-500" />
              <p className="text-base font-semibold text-slate-800">
                当前阈值 ({multiplier.toFixed(1)}x) 下暂无超时滞留处方
              </p>
              <p className="text-sm text-slate-500">
                您可以在「处方全流程看板」中点击「模拟超时 +30m」测试即时预警效果
              </p>
            </CardContent>
          </Card>
        ) : (
          <div className="space-y-4">
            {notifications.map((rx, index) => (
              <Card
                key={rx.id}
                className={
                  rx.alert_acknowledged
                    ? "border-slate-200 bg-white"
                    : "border-red-300 bg-red-50/40 shadow-sm"
                }
              >
                <CardHeader className="pb-3">
                  <div className="flex flex-wrap items-center justify-between gap-3">
                    <div className="flex flex-wrap items-center gap-2.5">
                      <span className="inline-flex h-6 w-6 items-center justify-center rounded-full bg-red-600 text-xs font-bold text-white">
                        {index + 1}
                      </span>
                      <CardTitle className="font-mono text-base">
                        {rx.prescription_no}
                      </CardTitle>
                      <Badge className={getPathwayStyle(rx.pathway).badgeClass}>
                        {getPathwayStyle(rx.pathway).label}
                      </Badge>
                      <Badge variant="danger">
                        <AlertTriangle className="h-3 w-3" />
                        超时倍率 {rx.overdue_ratio.toFixed(2)}x
                      </Badge>
                      {rx.alert_acknowledged ? (
                        <Badge variant="success">已确认处理</Badge>
                      ) : (
                        <Badge variant="warning">待处理</Badge>
                      )}
                    </div>

                    <div className="text-xs text-slate-600">
                      病人号：
                      <span className="font-mono font-semibold text-slate-900">
                        {rx.patient_no}
                      </span>
                      {rx.patient_name ? ` (${rx.patient_name})` : ""}
                    </div>
                  </div>
                </CardHeader>

                <CardContent className="flex flex-wrap items-center justify-between gap-4">
                  <div className="space-y-1.5 text-sm">
                    <div className="flex flex-wrap items-center gap-3 text-slate-700">
                      <span>
                        滞留环节：
                        <strong className="text-slate-900">
                          {getStageStyle(rx.progress_id, rx.stage_name).title}
                        </strong>
                      </span>
                      <span className="text-slate-300">|</span>
                      <span>
                        当前耗时：
                        <strong className="text-red-600">
                          {Math.round(rx.elapsed_mins)} 分钟
                        </strong>
                      </span>
                      <span className="text-slate-300">|</span>
                      <span>
                        阈值上限：
                        <strong className="text-slate-900">
                          {rx.threshold_mins ?? "—"} 分钟
                        </strong>
                        （预估 {rx.predicted_wait_mins ?? "—"} ×{" "}
                        {multiplier.toFixed(1)}）
                      </span>
                    </div>

                    {rx.exception_note && (
                      <p className="rounded-md border border-slate-200 bg-white px-2.5 py-1.5 text-xs text-slate-700">
                        <span className="font-semibold">异常原因记录：</span>
                        {rx.exception_note}
                      </p>
                    )}
                  </div>

                  <div className="flex items-center gap-2">
                    <Button
                      size="sm"
                      variant={rx.alert_acknowledged ? "outline" : "default"}
                      onClick={() => handleOpenAck(rx)}
                    >
                      <ClipboardCheck className="h-4 w-4" />
                      填写异常原因并确认处理
                    </Button>
                    <Link
                      to={`/doctor/dashboard?q=${encodeURIComponent(
                        rx.prescription_no
                      )}${
                        simTime ? `&sim_time=${encodeURIComponent(simTime)}` : ""
                      }`}
                      className="inline-flex h-8 items-center gap-1 rounded-md border border-slate-200 bg-white px-3 text-xs font-medium text-slate-700 shadow-sm hover:bg-slate-50"
                    >
                      前往看板处理
                      <ArrowUpRight className="h-3.5 w-3.5" />
                    </Link>
                  </div>
                </CardContent>
              </Card>
            ))}
          </div>
        )}
      </div>

      <Dialog
        open={Boolean(selectedRx)}
        onOpenChange={(open) => !open && setSelectedRx(null)}
      >
        <DialogContent>
          <DialogHeader>
            <DialogTitle>记录异常原因并确认处理</DialogTitle>
            <DialogDescription>
              处方号 {selectedRx?.prescription_no} · 病人号{" "}
              {selectedRx?.patient_no}
            </DialogDescription>
          </DialogHeader>

          <div className="mt-4 space-y-4">
            <div className="space-y-2">
              <p className="text-sm font-medium text-slate-700">
                常见临床原因快捷选择
              </p>
              <div className="flex flex-wrap gap-1.5">
                {QUICK_NOTES.map((text) => (
                  <button
                    key={text}
                    type="button"
                    onClick={() => setNoteInput(text)}
                    className="rounded-full border border-slate-200 bg-slate-50 px-2.5 py-1 text-xs text-slate-700 hover:border-primary/40 hover:bg-sky-50"
                  >
                    {text}
                  </button>
                ))}
              </div>
            </div>

            <div className="space-y-2">
              <Label htmlFor="exception-note">异常原因备注</Label>
              <Textarea
                id="exception-note"
                value={noteInput}
                onChange={(e) => setNoteInput(e.target.value)}
                placeholder="请输入超时滞留原因或协调处理措施..."
              />
              <p className="flex items-center gap-1.5 text-xs text-slate-500">
                <Info className="h-3.5 w-3.5 shrink-0 text-amber-600" />
                填写原因并确认后，系统将自动向患者推送延迟说明通知
              </p>
            </div>

            {ackMutation.isError && (
              <Alert variant="danger">保存失败：{ackMutation.error.message}，请重试。</Alert>
            )}

            <div className="flex justify-end gap-2">
              <Button
                type="button"
                variant="outline"
                onClick={() => setSelectedRx(null)}
              >
                取消
              </Button>
              <Button
                type="button"
                disabled={ackMutation.isPending}
                onClick={handleConfirmAck}
              >
                {ackMutation.isPending ? "正在保存..." : "确认已处理"}
              </Button>
            </div>
          </div>
        </DialogContent>
      </Dialog>
    </DoctorLayout>
  );
}
