import { Link } from "react-router-dom";
import {
  Building2,
  Clock,
  Info,
  Phone,
  Stethoscope,
  UserRoundSearch,
} from "lucide-react";
import { CLINIC_PHONE } from "@/utils/checkinPolicy";

interface HospitalInfoSheetProps {
  simQuery: string;
  onClose: () => void;
}

export function HospitalInfoSheet({
  simQuery,
  onClose,
}: HospitalInfoSheetProps) {
  return (
    <div className="space-y-4 pb-2">
      <div className="rounded-xl border border-slate-200 bg-slate-50/70 p-3.5 space-y-2">
        <div className="flex items-center gap-2 text-sm font-semibold text-slate-900">
          <Building2 className="h-4 w-4 text-sky-600 shrink-0" />
          中山大学附属第五医院 · 日间化疗中心
        </div>
        <p className="text-xs leading-relaxed text-slate-600">
          本服务号为日间化疗输液调配全流程状态推送窗口，自动同步门诊待缴费、缴费成功、报到打签 AI
          等待预估及成品药品配送等关键节点通知。
        </p>
        <div className="flex items-center gap-1.5 text-xs text-slate-600 pt-1">
          <Clock className="h-3.5 w-3.5 text-slate-400 shrink-0" />
          <span>工作日 07:50–12:10、14:00–16:20</span>
        </div>
      </div>

      <div className="rounded-xl border border-amber-200/80 bg-amber-50/70 p-3.5 space-y-1.5">
        <p className="flex items-center gap-1.5 text-xs font-semibold text-amber-900">
          <Info className="h-3.5 w-3.5 text-amber-600 shrink-0" />
          院外药房服务台指引
        </p>
        <p className="text-xs leading-relaxed text-amber-900/90">
          如您的处方包含院外自备药，缴费后院外药房将同步启动冷链/专人配送至静配中心检收。取药、结算或配送相关事宜请前往院外药房服务台咨询。
        </p>
      </div>

      <a
        href={`tel:${CLINIC_PHONE}`}
        className="flex w-full items-center justify-center gap-2 rounded-xl border border-slate-200 bg-white px-4 py-2.5 text-sm font-semibold text-slate-800 shadow-sm transition-colors hover:bg-slate-50"
      >
        <Phone className="h-4 w-4 text-[#07C160]" />
        咨询电话：{CLINIC_PHONE}
      </a>

      <div className="grid grid-cols-2 gap-2 pt-1">
        <Link
          to={`/patient${simQuery}`}
          onClick={onClose}
          className="inline-flex items-center justify-center gap-1.5 rounded-xl border border-slate-200 bg-slate-50 px-3 py-2.5 text-xs font-semibold text-slate-700 transition-colors hover:bg-slate-100"
        >
          <UserRoundSearch className="h-3.5 w-3.5" />
          切换就诊患者
        </Link>
        <Link
          to={`/doctor/dashboard${simQuery}`}
          onClick={onClose}
          className="inline-flex items-center justify-center gap-1.5 rounded-xl border border-slate-200 bg-slate-50 px-3 py-2.5 text-xs font-semibold text-slate-700 transition-colors hover:bg-slate-100"
        >
          <Stethoscope className="h-3.5 w-3.5" />
          医护工作台
        </Link>
      </div>
    </div>
  );
}
