import { useState } from "react";
import { QRCodeSVG } from "qrcode.react";
import { Check, Copy, ExternalLink, QrCode } from "lucide-react";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";

import type { Pathway } from "@/types/prescription";
import { buildPatientUrl } from "@/utils/url";

interface PatientQrDialogProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  patientNo: string;
  patientName?: string | null;
  prescriptionNos?: string[];
  pathway?: Pathway;
  simTime?: string | null;
}

export function PatientQrDialog({
  open,
  onOpenChange,
  patientNo,
  patientName,
  prescriptionNos,
  pathway,
  simTime,
}: PatientQrDialogProps) {
  const [copied, setCopied] = useState(false);
  const { path: patientPath, url: patientUrl } = buildPatientUrl(
    patientNo,
    simTime
  );

  const handleCopy = async () => {
    try {
      await navigator.clipboard.writeText(patientUrl);
      setCopied(true);
      setTimeout(() => setCopied(false), 1800);
    } catch {
      // Clipboard API may be unavailable in insecure non-localhost origins
    }
  };

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-w-md">
        <DialogHeader>
          <DialogTitle className="flex items-center gap-2 text-slate-900">
            <QrCode className="h-5 w-5 text-primary" />
            患者输液进度查询二维码
          </DialogTitle>
          <DialogDescription>
            患者微信或手机浏览器扫码即可实时查看名下所有处方进度与取药指引
          </DialogDescription>
        </DialogHeader>

        <div className="mt-4 flex flex-col items-center gap-4">
          {pathway === "BOTH" && (
            <div className="w-full rounded-lg border border-violet-200 bg-violet-50 px-3.5 py-2.5 text-xs text-violet-900">
              已生成 <span className="font-semibold">院内+外购</span> 统一处方，患者扫码即可在单张进度卡中同步追踪院内调配与院外自备药购药全流程。
            </div>
          )}

          <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
            <QRCodeSVG value={patientUrl} size={196} level="M" includeMargin />
          </div>

          <div className="w-full rounded-lg bg-slate-50 p-3 text-sm">
            <div className="flex items-center justify-between text-slate-600">
              <span>病人号</span>
              <span className="font-mono font-semibold text-slate-900">
                {patientNo}
                {patientName ? ` (${patientName})` : ""}
              </span>
            </div>
            {prescriptionNos && prescriptionNos.length > 0 && (
              <div className="mt-2 flex items-start justify-between gap-2 text-slate-600">
                <span className="shrink-0">处方号</span>
                <span className="text-right font-mono text-xs text-slate-800">
                  {prescriptionNos.join("、")}
                </span>
              </div>
            )}
            <div className="mt-2 break-all rounded border border-slate-200 bg-white px-2.5 py-1.5 font-mono text-xs text-slate-600">
              {patientUrl}
            </div>
          </div>

          <div className="flex w-full gap-2">
            <Button
              type="button"
              variant="outline"
              className="flex-1"
              onClick={handleCopy}
            >
              {copied ? (
                <>
                  <Check className="h-4 w-4 text-emerald-600" />
                  已复制链接
                </>
              ) : (
                <>
                  <Copy className="h-4 w-4" />
                  复制患者端链接
                </>
              )}
            </Button>
            <a
              href={patientPath}
              target="_blank"
              rel="noopener noreferrer"
              className="inline-flex flex-1 items-center justify-center gap-1.5 rounded-md bg-primary px-4 py-2 text-sm font-medium text-primary-foreground shadow-sm hover:bg-primary/90"
            >
              <ExternalLink className="h-4 w-4" />
              新窗口打开患者页
            </a>
          </div>
        </div>
      </DialogContent>
    </Dialog>
  );
}
