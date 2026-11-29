import { useMemo, useState, type FormEvent } from "react";
import {
  AlertTriangle,
  ArrowRight,
  CalendarClock,
  Cpu,
  Droplets,
  Layers,
  Loader2,
  Pencil,
  Plus,
  Trash2,
} from "lucide-react";
import {
  AutocompleteInput,
  type AutocompleteOption,
} from "@/components/AutocompleteInput";
import { Alert } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Input, Label } from "@/components/ui/input";
import { getPathwayStyle, getStageStyle } from "@/constants/stageStyles";
import {
  useDrugCatalog,
  usePatientPrescriptions,
  useUpdatePrescription,
} from "@/hooks/usePrescriptions";
import { cn } from "@/lib/utils";
import type { Pathway, Prescription } from "@/types/prescription";
import {
  computePrescriptionVolumeMl,
  evaluateCheckinEligibilityLocal,
  getNextWeekdayShanghai,
} from "@/utils/checkinPolicy";
import {
  aggregateDrugCatalog,
  buildDrugOptions,
  buildSpecOptions,
  classifyDrugRow,
  normalizeSearchText,
  type ClassificationStatus,
} from "@/utils/drugCatalog";

interface EditDraftItem {
  key: string;
  drug_name: string;
  specification: string;
  is_external: boolean;
  classificationStatus: ClassificationStatus;
}

interface EditPrescriptionModalProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  prescription: Prescription;
  otherSameVisitVolumeMl?: number;
  simTime?: string | null;
  onSuccess: (updated: Prescription) => void;
}

