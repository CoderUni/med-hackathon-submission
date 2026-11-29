import * as React from "react";
import { cn } from "@/lib/utils";

export function Alert({
  className,
  variant = "default",
  ...props
}: React.HTMLAttributes<HTMLDivElement> & {
  variant?: "default" | "warning" | "danger" | "info";
}) {
  const styles = {
    default: "border-slate-200 bg-slate-50 text-slate-800",
    warning: "border-amber-300 bg-amber-50 text-amber-950",
    danger: "border-red-300 bg-red-50 text-red-900",
    info: "border-sky-200 bg-sky-50 text-sky-900",
  };
  return (
    <div
      role="alert"
      className={cn("rounded-xl border p-4", styles[variant], className)}
      {...props}
    />
  );
}
