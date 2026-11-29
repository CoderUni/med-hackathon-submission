import { useMemo, useState, type FormEvent } from "react";
import { useSearchParams } from "react-router-dom";
import {
  AlertTriangle,
  CalendarClock,
  CheckCircle2,
  Droplets,
  Layers,
  Plus,
  Sparkles,
  Trash2,
} from "lucide-react";
import {
  AutocompleteInput,
  type AutocompleteOption,
} from "@/components/AutocompleteInput";
import { DoctorLayout } from "@/components/DoctorLayout";
import { PatientQrDialog } from "@/components/PatientQrDialog";
import { SimTimeSelector } from "@/components/SimTimeSelector";
import { Alert } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { Input, Label } from "@/components/ui/input";
import { getPathwayStyle } from "@/constants/stageStyles";
import {
  useCreatePrescription,
  useDrugCatalog,
} from "@/hooks/usePrescriptions";
import { cn } from "@/lib/utils";
import type {
  CreatePrescriptionItemInput,
  CreatePrescriptionResponse,
  Pathway,
} from "@/types/prescription";
import {
  computePrescriptionVolumeMl,
  evaluateCheckinEligibilityLocal,
  getNextWeekdayShanghai,
  normalizeSimTimeParam,
} from "@/utils/checkinPolicy";
import {
  aggregateDrugCatalog,
  buildDrugOptions,
  buildSpecOptions,
  classifyDrugRow,
  normalizeSearchText,
  type ClassificationStatus,
} from "@/utils/drugCatalog";

interface DraftItem extends CreatePrescriptionItemInput {
  key: string;
  classificationStatus: ClassificationStatus;
}

const DUMMY_NAMES = ["赵敏", "周伟", "孙丽华", "吴志强", "郑晓燕", "林海峰"];

