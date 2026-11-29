import { useId } from "react";
import { Clock } from "lucide-react";
import { cn } from "@/lib/utils";
import { SIM_TIME_OPTIONS } from "@/utils/checkinPolicy";

interface SimTimeSelectorProps {
  value: string | null;
  onChange: (nextValue: string | null) => void;
  compact?: boolean;
  className?: string;
}

export function SimTimeSelector({
  value,
  onChange,
  compact = false,
  className,
}: SimTimeSelectorProps) {
  const selectId = useId();
  const isOverridden = Boolean(value);

  return (
    <label
      htmlFor={selectId}
      className={cn(
        "inline-flex items-center gap-1.5 rounded-lg border px-2.5 py-1 text-xs font-medium transition-colors whitespace-nowrap",
        isOverridden
          ? "border-violet-300 bg-violet-50 text-violet-900 shadow-sm"
          : "border-slate-200 bg-white text-slate-600 hover:border-slate-300",
        compact && "px-2 py-0.5 text-[11px]",
        className
      )}
    >
      <Clock
        className={cn(
          "shrink-0",
          compact ? "h-3 w-3" : "h-3.5 w-3.5",
          isOverridden ? "text-violet-600" : "text-slate-400"
        )}
      />
      <span className={cn(isOverridden ? "text-violet-700" : "text-slate-500")}>
        模拟时段
      </span>
      <select
        id={selectId}
        name="sim_time"
        aria-label="模拟时段"
        value={value ?? ""}
        onChange={(e) => onChange(e.target.value || null)}
        className={cn(
          "cursor-pointer bg-transparent font-semibold outline-none",
          isOverridden ? "text-violet-900" : "text-slate-800"
        )}
      >
        {SIM_TIME_OPTIONS.map((opt) => (
          <option key={opt.value || "real"} value={opt.value}>
            {opt.label}
          </option>
        ))}
      </select>
    </label>
  );
}
