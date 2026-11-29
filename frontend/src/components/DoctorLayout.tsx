import type { ReactNode } from "react";
import { NavLink, Link, useSearchParams } from "react-router-dom";
import {
  Activity,
  BellRing,
  ClipboardList,
  FilePlus2,
  Smartphone,
  ShieldCheck,
} from "lucide-react";
import { cn } from "@/lib/utils";
import { useHealth, useNotifications } from "@/hooks/usePrescriptions";
import { normalizeSimTimeParam } from "@/utils/checkinPolicy";

interface DoctorLayoutProps {
  children: ReactNode;
}

export function DoctorLayout({ children }: DoctorLayoutProps) {
  const [searchParams] = useSearchParams();
  const simTime = normalizeSimTimeParam(searchParams.get("sim_time"));
  const simQuery = simTime ? `?sim_time=${encodeURIComponent(simTime)}` : "";
  const { data: notifData } = useNotifications(1.5);
  const { data: healthData, isError: healthError } = useHealth();

  const alertCount = notifData?.unacknowledged_count ?? 0;
  const totalOverdue = notifData?.total_count ?? 0;

  const navItems = [
    {
      to: "/doctor/dashboard",
      label: "处方全流程看板",
      icon: ClipboardList,
    },
    {
      to: "/doctor/prescribe",
      label: "开具化疗处方",
      icon: FilePlus2,
    },
    {
      to: "/doctor/notifications",
      label: "智能超时预警",
      icon: BellRing,
      badge:
        alertCount > 0
          ? String(alertCount)
          : totalOverdue > 0
          ? `✓ ${totalOverdue}`
          : undefined,
      badgeTitle:
        alertCount > 0
          ? `${alertCount} 条待处理超时预警（共 ${totalOverdue} 条超时）`
          : totalOverdue > 0
          ? `全部 ${totalOverdue} 条超时预警已确认处理`
          : undefined,
      unacknowledged: alertCount > 0,
    },
  ];

  return (
    <div className="min-h-screen bg-slate-50 lg:flex">
      <aside className="border-b border-slate-200 bg-white lg:flex lg:w-52 xl:w-60 lg:shrink-0 lg:flex-col lg:border-b-0 lg:border-r">
        <div className="flex items-center gap-2.5 border-b border-slate-100 px-4 py-4 xl:px-5">
          <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg bg-primary text-white shadow-sm">
            <Activity className="h-5 w-5" />
          </div>
          <div className="min-w-0">
            <p className="truncate text-sm font-bold text-slate-900">日间化疗输液调配</p>
            <p className="truncate text-xs text-slate-500">全流程管理与智能预警</p>
          </div>
        </div>

        <nav className="flex gap-1 overflow-x-auto p-3 lg:flex-1 lg:flex-col lg:gap-1.5">
          {navItems.map((item) => {
            const Icon = item.icon;
            return (
              <NavLink
                key={item.to}
                to={`${item.to}${simQuery}`}
                className={({ isActive }) =>
                  cn(
                    "flex items-center justify-between gap-2 whitespace-nowrap rounded-lg px-3 py-2.5 text-sm font-medium transition-colors",
                    isActive
                      ? "bg-primary/10 text-primary"
                      : "text-slate-600 hover:bg-slate-100 hover:text-slate-900"
                  )
                }
              >
                <span className="flex items-center gap-2.5">
                  <Icon className="h-4 w-4 shrink-0" />
                  {item.label}
                </span>
                {item.badge !== undefined && (
                  <span
                    title={item.badgeTitle}
                    className={cn(
                      "inline-flex min-w-[1.35rem] items-center justify-center rounded-full px-1.5 py-0.5 text-xs font-semibold",
                      item.unacknowledged
                        ? "bg-red-600 text-white"
                        : "bg-emerald-100 text-emerald-800"
                    )}
                  >
                    {item.badge}
                  </span>
                )}
              </NavLink>
            );
          })}

          <div className="hidden lg:mt-4 lg:block lg:border-t lg:border-slate-100 lg:pt-4">
            <Link
              to={`/patient${simQuery}`}
              className="flex items-center gap-2.5 rounded-lg px-3 py-2 text-sm font-medium text-slate-600 hover:bg-slate-100 hover:text-slate-900"
            >
              <Smartphone className="h-4 w-4 shrink-0 text-sky-600" />
              患者扫码查询端
            </Link>
          </div>
        </nav>

        <div className="hidden border-t border-slate-100 p-4 text-xs text-slate-500 lg:block">
          <div className="flex items-center gap-1.5 font-medium text-slate-700">
            <ShieldCheck className="h-3.5 w-3.5 text-emerald-600" />
            <span>
              系统状态：
              {healthError ? "连接异常" : healthData?.status === "ok" ? "在线 (3s 实时同步)" : "连接中..."}
            </span>
          </div>
          {healthData?.predictor && (
            <p className="mt-1 text-[11px] text-slate-400">
              预测引擎：XGBoost{" "}
              {healthData.predictor.model_source === "xgboost" ||
              healthData.predictor.stages?.checkin_to_verify === "xgboost"
                ? `已加载 ${healthData.predictor.models_loaded?.length ?? 3} 模型`
                : "规则回退模式"}
            </p>
          )}
        </div>
      </aside>

      <main className="min-w-0 flex-1 p-4 sm:p-5 lg:p-6 xl:p-8">
        <div className="mx-auto w-full max-w-[1600px]">{children}</div>
      </main>
    </div>
  );
}
