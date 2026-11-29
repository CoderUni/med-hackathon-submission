import type {
  CreatePrescriptionInput,
  CreatePrescriptionResponse,
  DrugCatalogResponse,
  EvaluateCheckinPolicyInput,
  EvaluateCheckinPolicyResponse,
  HealthResponse,
  MarkPatientNotificationsReadResponse,
  NotificationsResponse,
  PatientStatusResponse,
  Prescription,
  PrescriptionsResponse,
  UpdatePrescriptionInput,
} from "@/types/prescription";

async function apiRequest<T>(url: string, options?: RequestInit): Promise<T> {
  const headers: Record<string, string> = {
    "Content-Type": "application/json",
    ...(options?.headers as Record<string, string> | undefined),
  };

  const response = await fetch(url, {
    ...options,
    headers,
  });

  const payload = await response.json().catch(() => ({}));
  if (!response.ok) {
    const message =
      (payload && typeof payload.error === "string" && payload.error) ||
      `请求失败 (${response.status})`;
    throw new Error(message);
  }
  return payload as T;
}

export function fetchHealth(): Promise<HealthResponse> {
  return apiRequest<HealthResponse>("/api/health");
}

export function fetchDrugCatalog(q?: string): Promise<DrugCatalogResponse> {
  const qs = q ? `?q=${encodeURIComponent(q)}` : "";
  return apiRequest<DrugCatalogResponse>(`/api/drugs/catalog${qs}`);
}

export interface FetchPrescriptionsParams {
  status?: "pending" | "completed" | "all";
  q?: string;
  pathway?: string;
  multiplier?: number;
  sim_time?: string | null;
}

export function fetchPrescriptions(
  params: FetchPrescriptionsParams = {}
): Promise<PrescriptionsResponse> {
  const search = new URLSearchParams();
  if (params.status) search.set("status", params.status);
  if (params.q) search.set("q", params.q);
  if (params.pathway) search.set("pathway", params.pathway);
  if (params.multiplier) search.set("multiplier", String(params.multiplier));
  if (params.sim_time) search.set("sim_time", params.sim_time);

  const qs = search.toString();
  return apiRequest<PrescriptionsResponse>(
    `/api/prescriptions${qs ? `?${qs}` : ""}`
  );
}

export function createPrescription(
  input: CreatePrescriptionInput
): Promise<CreatePrescriptionResponse> {
  return apiRequest<CreatePrescriptionResponse>("/api/prescriptions", {
    method: "POST",
    body: JSON.stringify(input),
  });
}

export function updatePrescription(
  id: number,
  input: UpdatePrescriptionInput,
  simTime?: string | null
): Promise<{ prescription: Prescription }> {
  const qs = simTime ? `?sim_time=${encodeURIComponent(simTime)}` : "";
  return apiRequest<{ prescription: Prescription }>(
    `/api/prescriptions/${id}${qs}`,
    {
      method: "PUT",
      body: JSON.stringify(input),
    }
  );
}

export function fetchPatientPrescriptions(
  patientNo: string,
  simTime?: string | null
): Promise<PatientStatusResponse> {
  const qs = simTime ? `?sim_time=${encodeURIComponent(simTime)}` : "";
  return apiRequest<PatientStatusResponse>(
    `/api/patients/${encodeURIComponent(patientNo)}${qs}`
  );
}

export function markPatientNotificationsRead(
  patientNo: string,
  notificationIds?: number[]
): Promise<MarkPatientNotificationsReadResponse> {
  const body =
    notificationIds && notificationIds.length > 0
      ? { notification_ids: notificationIds }
      : {};
  return apiRequest<MarkPatientNotificationsReadResponse>(
    `/api/patients/${encodeURIComponent(patientNo)}/notifications/read`,
    {
      method: "POST",
      body: JSON.stringify(body),
    }
  );
}

export function evaluateCheckinPolicyApi(
  input: EvaluateCheckinPolicyInput
): Promise<EvaluateCheckinPolicyResponse> {
  return apiRequest<EvaluateCheckinPolicyResponse>(
    "/api/checkin-policy/evaluate",
    {
      method: "POST",
      body: JSON.stringify(input),
    }
  );
}

export function advancePrescription(
  id: number
): Promise<{ prescription: Prescription }> {
  return apiRequest<{ prescription: Prescription }>(
    `/api/prescriptions/${id}/advance`,
    { method: "POST" }
  );
}

export function undoPrescription(
  id: number
): Promise<{ prescription: Prescription }> {
  return apiRequest<{ prescription: Prescription }>(
    `/api/prescriptions/${id}/undo`,
    { method: "POST" }
  );
}

export function updateExternalDeliveryStatus(
  id: number,
  status: "ARRIVED" | "DELIVERING",
  simTime?: string | null
): Promise<{ prescription: Prescription }> {
  const qs = simTime ? `?sim_time=${encodeURIComponent(simTime)}` : "";
  return apiRequest<{ prescription: Prescription }>(
    `/api/prescriptions/${id}/external-delivery${qs}`,
    {
      method: "POST",
      body: JSON.stringify({ status }),
    }
  );
}

export function simulateDelay(
  id: number,
  minutes = 30
): Promise<{ prescription: Prescription }> {
  return apiRequest<{ prescription: Prescription }>(
    `/api/prescriptions/${id}/simulate-delay`,
    {
      method: "POST",
      body: JSON.stringify({ minutes }),
    }
  );
}

export function fetchNotifications(
  multiplier = 1.5
): Promise<NotificationsResponse> {
  return apiRequest<NotificationsResponse>(
    `/api/notifications?multiplier=${encodeURIComponent(String(multiplier))}`
  );
}

export function acknowledgeNotification(
  id: number,
  exceptionNote?: string
): Promise<{ prescription: Prescription }> {
  return apiRequest<{ prescription: Prescription }>(
    `/api/notifications/${id}/acknowledge`,
    {
      method: "POST",
      body: JSON.stringify({ exception_note: exceptionNote ?? "" }),
    }
  );
}
