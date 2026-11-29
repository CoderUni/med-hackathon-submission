/**
 * Resolve the public origin for shareable links and QR codes.
 * Uses optional build-time VITE_PUBLIC_ORIGIN (e.g. "https://med.hanstan.link")
 * and falls back dynamically to window.location.origin so both local dev
 * (http://localhost) and production domains work without hardcoded hosts.
 */
export function getPublicOrigin(): string {
  const configured = (import.meta.env.VITE_PUBLIC_ORIGIN ?? "").trim();
  const base =
    configured || (typeof window !== "undefined" ? window.location.origin : "");
  return base.replace(/\/+$/, "");
}

export function buildPatientUrl(
  patientNo: string,
  simTime?: string | null
): { path: string; url: string } {
  const simQuery = simTime ? `?sim_time=${encodeURIComponent(simTime)}` : "";
  const path = `/patient/${encodeURIComponent(patientNo)}${simQuery}`;
  const origin = getPublicOrigin();
  return {
    path,
    url: origin ? `${origin}${path}` : path,
  };
}