export function DoctorPrescribePage() {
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

  const todayStr = new Intl.DateTimeFormat("sv-SE", {
    timeZone: "Asia/Shanghai",
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
  }).format(new Date());
  const nextWeekdayStr = getNextWeekdayShanghai();

  const [patientNo, setPatientNo] = useState("");
  const [patientName, setPatientName] = useState("");
  const [idCard, setIdCard] = useState("");
  const [medicationDate, setMedicationDate] = useState(todayStr);
  const [isRescheduled, setIsRescheduled] = useState(false);
  const [items, setItems] = useState<DraftItem[]>([
    {
      key: "init-1",
      drug_name: "",
      specification: "",
      is_external: false,
      classificationStatus: "idle",
    },
  ]);

  const [createdResult, setCreatedResult] =
    useState<CreatePrescriptionResponse | null>(null);
  const [qrOpen, setQrOpen] = useState(false);

  const createMutation = useCreatePrescription();
  const { data: drugCatalog } = useDrugCatalog();

  const { aggregatedDrugs, drugsByNormalizedName } = useMemo(
    () => aggregateDrugCatalog(drugCatalog?.entries),
    [drugCatalog]
  );

  const getDrugOptions = (query: string): AutocompleteOption[] =>
    buildDrugOptions(query, aggregatedDrugs);

  const getSpecOptions = (
    drugName: string,
    specQuery: string
  ): AutocompleteOption[] =>
    buildSpecOptions(
      drugName,
      specQuery,
      drugsByNormalizedName,
      drugCatalog?.specifications ?? []
    );

  const hasInHouse = items.some((i) => i.drug_name.trim() && !i.is_external);
  const hasExternal = items.some((i) => i.drug_name.trim() && i.is_external);
  const previewPathway: Pathway | null =
    hasInHouse && hasExternal
      ? "BOTH"
      : hasExternal
      ? "EXTERNAL"
      : hasInHouse
      ? "IN_HOUSE"
      : null;
  const previewStyle = previewPathway ? getPathwayStyle(previewPathway) : null;
  const totalVolumeMl = useMemo(
    () =>
      computePrescriptionVolumeMl(
        items.filter((i) => i.drug_name.trim().length > 0)
      ),
    [items]
  );
  const liveEligibility = useMemo(
    () =>
      evaluateCheckinEligibilityLocal(totalVolumeMl, simTime, hasExternal),
    [totalVolumeMl, simTime, hasExternal]
  );
  const isRescheduledFutureDate = Boolean(
    medicationDate && medicationDate > todayStr
  );

  const handleGenerateDummy = () => {
    const suffix = String(Math.floor(100 + Math.random() * 900));
    const randomName =
      DUMMY_NAMES[Math.floor(Math.random() * DUMMY_NAMES.length)];

    setPatientNo(`0103598${suffix}`);
    setPatientName(randomName);
    setIdCard(`3101051968****${Math.floor(1000 + Math.random() * 9000)}`);
    setMedicationDate(todayStr);
    setIsRescheduled(false);

    const dummyPairs: Array<[string, string]> = [
      ["0.9%氯化钠注射液（四药100ml中选）", "100ml/袋"],
      ["奥沙利铂注射液（艾恒-中选）", "10ml:50mg/支"],
      ["(自备)特瑞普利单抗注射液（80mg拓益）", "80mg(2ml)/瓶"],
    ];

    setItems(
      dummyPairs.map(([drug_name, specification], index) => {
        const result = classifyDrugRow(
          drug_name,
          specification,
          drugCatalog?.entries
        );
        return {
          key: `dummy-${index + 1}-${Date.now()}`,
          drug_name,
          specification,
          is_external:
            result.status === "idle"
              ? drug_name.includes("自备")
              : result.is_external,
          classificationStatus:
            result.status === "idle" ? "matched" : result.status,
        };
      })
    );
  };

  const handleAddRow = () => {
    setItems((prev) => [
      ...prev,
      {
        key: `row-${Date.now()}-${prev.length}`,
        drug_name: "",
        specification: "",
        is_external: false,
        classificationStatus: "idle",
      },
    ]);
  };

  const handleRemoveRow = (key: string) => {
    setItems((prev) =>
      prev.length > 1 ? prev.filter((r) => r.key !== key) : prev
    );
  };

  const handleDrugNameChange = (key: string, nextDrugName: string) => {
    setItems((prev) =>
      prev.map((row) => {
        if (row.key !== key) return row;
        const classification = classifyDrugRow(
          nextDrugName,
          row.specification ?? "",
          drugCatalog?.entries
        );
        return {
          ...row,
          drug_name: nextDrugName,
          is_external: classification.is_external,
          classificationStatus: classification.status,
        };
      })
    );
  };

  const handleDrugNameSelect = (key: string, option: AutocompleteOption) => {
    const selectedDrug = drugsByNormalizedName.get(
      normalizeSearchText(option.value)
    );
    const defaultSpec = selectedDrug?.specs[0]?.specification ?? "";
    const defaultIsExternal = selectedDrug?.specs[0]?.is_external;

    setItems((prev) =>
      prev.map((row) => {
        if (row.key !== key) return row;
        const nextSpec = defaultSpec || (row.specification ?? "");
        const classification = classifyDrugRow(
          option.value,
          nextSpec,
          drugCatalog?.entries
        );
        return {
          ...row,
          drug_name: option.value,
          specification: nextSpec,
          is_external:
            defaultIsExternal !== undefined
              ? defaultIsExternal
              : classification.is_external,
          classificationStatus:
            selectedDrug !== undefined ? "matched" : classification.status,
        };
      })
    );
  };

  const handleSpecChange = (key: string, nextSpec: string) => {
    setItems((prev) =>
      prev.map((row) => {
        if (row.key !== key) return row;
        const classification = classifyDrugRow(
          row.drug_name,
          nextSpec,
          drugCatalog?.entries
        );
        return {
          ...row,
          specification: nextSpec,
          is_external: classification.is_external,
          classificationStatus: classification.status,
        };
      })
    );
  };

  const handleManualAttributeToggle = (key: string, isExternal: boolean) => {
    setItems((prev) =>
      prev.map((row) =>
        row.key === key
          ? {
              ...row,
              is_external: isExternal,
              classificationStatus: "manual",
            }
          : row
      )
    );
  };

  const handleSubmit = (e: FormEvent) => {
    e.preventDefault();
    const validItems = items
      .filter((item) => item.drug_name.trim().length > 0)
      .map(({ drug_name, specification, is_external }) => ({
        drug_name: drug_name.trim(),
        specification: specification?.trim() || undefined,
        is_external,
      }));

    if (!patientNo.trim() || validItems.length === 0) {
      return;
    }

    createMutation.mutate(
      {
        patient_no: patientNo.trim(),
        patient_name: patientName.trim() || undefined,
        id_card: idCard.trim() || undefined,
        medication_date: medicationDate || todayStr,
        is_rescheduled: isRescheduled,
        items: validItems,
      },
      {
        onSuccess: (res) => {
          setCreatedResult(res);
          setQrOpen(true);
        },
      }
    );
  };

  return (
    <DoctorLayout>
      <div className="space-y-6">
        <div className="flex flex-wrap items-center justify-between gap-4">
          <div>
            <h1 className="text-2xl font-bold text-slate-900">开具化疗处方</h1>
            <p className="mt-1 text-sm text-slate-500">
              录入患者与药品明细，系统将自动识别院内药品与院外自备药并生成患者专属追踪二维码
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-2.5">
            <SimTimeSelector value={simTime} onChange={handleSimTimeChange} />
            <Button
              type="button"
              variant="outline"
              size="lg"
              onClick={handleGenerateDummy}
              className="border-primary/40 bg-sky-50 text-primary hover:bg-sky-100"
            >
              <Sparkles className="h-4 w-4" />
              生成模拟患者数据
            </Button>
          </div>
        </div>

        <form onSubmit={handleSubmit} className="space-y-6">
          <Card>
            <CardHeader>
              <CardTitle>患者基本信息</CardTitle>
              <CardDescription>
                使用病人号作为患者端二维码唯一检索标识，同一病人号可关联多张处方
              </CardDescription>
            </CardHeader>
            <CardContent className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
              <div className="space-y-2">
                <Label htmlFor="patientNo">
                  病人号 <span className="text-red-500">*</span>
                </Label>
                <Input
                  id="patientNo"
                  required
                  value={patientNo}
                  onChange={(e) => setPatientNo(e.target.value)}
                  placeholder="如：0103598901"
                />
              </div>
              <div className="space-y-2">
                <Label htmlFor="patientName">患者姓名</Label>
                <Input
                  id="patientName"
                  value={patientName}
                  onChange={(e) => setPatientName(e.target.value)}
                  placeholder="选填"
                />
              </div>
              <div className="space-y-2">
                <Label htmlFor="idCard">身份证号（脱敏）</Label>
                <Input
                  id="idCard"
                  value={idCard}
                  onChange={(e) => setIdCard(e.target.value)}
                  placeholder="选填"
                />
              </div>
              <div className="space-y-2">
                <Label htmlFor="medicationDate">用药日期</Label>
                <Input
                  id="medicationDate"
                  type="date"
                  value={medicationDate}
                  onChange={(e) => {
                    const nextDate = e.target.value;
                    setMedicationDate(nextDate);
                    if (nextDate && nextDate > todayStr) {
                      setIsRescheduled(true);
                    } else if (nextDate === todayStr) {
                      setIsRescheduled(false);
                    }
                  }}
                />
              </div>
              <div className="space-y-2 sm:col-span-2 lg:col-span-4">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <Label>输液安排</Label>
                  <div className="inline-flex rounded-lg border border-slate-200 bg-slate-50 p-0.5 text-xs">
                    <button
                      type="button"
                      onClick={() => setIsRescheduled(false)}
                      className={cn(
                        "rounded-md px-3 py-1.5 font-medium transition-colors whitespace-nowrap",
                        !isRescheduled
                          ? "bg-white text-slate-900 shadow-sm"
                          : "text-slate-500 hover:text-slate-800"
                      )}
                    >
                      今日输液
                    </button>
                    <button
                      type="button"
                      onClick={() => setIsRescheduled(true)}
                      className={cn(
                        "rounded-md px-3 py-1.5 font-medium transition-colors whitespace-nowrap",
                        isRescheduled
                          ? "bg-teal-600 text-white shadow-sm"
                          : "text-slate-500 hover:text-slate-800"
                      )}
                    >
                      改日输液（择期用药）
                    </button>
                  </div>
                </div>
                {hasExternal && isRescheduled && (
                  <p className="rounded-lg border border-teal-200 bg-teal-50/80 px-3 py-2 text-xs font-medium text-teal-900">
                    改日输液将提前安排外购药备药，患者报到后无需等待院外送药
                  </p>
                )}
              </div>
            </CardContent>
          </Card>

          <Card>
            <CardHeader className="flex flex-row items-center justify-between gap-4">
              <div>
                <CardTitle>化疗药品明细</CardTitle>
                <CardDescription>
                  支持输入联想院内常用药品与规格，系统将自动识别药品属性并生成统一处方路径
                </CardDescription>
              </div>
              <Button
                type="button"
                variant="outline"
                size="sm"
                onClick={handleAddRow}
              >
                <Plus className="h-4 w-4" />
                添加药品
              </Button>
            </CardHeader>

            <CardContent className="space-y-3">
              {items.map((item, idx) => {
                const drugOptions = getDrugOptions(item.drug_name);
                const specOptions = getSpecOptions(
                  item.drug_name,
                  item.specification ?? ""
                );

                return (
                  <div
                    key={item.key}
                    className="grid items-start gap-3 rounded-lg border border-slate-200 bg-slate-50/70 p-3 sm:grid-cols-12"
                  >
                    <div className="sm:col-span-5">
                      <Label
                        htmlFor={`drug-name-${item.key}`}
                        className="mb-1 block text-xs text-slate-500"
                      >
                        药品名称 #{idx + 1}
                      </Label>
                      <AutocompleteInput
                        id={`drug-name-${item.key}`}
                        required
                        value={item.drug_name}
                        onChange={(val) => handleDrugNameChange(item.key, val)}
                        onSelect={(opt) => handleDrugNameSelect(item.key, opt)}
                        options={drugOptions}
                        placeholder="输入关键字搜索院内目录或自备药"
                        emptyMessage={
                          item.drug_name.trim()
                            ? "未匹配院内药品目录，将默认标记为院外自备药"
                            : "正在加载药品目录..."
                        }
                        ariaLabel={`药品名称 #${idx + 1}`}
                      />
                    </div>
                    <div className="sm:col-span-3">
                      <Label
                        htmlFor={`drug-spec-${item.key}`}
                        className="mb-1 block text-xs text-slate-500"
                      >
                        规格
                      </Label>
                      <AutocompleteInput
                        id={`drug-spec-${item.key}`}
                        value={item.specification ?? ""}
                        onChange={(val) => handleSpecChange(item.key, val)}
                        onSelect={(opt) =>
                          handleSpecChange(item.key, opt.value)
                        }
                        options={specOptions}
                        placeholder="如：100ml/袋"
                        emptyMessage="无匹配规格，可直接手动输入"
                        ariaLabel={`规格 #${idx + 1}`}
                      />
                    </div>
                    <div className="sm:col-span-3">
                      <p className="mb-1 text-xs font-medium text-slate-500">
                        药品属性
                      </p>
                      <div className="flex rounded-md border border-slate-200 bg-white p-0.5">
                        <button
                          type="button"
                          onClick={() =>
                            handleManualAttributeToggle(item.key, false)
                          }
                          className={`flex-1 rounded px-2 py-1.5 text-xs font-medium transition-colors ${
                            !item.is_external
                              ? "bg-sky-600 text-white"
                              : "text-slate-600 hover:bg-slate-50"
                          }`}
                        >
                          院内药品
                        </button>
                        <button
                          type="button"
                          onClick={() =>
                            handleManualAttributeToggle(item.key, true)
                          }
                          className={`flex-1 rounded px-2 py-1.5 text-xs font-medium transition-colors ${
                            item.is_external
                              ? "bg-amber-600 text-white"
                              : "text-slate-600 hover:bg-slate-50"
                          }`}
                        >
                          院外自备药
                        </button>
                      </div>
                      {item.classificationStatus === "matched" && (
                        <p className="mt-1 text-[11px] leading-tight text-teal-700">
                          已根据院内药品目录自动识别
                        </p>
                      )}
                      {item.classificationStatus === "unknown" && (
                        <p className="mt-1 text-[11px] leading-tight text-amber-700">
                          未匹配院内目录，默认标记为院外自备药
                        </p>
                      )}
                      {item.classificationStatus === "manual" && (
                        <p className="mt-1 text-[11px] leading-tight text-slate-500">
                          已手动调整属性
                        </p>
                      )}
                    </div>
                    <div className="flex justify-end sm:col-span-1 sm:pt-5">
                      <Button
                        type="button"
                        variant="ghost"
                        size="icon"
                        disabled={items.length <= 1}
                        onClick={() => handleRemoveRow(item.key)}
                        aria-label="删除药品"
                      >
                        <Trash2 className="h-4 w-4 text-slate-400 hover:text-red-600" />
                      </Button>
                    </div>
                  </div>
                );
              })}

              {previewPathway && previewStyle && (
                <div className="mt-4 space-y-3">
                  <div className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-slate-200 bg-slate-50 px-4 py-3 text-sm">
                    <div className="flex flex-wrap items-center gap-2">
                      <Layers className="h-4 w-4 shrink-0 text-slate-500" />
                      <span className="font-medium text-slate-700">
                        将生成统一处方路径：
                      </span>
                      <Badge className={previewStyle.badgeClass}>
                        {previewPathway === "BOTH"
                          ? "院内+外购合并处方"
                          : previewStyle.label}
                      </Badge>
                      <span className="inline-flex items-center gap-1 rounded-full border border-sky-200 bg-sky-50 px-2.5 py-0.5 text-xs font-semibold text-sky-800">
                        <Droplets className="h-3.5 w-3.5 text-sky-600" />
                        预计补液总量：{totalVolumeMl} ml
                      </span>
                      <span className="text-xs text-slate-500">
                        {previewPathway === "BOTH"
                          ? `共 ${previewStyle.totalSteps} 步主流程 + 院外自备药并行配送轨道（缴费后同步配送，到院检收后汇合调配）`
                          : previewPathway === "EXTERNAL"
                          ? `共 ${previewStyle.totalSteps} 步主流程 + 院外自备药并行配送轨道（报到后即时预估全程等待）`
                          : `共 ${previewStyle.totalSteps} 步院内输液调配流程`}
                      </span>
                    </div>
                    {patientNo.trim() && (
                      <span className="font-mono text-xs text-slate-500">
                        病人号：{patientNo.trim()}
                      </span>
                    )}
                  </div>

                  <div
                    className={cn(
                      "flex flex-wrap items-start justify-between gap-3 rounded-lg border px-4 py-3 text-sm",
                      liveEligibility.status === "OK" &&
                        "border-emerald-200 bg-emerald-50/70 text-emerald-950",
                      liveEligibility.status === "TIGHT" &&
                        "border-amber-300 bg-amber-50 text-amber-950",
                      (liveEligibility.status === "RESCHEDULE_REQUIRED" ||
                        liveEligibility.status === "OUTSIDE_HOURS") &&
                        (liveEligibility.requires_reschedule
                          ? "border-rose-300 bg-rose-50/90 text-rose-950"
                          : "border-amber-300 bg-amber-50/90 text-amber-950")
                    )}
                  >
                    <div className="flex items-start gap-2.5">
                      {liveEligibility.status === "OK" ? (
                        <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0 text-emerald-600" />
                      ) : liveEligibility.requires_reschedule ? (
                        <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-rose-600" />
                      ) : (
                        <CalendarClock className="mt-0.5 h-4 w-4 shrink-0 text-amber-600" />
                      )}
                      <div className="space-y-1">
                        <p className="font-semibold">
                          {liveEligibility.status === "RESCHEDULE_REQUIRED"
                            ? "当前时段已超下午补液量限额，建议告知患者择期至下一工作日上午 7:50–12:10 报到"
                            : liveEligibility.headline}
                        </p>
                        <p className="text-xs leading-relaxed opacity-90">
                          {liveEligibility.message}
                        </p>
                      </div>
                    </div>

                    {(liveEligibility.status === "RESCHEDULE_REQUIRED" ||
                      liveEligibility.status === "OUTSIDE_HOURS" ||
                      liveEligibility.status === "TIGHT") && (
                      <div className="flex shrink-0 items-center gap-2">
                        {isRescheduledFutureDate && isRescheduled ? (
                          <span className="inline-flex items-center gap-1 rounded-md border border-emerald-300 bg-white px-2.5 py-1.5 text-xs font-semibold text-emerald-700">
                            <CheckCircle2 className="h-3.5 w-3.5" />
                            已设为择期：{medicationDate}（改日输液）
                          </span>
                        ) : (
                          <Button
                            type="button"
                            size="sm"
                            variant="outline"
                            onClick={() => {
                              setMedicationDate(nextWeekdayStr);
                              setIsRescheduled(true);
                            }}
                            className="border-rose-300 bg-white text-rose-800 hover:bg-rose-100 whitespace-nowrap"
                          >
                            <CalendarClock className="h-3.5 w-3.5" />
                            设为下一工作日择期用药
                          </Button>
                        )}
                      </div>
                    )}
                  </div>
                </div>
              )}

              {createMutation.isError && (
                <Alert variant="danger">
                  提交失败：{(createMutation.error as Error)?.message}
                </Alert>
              )}

              <div className="flex justify-end gap-3 pt-2">
                {createdResult && (
                  <Button
                    type="button"
                    variant="outline"
                    onClick={() => setQrOpen(true)}
                  >
                    查看上次生成的二维码
                  </Button>
                )}
                <Button
                  type="submit"
                  size="lg"
                  disabled={createMutation.isPending}
                >
                  {createMutation.isPending
                    ? "正在提交开方..."
                    : "确认开具处方并生成二维码"}
                </Button>
              </div>
            </CardContent>
          </Card>
        </form>
      </div>

      {createdResult && (
        <PatientQrDialog
          open={qrOpen}
          onOpenChange={setQrOpen}
          patientNo={createdResult.patient_no}
          patientName={
            createdResult.prescription?.patient_name ??
            createdResult.prescriptions[0]?.patient_name
          }
          prescriptionNos={[
            createdResult.prescription?.prescription_no ??
              createdResult.prescriptions[0]?.prescription_no,
          ].filter(Boolean)}
          pathway={createdResult.pathway}
          simTime={simTime}
        />
      )}
    </DoctorLayout>
  );
}
