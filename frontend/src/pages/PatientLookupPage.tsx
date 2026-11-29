import { useState, type FormEvent } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { Activity, ArrowRight, QrCode, Search, Stethoscope } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input, Label } from "@/components/ui/input";
import { normalizeSimTimeParam } from "@/utils/checkinPolicy";

const SAMPLE_PATIENTS = [
  {
    patientNo: "0103598205",
    label: "李秀英 (0103598205)",
    desc: "公众号已推报到通知 · 含院外药房指引与 AI 预估",
  },
  {
    patientNo: "0103598509",
    label: "刘桂兰 (0103598509)",
    desc: "改日输液 · 自备药已备妥（免等送药预估）",
  },
  {
    patientNo: "0103598777",
    label: "赵敏 (0103598777)",
    desc: "待报到 750ml · 下午限额择期提醒演示",
  },
  {
    patientNo: "0103598422",
    label: "陈明华 (0103598422)",
    desc: "已推「药品配送通知」· 静配复核送达",
  },
  {
    patientNo: "0103598318",
    label: "王芳 (0103598318)",
    desc: "调配中（静默无打扰 · 点详情看剩余 ETA）",
  },
];

export function PatientLookupPage() {
  const [patientNo, setPatientNo] = useState("");
  const [searchParams] = useSearchParams();
  const navigate = useNavigate();

  const simTime = normalizeSimTimeParam(searchParams.get("sim_time"));
  const simQuery = simTime ? `?sim_time=${encodeURIComponent(simTime)}` : "";

  const handleSubmit = (e: FormEvent) => {
    e.preventDefault();
    const trimmed = patientNo.trim();
    if (!trimmed) return;
    navigate(`/patient/${encodeURIComponent(trimmed)}${simQuery}`);
  };

  return (
    <div className="min-h-screen bg-gradient-to-b from-sky-50 via-slate-50 to-white px-4 py-10">
      <div className="mx-auto max-w-md space-y-6">
        <div className="text-center">
          <div className="mx-auto mb-3 flex h-12 w-12 items-center justify-center rounded-2xl bg-primary text-white shadow-md">
            <Activity className="h-6 w-6" />
          </div>
          <h1 className="text-xl font-bold text-slate-900">
            中山大学附属第五医院 · 公众号通知
          </h1>
          <p className="mt-1 text-sm text-slate-500">
            输入就诊号或扫码进入微信公众号模拟推送界面，实时查收输液进度提醒
          </p>
        </div>

        <Card className="shadow-md">
          <CardHeader>
            <CardTitle className="flex items-center gap-2 text-base">
              <QrCode className="h-4 w-4 text-primary" />
              病人号查询
            </CardTitle>
          </CardHeader>
          <CardContent>
            <form onSubmit={handleSubmit} className="space-y-4">
              <div className="space-y-2">
                <Label htmlFor="patient-no-input">病人号</Label>
                <div className="relative">
                  <Search className="pointer-events-none absolute left-3 top-2.5 h-4 w-4 text-slate-400" />
                  <Input
                    id="patient-no-input"
                    value={patientNo}
                    onChange={(e) => setPatientNo(e.target.value)}
                    placeholder="例如：0103598205"
                    className="h-11 pl-9 text-base"
                  />
                </div>
              </div>
              <Button
                type="submit"
                size="lg"
                className="w-full"
                disabled={!patientNo.trim()}
              >
                查询我的输液状态
                <ArrowRight className="h-4 w-4" />
              </Button>
            </form>

            <div className="mt-6 border-t border-slate-100 pt-4">
              <p className="mb-2.5 text-xs font-medium text-slate-500">
                演示快捷入口（点击体验不同患者场景）：
              </p>
              <div className="space-y-2">
                {SAMPLE_PATIENTS.map((sample) => (
                  <button
                    key={sample.patientNo}
                    type="button"
                    onClick={() =>
                      navigate(
                        `/patient/${encodeURIComponent(
                          sample.patientNo
                        )}${simQuery}`
                      )
                    }
                    className="flex w-full items-center justify-between gap-2 rounded-lg border border-slate-200 bg-slate-50 px-3 py-2 text-left text-sm transition-colors hover:border-primary/40 hover:bg-sky-50"
                  >
                    <span className="shrink-0 font-medium text-slate-800">
                      {sample.label}
                    </span>
                    <span className="truncate text-xs text-slate-500">
                      {sample.desc}
                    </span>
                  </button>
                ))}
              </div>
            </div>
          </CardContent>
        </Card>

        <div className="text-center">
          <Link
            to={`/doctor/dashboard${simQuery}`}
            className="inline-flex items-center gap-1.5 text-xs font-medium text-slate-500 hover:text-primary"
          >
            <Stethoscope className="h-3.5 w-3.5" />
            医护人员工作台入口
          </Link>
        </div>
      </div>
    </div>
  );
}
