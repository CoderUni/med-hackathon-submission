import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Link, useParams, useSearchParams } from "react-router-dom";
import {
  ArrowDown,
  BadgeCheck,
  Building2,
  ChevronLeft,
  Keyboard,
  RefreshCw,
  User,
} from "lucide-react";
import { SimTimeSelector } from "@/components/SimTimeSelector";
import { CheckinNoticeSheet } from "@/components/wechat/CheckinNoticeSheet";
import { HospitalInfoSheet } from "@/components/wechat/HospitalInfoSheet";
import { ProgressDetailSheet } from "@/components/wechat/ProgressDetailSheet";
import { WeChatBottomSheet } from "@/components/wechat/WeChatBottomSheet";
import { WeChatNotificationCard } from "@/components/wechat/WeChatNotificationCard";
import {
  useMarkPatientNotificationsRead,
  usePatientPrescriptions,
} from "@/hooks/usePrescriptions";
import { cn } from "@/lib/utils";
import { normalizeSimTimeParam } from "@/utils/checkinPolicy";

type ActiveSheet = "progress" | "checkin" | "hospital" | null;

function getShanghaiDateKey(date: Date): string {
  return new Intl.DateTimeFormat("en-CA", {
    timeZone: "Asia/Shanghai",
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
  }).format(date);
}

function formatWeChatTimestamp(iso: string, forceFullDate: boolean): string {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return "";

  const parts = new Intl.DateTimeFormat("zh-CN", {
    timeZone: "Asia/Shanghai",
    year: "numeric",
    month: "numeric",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
  }).formatToParts(date);

  const map: Record<string, string> = {};
  for (const part of parts) {
    map[part.type] = part.value;
  }
  const hhmm = `${map.hour ?? "00"}:${map.minute ?? "00"}`;
  const isToday = getShanghaiDateKey(date) === getShanghaiDateKey(new Date());

  if (!forceFullDate && isToday) {
    return hhmm;
  }
  return `${map.year}年${map.month}月${map.day}日 ${hhmm}`;
}