export function EditPrescriptionModal({
  open,
  onOpenChange,
  prescription,
  otherSameVisitVolumeMl = 0,
  simTime,
  onSuccess,
}: EditPrescriptionModalProps) {
  const { data: drugCatalog } = useDrugCatalog();
  const { data: patientData } = usePatientPrescriptions(
    prescription.patient_no,
    simTime
  );
  const updateMutation = useUpdatePrescription();
  const [portalHost, setPortalHost] = useState<HTMLDivElement | null>(null);

  const [medicationDate, setMedicationDate] = useState(
    () => prescription.medication_date ?? ""
  );
  const [isRescheduled, setIsRescheduled] = useState<boolean>(
    () => Boolean(prescription.is_rescheduled)
  );
  const [editNote, setEditNote] = useState("");
  const [items, setItems] = useState<EditDraftItem[]>(() =>
    prescription.items.length > 0
      ? prescription.items.map((item, idx) => ({
          key: `existing-${item.id}-${idx}`,
          drug_name: item.drug_name,
          specification: item.specification ?? "",
          is_external: item.is_external,
          classificationStatus: "idle",
        }))
      : [
          {
            key: "empty-1",
            drug_name: "",
            specification: "",
            is_external: false,
            classificationStatus: "idle",
          },
        ]
  );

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

  const handleAddRow = () => {
    setItems((prev) => [
      ...prev,
      {
        key: `edit-row-${Date.now()}-${prev.length}`,
        drug_name: "",
        specification: "",
        is_external: false,
        classificationStatus: "idle",
      },
    ]);
  };

  const handleRemoveRow = (key: string) => {
    setItems((prev) =>
      prev.length > 1 ? prev.filter((row) => row.key !== key) : prev
    );
  };

  const handleDrugNameChange = (key: string, nextDrugName: string) => {
    setItems((prev) =>
      prev.map((row) => {
        if (row.key !== key) return row;
        const classification = classifyDrugRow(
          nextDrugName,
          row.specification,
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
        const nextSpec = defaultSpec || row.specification;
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

  const validItems = useMemo(
    () => items.filter((i) => i.drug_name.trim().length > 0),
    [items]
  );

  const hasInHouse = validItems.some((i) => !i.is_external);
  const hasExternal = validItems.some((i) => i.is_external);
  const newPathway: Pathway | null =
    hasInHouse && hasExternal
      ? "BOTH"
      : hasExternal
      ? "EXTERNAL"
      : hasInHouse
      ? "IN_HOUSE"
      : null;

  const oldPathwayStyle = getPathwayStyle(prescription.pathway);
  const newPathwayStyle = newPathway ? getPathwayStyle(newPathway) : null;
  const stageStyle = getStageStyle(
    prescription.progress_id,
    prescription.stage_name
  );

  const oldVolumeMl =
    prescription.volume_ml ?? computePrescriptionVolumeMl(prescription.items);
  const newVolumeMl = useMemo(
    () => computePrescriptionVolumeMl(validItems),
    [validItems]
  );

  const effectiveMedDate = medicationDate || prescription.medication_date || "";
  const { effectiveOtherSameVisitVolumeMl, otherPeersHaveExternal } =
    useMemo(() => {
      if (!patientData?.prescriptions) {
        return {
          effectiveOtherSameVisitVolumeMl: otherSameVisitVolumeMl,
          otherPeersHaveExternal: false,
        };
      }
      const peers = patientData.prescriptions.filter(
        (p) =>
          p.id !== prescription.id &&
          p.progress_id < 80 &&
          (p.medication_date ?? "") === effectiveMedDate
      );
      return {
        effectiveOtherSameVisitVolumeMl: peers.reduce(
          (sum, p) =>
            sum + (p.volume_ml ?? computePrescriptionVolumeMl(p.items)),
          0
        ),
        otherPeersHaveExternal: peers.some(
          (p) => p.pathway === "EXTERNAL" || p.pathway === "BOTH"
        ),
      };
    }, [
      patientData?.prescriptions,
      prescription.id,
      effectiveMedDate,
      otherSameVisitVolumeMl,
    ]);

  const newTotalPatientVolumeMl =
    effectiveOtherSameVisitVolumeMl + newVolumeMl;

  const liveEligibility = useMemo(
    () =>
      evaluateCheckinEligibilityLocal(
        newTotalPatientVolumeMl,
        simTime,
        hasExternal || otherPeersHaveExternal
      ),
    [newTotalPatientVolumeMl, simTime, hasExternal, otherPeersHaveExternal]
  );

  // Predict pathway / stage reconciliation matching backend edit_prescription
  const reconciliationPreview = useMemo(() => {
    if (!newPathway) return null;
    if (
      (prescription.pathway === "EXTERNAL" ||
        prescription.pathway === "BOTH") &&
      newPathway === "IN_HOUSE"
    ) {
      return {
        targetProgressId: prescription.progress_id,
        message:
          "移除全部外购药后，将关闭院外并行配送轨道并按院内处方重新计算预计等待时间。",
      };
    }
    if (
      prescription.pathway === "IN_HOUSE" &&
      (newPathway === "EXTERNAL" || newPathway === "BOTH") &&
      (prescription.progress_id === 63 || prescription.progress_id === 70)
    ) {
      return {
        targetProgressId: 40,
        message:
          prescription.progress_id === 70
            ? `新增院外自备药后，流程将自动回退至「患者报到 / 打印输液标签 (40)」并标记外购药${
                isRescheduled ? "已提前备药" : "配送中"
              }，清空当前调配与复核时间并重新计算全程与本环节预计等待时间。`
            : `新增院外自备药后，流程将自动回退至「患者报到 / 打印输液标签 (40)」并标记外购药${
                isRescheduled ? "已提前备药" : "配送中"
              }，清空当前调配时间并重新计算全程与本环节预计等待时间。`,
      };
    }
    return null;
  }, [newPathway, prescription.pathway, prescription.progress_id, isRescheduled]);

  const effectiveProgressId =
    reconciliationPreview?.targetProgressId ?? prescription.progress_id;
  const willRecalculateXgboost =
    effectiveProgressId === 40 || effectiveProgressId === 63;

  const nextWeekdayStr = getNextWeekdayShanghai();
  const showNextWeekdayHelper =
    prescription.progress_id < 40 &&
    (liveEligibility.status === "RESCHEDULE_REQUIRED" ||
      liveEligibility.status === "OUTSIDE_HOURS" ||
      liveEligibility.status === "TIGHT");

  const handleSubmit = (e: FormEvent) => {
    e.preventDefault();
    if (validItems.length === 0) return;

    updateMutation.mutate(
      {
        id: prescription.id,
        simTime,
        payload: {
          items: validItems.map((item) => ({
            drug_name: item.drug_name.trim(),
            specification: item.specification.trim() || null,
            is_external: item.is_external,
          })),
          medication_date: medicationDate || undefined,
          edit_note: editNote.trim() || undefined,
          is_rescheduled: isRescheduled,
        },
      },
      {
        onSuccess: (res) => {
          onSuccess(res.prescription);
        },
      }
    );
  };

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="flex max-h-[90vh] max-w-4xl flex-col overflow-visible p-0">
        <div className="overflow-y-auto p-6">
          <DialogHeader>
          <DialogTitle className="flex flex-wrap items-center gap-2 text-slate-900">
            <Pencil className="h-5 w-5 text-indigo-600" />
            <span>编辑化疗处方</span>
            <span className="font-mono text-sm font-bold text-slate-600">
              {prescription.prescription_no}
            </span>
          </DialogTitle>
          <DialogDescription asChild>
            <div className="flex flex-wrap items-center gap-2 pt-1 text-xs text-slate-600">
              <span>
                病人号：
                <strong className="font-mono text-slate-900">
                  {prescription.patient_no}
                </strong>
              </span>
              <span>·</span>
              <span>
                患者：
                <strong className="text-slate-900">
                  {prescription.patient_name || "未填姓名"}
                </strong>
              </span>
              <span>·</span>
              <span
                className={cn(
                  "inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-[11px] font-semibold",
                  stageStyle.pillClass
                )}
              >
                <span
                  className={cn("h-1.5 w-1.5 rounded-full", stageStyle.dotClass)}
                />
                {stageStyle.title}
              </span>
            </div>
          </DialogDescription>
        </DialogHeader>

        <form onSubmit={handleSubmit} className="mt-4 space-y-4">
          {prescription.progress_id >= 63 && (
            <Alert
              variant="warning"
              className="border-amber-300 bg-amber-50 text-amber-950"
            >
              <div className="flex items-start gap-2 text-xs leading-relaxed">
                <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-amber-600" />
                <span>
                  当前已进入调配/复核阶段，修改处方后系统将重新计算预计等待时间并通知患者。
                </span>
              </div>
            </Alert>
          )}

          {/* Medication date & note row */}
          <div className="grid gap-3 rounded-lg border border-slate-200 bg-slate-50/70 p-3.5 sm:grid-cols-12">
            <div className="space-y-1.5 sm:col-span-5">
              <div className="flex items-center justify-between gap-2">
                <Label htmlFor="edit-medication-date" className="text-xs">
                  用药日期
                </Label>
                {showNextWeekdayHelper &&
                  (medicationDate !== nextWeekdayStr || !isRescheduled) && (
                    <button
                      type="button"
                      onClick={() => {
                        setMedicationDate(nextWeekdayStr);
                        setIsRescheduled(true);
                      }}
                      className="inline-flex items-center gap-1 rounded border border-rose-300 bg-white px-2 py-0.5 text-[11px] font-semibold text-rose-700 hover:bg-rose-50"
                    >
                      <CalendarClock className="h-3 w-3" />
                      设为下一工作日 ({nextWeekdayStr})
                    </button>
                  )}
              </div>
              <Input
                id="edit-medication-date"
                type="date"
                value={medicationDate}
                onChange={(e) => setMedicationDate(e.target.value)}
              />
            </div>

            <div className="space-y-1.5 sm:col-span-7">
              <Label htmlFor="edit-note" className="text-xs">
                修改说明（将同步展示给患者）
              </Label>
              <Input
                id="edit-note"
                value={editNote}
                onChange={(e) => setEditNote(e.target.value)}
                placeholder="选填，例如：补充自备靶向药、调整补液量..."
                maxLength={500}
              />
            </div>

            <div className="space-y-1.5 sm:col-span-12">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <Label className="text-xs">输液安排</Label>
                <div className="inline-flex rounded-lg border border-slate-200 bg-white p-0.5 text-xs">
                  <button
                    type="button"
                    onClick={() => setIsRescheduled(false)}
                    className={cn(
                      "rounded-md px-3 py-1 font-medium transition-colors whitespace-nowrap",
                      !isRescheduled
                        ? "bg-slate-900 text-white shadow-sm"
                        : "text-slate-600 hover:text-slate-900"
                    )}
                  >
                    今日输液
                  </button>
                  <button
                    type="button"
                    onClick={() => setIsRescheduled(true)}
                    className={cn(
                      "rounded-md px-3 py-1 font-medium transition-colors whitespace-nowrap",
                      isRescheduled
                        ? "bg-teal-600 text-white shadow-sm"
                        : "text-slate-600 hover:text-slate-900"
                    )}
                  >
                    改日输液（择期用药）
                  </button>
                </div>
              </div>
              {hasExternal && isRescheduled && (
                <p className="rounded-lg border border-teal-200 bg-teal-50/80 px-2.5 py-1.5 text-[11px] font-medium text-teal-900">
                  改日输液将提前安排外购药备药，患者报到后无需等待院外送药
                </p>
              )}
            </div>
          </div>

          {/* Dynamic Medicine Rows */}
          <div className="space-y-2.5">
            <div className="flex items-center justify-between">
              <p className="text-sm font-semibold text-slate-800">
                处方药品明细（{validItems.length} 项有效药品）
              </p>
              <Button
                type="button"
                variant="outline"
                size="sm"
                onClick={handleAddRow}
              >
                <Plus className="h-4 w-4" />
                添加药品
              </Button>
            </div>

            <div className="space-y-2.5">
              {items.map((item, idx) => {
                const drugOptions = getDrugOptions(item.drug_name);
                const specOptions = getSpecOptions(
                  item.drug_name,
                  item.specification
                );

                return (
                  <div
                    key={item.key}
                    className="grid items-start gap-2.5 rounded-lg border border-slate-200 bg-slate-50/60 p-3 sm:grid-cols-12"
                  >
                    <div className="sm:col-span-5">
                      <Label
                        htmlFor={`edit-drug-name-${item.key}`}
                        className="mb-1 block text-xs text-slate-500"
                      >
                        药品名称 #{idx + 1}
                      </Label>
                      <AutocompleteInput
                        id={`edit-drug-name-${item.key}`}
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
                        ariaLabel={`编辑药品名称 #${idx + 1}`}
                        portalContainer={portalHost}
                      />
                    </div>

                    <div className="sm:col-span-3">
                      <Label
                        htmlFor={`edit-drug-spec-${item.key}`}
                        className="mb-1 block text-xs text-slate-500"
                      >
                        规格
                      </Label>
                      <AutocompleteInput
                        id={`edit-drug-spec-${item.key}`}
                        value={item.specification}
                        onChange={(val) => handleSpecChange(item.key, val)}
                        onSelect={(opt) =>
                          handleSpecChange(item.key, opt.value)
                        }
                        options={specOptions}
                        placeholder="如：250ml/袋"
                        emptyMessage="无匹配规格，可直接手动输入"
                        ariaLabel={`编辑规格 #${idx + 1}`}
                        portalContainer={portalHost}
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
            </div>
          </div>

          {/* Live Impact Preview Banner */}
          {newPathway && newPathwayStyle && (
            <div className="space-y-2.5 rounded-xl border border-indigo-200 bg-indigo-50/60 p-3.5 text-xs">
              <div className="flex flex-wrap items-center gap-2 font-semibold text-indigo-950">
                <Layers className="h-4 w-4 text-indigo-600" />
                <span>修改影响实时预览</span>
              </div>

              <div className="flex flex-wrap items-center gap-x-4 gap-y-2 text-slate-700">
                {/* Pathway diff */}
                <div className="flex items-center gap-1.5">
                  <span className="text-slate-500">处方路径：</span>
                  <Badge className={oldPathwayStyle.badgeClass}>
                    {oldPathwayStyle.label}
                  </Badge>
                  {newPathway !== prescription.pathway && (
                    <>
                      <ArrowRight className="h-3.5 w-3.5 text-slate-400" />
                      <Badge className={newPathwayStyle.badgeClass}>
                        {newPathwayStyle.label}
                      </Badge>
                    </>
                  )}
                </div>

                {/* Volume diff */}
                <div className="flex items-center gap-1.5">
                  <Droplets className="h-3.5 w-3.5 text-sky-600" />
                  <span className="text-slate-500">补液量：</span>
                  <span className="font-semibold text-slate-900">
                    {oldVolumeMl === newVolumeMl
                      ? `${newVolumeMl} ml`
                      : `${oldVolumeMl} ml → ${newVolumeMl} ml`}
                  </span>
                  {effectiveOtherSameVisitVolumeMl > 0 && (
                    <span className="text-slate-500">
                      （同日患者总计 {newTotalPatientVolumeMl} ml）
                    </span>
                  )}
                </div>

                {/* Checkin eligibility badge */}
                <div className="flex items-center gap-1.5">
                  <CalendarClock className="h-3.5 w-3.5 text-slate-500" />
                  <span className="text-slate-500">报到限额评估：</span>
                  {liveEligibility.requires_reschedule ? (
                    <span className="inline-flex items-center rounded-full border border-rose-300 bg-rose-100 px-2 py-0.5 font-semibold text-rose-800">
                      {liveEligibility.status === "OUTSIDE_HOURS"
                        ? !liveEligibility.is_weekday
                          ? "周末闭诊，建议择期"
                          : "已过报到时段，建议择期"
                        : liveEligibility.current_slot_cap_ml &&
                          liveEligibility.current_slot_cap_ml > 0
                        ? `建议择期（${liveEligibility.current_time} 限额 ${liveEligibility.current_slot_cap_ml} ml）`
                        : "超下午限额（700 ml），建议择期"}
                    </span>
                  ) : liveEligibility.status === "OUTSIDE_HOURS" ? (
                    <span className="inline-flex items-center rounded-full border border-amber-300 bg-amber-100 px-2 py-0.5 font-semibold text-amber-900">
                      非报到时段（开放后可报到，最晚{" "}
                      {liveEligibility.latest_checkin_time}）
                    </span>
                  ) : liveEligibility.status === "TIGHT" ? (
                    <span className="inline-flex items-center rounded-full border border-amber-300 bg-amber-100 px-2 py-0.5 font-semibold text-amber-900">
                      临近截止（最晚 {liveEligibility.latest_checkin_time}）
                    </span>
                  ) : (
                    <span className="inline-flex items-center rounded-full border border-emerald-200 bg-emerald-100 px-2 py-0.5 font-semibold text-emerald-800">
                      可正常报到（最晚 {liveEligibility.latest_checkin_time}）
                    </span>
                  )}
                </div>
              </div>

              {reconciliationPreview && (
                <div className="flex items-start gap-2 rounded-lg border border-amber-300 bg-amber-50 px-3 py-2 text-amber-950">
                  <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-amber-600" />
                  <span>{reconciliationPreview.message}</span>
                </div>
              )}

              {prescription.progress_id < 40 &&
                (liveEligibility.requires_reschedule ||
                  liveEligibility.status === "TIGHT") && (
                  <div className="rounded-lg border border-rose-200 bg-rose-50/90 px-3 py-2 text-rose-900">
                    {liveEligibility.headline}：{liveEligibility.message}
                  </div>
                )}

              {willRecalculateXgboost && (
                <div className="flex items-center gap-1.5 rounded-lg border border-sky-200 bg-sky-50 px-3 py-1.5 text-sky-900">
                  <Cpu className="h-3.5 w-3.5 shrink-0 text-sky-600" />
                  <span>
                    AI 耗时预估提示：保存后将自动调用 XGBoost 模型重新计算
                    {effectiveProgressId === 40
                      ? "「报到 → 复核」全程预估与「报到 → 调配」"
                      : "「调配 → 复核」"}
                    预计等待时间并刷新超时预警阈值。
                  </span>
                </div>
              )}
            </div>
          )}

          {updateMutation.isError && (
            <Alert variant="danger">
              保存失败：{(updateMutation.error as Error)?.message}
            </Alert>
          )}

          <div className="flex items-center justify-end gap-2.5 border-t border-slate-100 pt-3">
            <Button
              type="button"
              variant="outline"
              onClick={() => onOpenChange(false)}
              disabled={updateMutation.isPending}
            >
              取消
            </Button>
            <Button
              type="submit"
              disabled={validItems.length === 0 || updateMutation.isPending}
              className="bg-indigo-600 text-white hover:bg-indigo-700"
            >
              {updateMutation.isPending ? (
                <>
                  <Loader2 className="h-4 w-4 animate-spin" />
                  正在保存并重新计算...
                </>
              ) : (
                "保存修改并同步通知"
              )}
            </Button>
          </div>
        </form>
        </div>
        <div
          ref={setPortalHost}
          className="pointer-events-none absolute inset-0 z-50"
        />
      </DialogContent>
    </Dialog>
  );
}
