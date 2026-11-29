import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  acknowledgeNotification,
  advancePrescription,
  createPrescription,
  fetchDrugCatalog,
  fetchHealth,
  fetchNotifications,
  fetchPatientPrescriptions,
  fetchPrescriptions,
  markPatientNotificationsRead,
  simulateDelay,
  undoPrescription,
  updateExternalDeliveryStatus,
  updatePrescription,
  type FetchPrescriptionsParams,
} from "@/api/client";
import type {
  CreatePrescriptionInput,
  UpdatePrescriptionInput,
} from "@/types/prescription";

export const queryKeys = {
  health: ["health"] as const,
  drugCatalog: ["drug-catalog"] as const,
  prescriptions: (params: FetchPrescriptionsParams) =>
    ["prescriptions", params] as const,
  patient: (patientNo: string, simTime?: string | null) =>
    ["patient", patientNo, simTime ?? null] as const,
  notifications: (multiplier: number) =>
    ["notifications", multiplier] as const,
};

export function useHealth() {
  return useQuery({
    queryKey: queryKeys.health,
    queryFn: fetchHealth,
    refetchInterval: 3000,
  });
}

export function useDrugCatalog() {
  return useQuery({
    queryKey: queryKeys.drugCatalog,
    queryFn: () => fetchDrugCatalog(),
    staleTime: Infinity,
  });
}

export function usePrescriptions(params: FetchPrescriptionsParams) {
  return useQuery({
    queryKey: queryKeys.prescriptions(params),
    queryFn: () => fetchPrescriptions(params),
    refetchInterval: 3000,
  });
}

export function usePatientPrescriptions(
  patientNo: string,
  simTime?: string | null
) {
  return useQuery({
    queryKey: queryKeys.patient(patientNo, simTime),
    queryFn: () => fetchPatientPrescriptions(patientNo, simTime),
    enabled: Boolean(patientNo),
    refetchInterval: 3000,
  });
}

export function useNotifications(multiplier = 1.5) {
  return useQuery({
    queryKey: queryKeys.notifications(multiplier),
    queryFn: () => fetchNotifications(multiplier),
    refetchInterval: 3000,
  });
}

function useInvalidateAllWorkflowQueries() {
  const queryClient = useQueryClient();
  return () => {
    queryClient.invalidateQueries({ queryKey: ["prescriptions"] });
    queryClient.invalidateQueries({ queryKey: ["patient"] });
    queryClient.invalidateQueries({ queryKey: ["notifications"] });
  };
}

export function useCreatePrescription() {
  const invalidateAll = useInvalidateAllWorkflowQueries();
  return useMutation({
    mutationFn: (input: CreatePrescriptionInput) => createPrescription(input),
    onSuccess: invalidateAll,
  });
}

export function useUpdatePrescription() {
  const invalidateAll = useInvalidateAllWorkflowQueries();
  return useMutation({
    mutationFn: ({
      id,
      payload,
      simTime,
    }: {
      id: number;
      payload: UpdatePrescriptionInput;
      simTime?: string | null;
    }) => updatePrescription(id, payload, simTime),
    onSuccess: invalidateAll,
  });
}

export function useAdvancePrescription() {
  const invalidateAll = useInvalidateAllWorkflowQueries();
  return useMutation({
    mutationFn: (id: number) => advancePrescription(id),
    onSuccess: invalidateAll,
  });
}

export function useUndoPrescription() {
  const invalidateAll = useInvalidateAllWorkflowQueries();
  return useMutation({
    mutationFn: (id: number) => undoPrescription(id),
    onSuccess: invalidateAll,
  });
}

export function useUpdateExternalDelivery() {
  const invalidateAll = useInvalidateAllWorkflowQueries();
  return useMutation({
    mutationFn: ({
      id,
      status,
      simTime,
    }: {
      id: number;
      status: "ARRIVED" | "DELIVERING";
      simTime?: string | null;
    }) => updateExternalDeliveryStatus(id, status, simTime),
    onSuccess: invalidateAll,
  });
}

export function useSimulateDelay() {
  const invalidateAll = useInvalidateAllWorkflowQueries();
  return useMutation({
    mutationFn: ({ id, minutes = 30 }: { id: number; minutes?: number }) =>
      simulateDelay(id, minutes),
    onSuccess: invalidateAll,
  });
}

export function useAcknowledgeNotification() {
  const invalidateAll = useInvalidateAllWorkflowQueries();
  return useMutation({
    mutationFn: ({
      id,
      exceptionNote,
    }: {
      id: number;
      exceptionNote?: string;
    }) => acknowledgeNotification(id, exceptionNote),
    onSuccess: invalidateAll,
  });
}

export function useMarkPatientNotificationsRead() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({
      patientNo,
      notificationIds,
    }: {
      patientNo: string;
      notificationIds?: number[];
    }) => markPatientNotificationsRead(patientNo, notificationIds),
    onSuccess: (_data, variables) => {
      queryClient.invalidateQueries({
        queryKey: ["patient", variables.patientNo],
      });
    },
  });
}