export function PatientStatusPage() {
  const { patientId = "" } = useParams();
  const [searchParams, setSearchParams] = useSearchParams();
  const simTime = normalizeSimTimeParam(searchParams.get("sim_time"));
  const simQuery = simTime ? `?sim_time=${encodeURIComponent(simTime)}` : "";

  const [openSheet, setOpenSheet] = useState<ActiveSheet>(null);
  const [selectedRxId, setSelectedRxId] = useState<number | null>(null);
  const [profileOpen, setProfileOpen] = useState(false);
  const [demoBarOpen, setDemoBarOpen] = useState(false);
  const [freshPushIds, setFreshPushIds] = useState<Record<number, boolean>>({});
  const [floatingPushNotice, setFloatingPushNotice] = useState<string | null>(
    null
  );

  const feedRef = useRef<HTMLDivElement | null>(null);
  const seenIdsRef = useRef<Set<number> | null>(null);
  const freshTimersRef = useRef<Record<number, number>>({});

  const { data, isLoading, isError, error } = usePatientPrescriptions(
    patientId,
    simTime
  );
  const { mutate: markNotificationsRead } = useMarkPatientNotificationsRead();

  const clearFreshTimers = useCallback(() => {
    Object.values(freshTimersRef.current).forEach((timerId) =>
      window.clearTimeout(timerId)
    );
    freshTimersRef.current = {};
  }, []);

  // Reset tracking cleanly when switching patients
  useEffect(() => {
    seenIdsRef.current = null;
    clearFreshTimers();
    setFreshPushIds({});
    setFloatingPushNotice(null);
    setProfileOpen(false);
    setOpenSheet(null);
    setSelectedRxId(null);
    return () => {
      clearFreshTimers();
    };
  }, [patientId, clearFreshTimers]);

  // Chronological order (oldest at top, newest at bottom) like authentic WeChat chat
  const chronologicalNotifications = useMemo(() => {
    const list = data?.notifications ?? [];
    return [...list].reverse();
  }, [data?.notifications]);

  // Identify latest pre-check-in card to show live ?sim_time= cutoff warning when needed
  const liveCutoffTarget = useMemo(() => {
    const elig = data?.checkin_eligibility;
    if (!data?.show_checkin_notice || !elig?.requires_reschedule) {
      return { id: null as number | null, tip: null as string | null };
    }
    const candidates = chronologicalNotifications.filter(
      (n) =>
        n.event_type === "ADVANCE" &&
        (n.to_progress_id === 20 || n.to_progress_id === 30)
    );
    const target = candidates[candidates.length - 1];
    if (!target) {
      return { id: null, tip: null };
    }
    const tip =
      elig.status === "OUTSIDE_HOURS"
        ? `本次预计补液约 ${elig.total_volume_ml}ml，当前（${elig.current_time}）非报到时段，建议下个工作日 07:50-12:10 报到（${elig.clinic_phone}）。`
        : `本次预计补液约 ${elig.total_volume_ml}ml，已超当前时段（${elig.current_time}）下午限额，建议改日 07:50-12:10 报到（${elig.clinic_phone}）。`;
    return { id: target.id, tip };
  }, [
    data?.show_checkin_notice,
    data?.checkin_eligibility,
    chronologicalNotifications,
  ]);

  const scrollFeedToBottom = useCallback((behavior: ScrollBehavior = "smooth") => {
    const el = feedRef.current;
    if (!el) return;
    el.scrollTo({ top: el.scrollHeight, behavior });
    setFloatingPushNotice(null);
  }, []);

  // Track initial load vs. live incoming push cards (3-second polling)
  useEffect(() => {
    if (!data || data.patient_no !== patientId.trim()) return;
    const incoming = data.notifications ?? [];

    if (seenIdsRef.current === null) {
      seenIdsRef.current = new Set(incoming.map((n) => n.id));
      window.requestAnimationFrame(() => {
        scrollFeedToBottom("auto");
      });
      return;
    }

    const newlyArrived = incoming
      .filter((n) => !seenIdsRef.current!.has(n.id))
      .reverse();

    if (newlyArrived.length === 0) return;

    const unreadNewIds: number[] = [];
    for (const notif of newlyArrived) {
      seenIdsRef.current.add(notif.id);
      if (!notif.is_read) {
        unreadNewIds.push(notif.id);
      }

      setFreshPushIds((prev) => ({ ...prev, [notif.id]: true }));
      if (freshTimersRef.current[notif.id]) {
        window.clearTimeout(freshTimersRef.current[notif.id]);
      }
      freshTimersRef.current[notif.id] = window.setTimeout(() => {
        setFreshPushIds((prev) => {
          const next = { ...prev };
          delete next[notif.id];
          return next;
        });
        delete freshTimersRef.current[notif.id];
      }, 2500);
    }

    const latest = newlyArrived[newlyArrived.length - 1];
    const el = feedRef.current;
    const isNearBottom =
      !el || el.scrollHeight - el.scrollTop - el.clientHeight < 160;

    if (isNearBottom) {
      window.requestAnimationFrame(() => {
        scrollFeedToBottom("smooth");
      });
    } else if (latest) {
      setFloatingPushNotice(`收到新推送：${latest.title}`);
    }

    if (
      typeof navigator !== "undefined" &&
      typeof navigator.vibrate === "function" &&
      navigator.userActivation?.hasBeenActive
    ) {
      try {
        navigator.vibrate(120);
      } catch {
        // Silent no-op when browser restricts vibration
      }
    }

    if (unreadNewIds.length > 0) {
      markNotificationsRead({
        patientNo: patientId.trim(),
        notificationIds: unreadNewIds,
      });
    }
  }, [data, patientId, scrollFeedToBottom, markNotificationsRead]);

  const handleSimTimeChange = (next: string | null) => {
    const updated = new URLSearchParams(searchParams);
    if (next) {
      updated.set("sim_time", next);
    } else {
      updated.delete("sim_time");
    }
    setSearchParams(updated, { replace: true });
  };

  const handleOpenProgressDetail = useCallback((prescriptionId?: number) => {
    if (typeof prescriptionId === "number") {
      setSelectedRxId(prescriptionId);
    }
    setProfileOpen(false);
    setOpenSheet("progress");
  }, []);

  const handleFeedScroll = () => {
    const el = feedRef.current;
    if (!el || !floatingPushNotice) return;
    if (el.scrollHeight - el.scrollTop - el.clientHeight < 80) {
      setFloatingPushNotice(null);
    }
  };

  const prescriptions = data?.prescriptions ?? [];
  const patientDisplayName = data?.patient_name || "就诊患者";

  return (
    <div className="min-h-dvh w-full bg-[#EDEDED] sm:bg-[#D9D9D9]/70">
      <div className="relative mx-auto flex h-dvh w-full max-w-md flex-col overflow-x-hidden bg-[#EDEDED] sm:border-x sm:border-black/10 sm:shadow-xl">
        {/* Authentic WeChat Official Account Top Navigation Bar */}
        <header className="sticky top-0 z-30 flex h-[48px] shrink-0 items-center justify-between border-b border-black/[0.06] bg-[#EDEDED] px-2">
          <Link
            to={`/patient${simQuery}`}
            aria-label="返回查询"
            className="inline-flex h-9 w-9 shrink-0 items-center justify-center rounded-md text-[#191919] transition-colors active:bg-black/5"
          >
            <ChevronLeft className="h-5 w-5" />
          </Link>

          <div className="flex min-w-0 flex-1 items-center justify-center gap-1 px-1">
            <h1 className="truncate text-[16px] font-medium text-[#191919]">
              中山大学附属第五医院
            </h1>
            <BadgeCheck
              aria-label="官方认证服务号"
              className="h-3.5 w-3.5 shrink-0 text-[#07C160]"
            />
          </div>

          <div className="relative shrink-0">
            <button
              type="button"
              aria-label="患者信息"
              onClick={() => setProfileOpen((prev) => !prev)}
              className="inline-flex h-9 w-9 items-center justify-center rounded-md text-[#191919] transition-colors active:bg-black/5"
            >
              <User className="h-[18px] w-[18px]" />
            </button>

            {profileOpen && (
              <>
                <div
                  className="fixed inset-0 z-30"
                  onClick={() => setProfileOpen(false)}
                />
                <div className="absolute right-1 top-10 z-40 w-56 rounded-xl border border-black/10 bg-white p-3.5 shadow-lg">
                  <div className="space-y-1.5 text-xs">
                    <p className="text-[11px] font-medium text-[#888888]">
                      当前绑定就诊人
                    </p>
                    <p className="text-sm font-semibold text-[#191919]">
                      {patientDisplayName}
                    </p>
                    <p className="font-mono text-xs text-[#555555]">
                      就诊号：{patientId}
                    </p>
                    <p className="text-[11px] text-[#888888]">
                      关联处方：{prescriptions.length} 份
                    </p>
                  </div>
                  <div className="mt-3 flex flex-col gap-1.5 border-t border-slate-100 pt-2.5">
                    <button
                      type="button"
                      onClick={() => handleOpenProgressDetail()}
                      className="w-full rounded-lg bg-[#07C160]/10 px-2.5 py-1.5 text-center text-xs font-semibold text-[#06AE56] hover:bg-[#07C160]/15"
                    >
                      查看实时输液进度
                    </button>
                    <Link
                      to={`/patient${simQuery}`}
                      onClick={() => setProfileOpen(false)}
                      className="w-full rounded-lg border border-slate-200 px-2.5 py-1.5 text-center text-xs font-medium text-slate-600 hover:bg-slate-50"
                    >
                      切换其他就诊人
                    </Link>
                  </div>
                </div>
              </>
            )}
          </div>
        </header>

        {/* Scrollable WeChat Push Notification Feed */}
        <main
          ref={feedRef}
          onScroll={handleFeedScroll}
          className="flex-1 overflow-y-auto overflow-x-hidden bg-[#EDEDED] px-3 py-4"
        >
          {isLoading && (
            <div className="flex flex-col items-center justify-center py-16 text-xs text-[#888888]">
              <RefreshCw className="mb-2 h-4 w-4 animate-spin text-[#888888]" />
              正在加载公众号服务通知...
            </div>
          )}

          {isError && (
            <div className="mb-3 rounded-[8px] border border-rose-200 bg-rose-50 px-3.5 py-2.5 text-xs text-rose-800">
              消息同步失败：{(error as Error)?.message || "请检查网络后重试"}
            </div>
          )}

          {!isLoading && data && prescriptions.length === 0 && (
            <div className="mx-auto mt-8 rounded-[8px] bg-white p-5 text-center shadow-[0_1px_2px_rgba(0,0,0,0.04)]">
              <p className="text-sm font-semibold text-[#191919]">
                未查询到就诊记录
              </p>
              <p className="mt-1.5 text-xs leading-relaxed text-[#888888]">
                未找到就诊号{" "}
                <span className="font-mono font-semibold text-[#191919]">
                  {patientId}
                </span>{" "}
                的日间化疗处方记录，请核对后重新查询。
              </p>
              <Link
                to={`/patient${simQuery}`}
                className="mt-4 inline-flex items-center justify-center rounded-md bg-[#07C160] px-4 py-2 text-xs font-medium text-white transition-colors hover:bg-[#06AD56]"
              >
                重新输入就诊号
              </Link>
            </div>
          )}

          {/* Friendly WeChat System Welcome Bubble when prescription exists but no push yet (e.g. stage 10) */}
          {!isLoading &&
            data &&
            prescriptions.length > 0 &&
            chronologicalNotifications.length === 0 && (
              <div className="space-y-4">
                <p className="text-center text-xs text-[#999999]">
                  {formatWeChatTimestamp(prescriptions[0].created_at, true)}
                </p>
                <div className="flex items-start gap-2.5">
                  <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-[6px] bg-sky-600 text-white shadow-sm">
                    <Building2 className="h-4 w-4" />
                  </div>
                  <div className="min-w-0 max-w-[82%] rounded-[8px] bg-white px-3.5 py-2.5 text-[14px] leading-relaxed text-[#191919] shadow-[0_1px_2px_rgba(0,0,0,0.04)]">
                    <p className="text-xs font-semibold text-sky-700">
                      中山大学附属第五医院日间化疗中心
                    </p>
                    <p className="mt-1 break-words">
                      欢迎关注，医生推送缴费与报到提醒后将实时显示于此，您也可点击下方「输液进度」查看实时状态。
                    </p>
                  </div>
                </div>
              </div>
            )}

          {/* Chronological WeChat Service Cards */}
          {chronologicalNotifications.length > 0 && (
            <div className="space-y-4">
              {chronologicalNotifications.map((notif, index) => {
                const prevNotif =
                  index > 0 ? chronologicalNotifications[index - 1] : null;
                const currMs = new Date(notif.created_at).getTime();
                const prevMs = prevNotif
                  ? new Date(prevNotif.created_at).getTime()
                  : 0;
                const showTimePill =
                  index === 0 ||
                  Number.isNaN(currMs) ||
                  Number.isNaN(prevMs) ||
                  currMs - prevMs > 5 * 60 * 1000;

                return (
                  <div key={notif.id} className="space-y-2.5">
                    {showTimePill && (
                      <p className="text-center text-xs text-[#999999]">
                        {formatWeChatTimestamp(notif.created_at, index === 0)}
                      </p>
                    )}
                    <WeChatNotificationCard
                      notification={notif}
                      isFreshPush={Boolean(freshPushIds[notif.id])}
                      liveVolumeTip={
                        liveCutoffTarget.id === notif.id
                          ? liveCutoffTarget.tip
                          : undefined
                      }
                      onViewDetail={(rxId) => handleOpenProgressDetail(rxId)}
                    />
                  </div>
                );
              })}
            </div>
          )}
        </main>

        {/* Floating New Push Pill when user is scrolled up */}
        {floatingPushNotice && (
          <div className="pointer-events-none absolute bottom-[64px] left-0 right-0 z-20 flex justify-center px-4">
            <button
              type="button"
              onClick={() => scrollFeedToBottom("smooth")}
              className="pointer-events-auto inline-flex items-center gap-1.5 rounded-full bg-[#07C160] px-3.5 py-1.5 text-xs font-medium text-white shadow-md transition-transform active:scale-95"
            >
              <span>{floatingPushNotice}</span>
              <ArrowDown className="h-3.5 w-3.5" />
            </button>
          </div>
        )}

        {/* Unobtrusive Demo Helper Bar (toggled by bottom-left keyboard icon) */}
        {demoBarOpen && (
          <div className="flex shrink-0 flex-wrap items-center justify-between gap-2 border-t border-[#E5E5E5] bg-[#F2F2F2] px-3 py-2 text-[11px] text-[#666666]">
            <div className="flex items-center gap-1.5">
              <span className="h-1.5 w-1.5 rounded-full bg-[#07C160]" />
              <span>演示时段切换</span>
            </div>
            <SimTimeSelector
              value={simTime}
              onChange={handleSimTimeChange}
              compact
            />
          </div>
        )}

        {/* Authentic WeChat Official Account Bottom 3-Tab Menu Bar */}
        <nav
          aria-label="公众号底部菜单"
          className="sticky bottom-0 z-30 flex h-[52px] shrink-0 select-none items-stretch border-t border-[#E5E5E5] bg-[#F7F7F7]"
        >
          <button
            type="button"
            aria-label="切换演示时段工具栏"
            title="演示时段切换"
            onClick={() => setDemoBarOpen((prev) => !prev)}
            className={cn(
              "relative flex w-[48px] shrink-0 items-center justify-center text-[#555555] transition-colors active:bg-[#EBEBEB]",
              demoBarOpen && "bg-[#EAEAEA] text-[#191919]"
            )}
          >
            <Keyboard className="h-[19px] w-[19px]" />
            {simTime && (
              <span
                aria-label="已启用模拟时段"
                className="absolute right-2.5 top-2.5 h-2 w-2 rounded-full bg-violet-600"
              />
            )}
          </button>

          <button
            type="button"
            onClick={() => handleOpenProgressDetail()}
            className={cn(
              "flex flex-1 items-center justify-center border-l border-[#E5E5E5] text-[14px] font-medium text-[#191919] transition-colors active:bg-[#EBEBEB]",
              openSheet === "progress" && "bg-[#EFEFEF] text-[#07C160]"
            )}
          >
            输液进度
          </button>

          <button
            type="button"
            onClick={() => {
              setProfileOpen(false);
              setOpenSheet("checkin");
            }}
            className={cn(
              "flex flex-1 items-center justify-center border-l border-[#E5E5E5] text-[14px] font-medium text-[#191919] transition-colors active:bg-[#EBEBEB]",
              openSheet === "checkin" && "bg-[#EFEFEF] text-[#07C160]"
            )}
          >
            报到须知
          </button>

          <button
            type="button"
            onClick={() => {
              setProfileOpen(false);
              setOpenSheet("hospital");
            }}
            className={cn(
              "flex flex-1 items-center justify-center border-l border-[#E5E5E5] text-[14px] font-medium text-[#191919] transition-colors active:bg-[#EBEBEB]",
              openSheet === "hospital" && "bg-[#EFEFEF] text-[#07C160]"
            )}
          >
            医院信息
          </button>
        </nav>
      </div>

      {/* Progressive Disclosure Bottom Sheets */}
      <WeChatBottomSheet
        open={openSheet === "progress"}
        title="输液进度详情"
        subtitle={`${patientDisplayName} · 就诊号 ${patientId}`}
        onClose={() => setOpenSheet(null)}
      >
        <ProgressDetailSheet
          prescriptions={prescriptions}
          selectedPrescriptionId={selectedRxId}
          onSelectPrescription={setSelectedRxId}
        />
      </WeChatBottomSheet>

      <WeChatBottomSheet
        open={openSheet === "checkin"}
        title="日间化疗报到须知"
        subtitle="报到时段与下午补液总量限额指引"
        onClose={() => setOpenSheet(null)}
      >
        <CheckinNoticeSheet
          eligibility={data?.checkin_eligibility}
          simTime={simTime}
        />
      </WeChatBottomSheet>

      <WeChatBottomSheet
        open={openSheet === "hospital"}
        title="医院与科室信息"
        subtitle="中山大学附属第五医院 · 日间化疗中心"
        onClose={() => setOpenSheet(null)}
      >
        <HospitalInfoSheet
          simQuery={simQuery}
          onClose={() => setOpenSheet(null)}
        />
      </WeChatBottomSheet>
    </div>
  );
}
