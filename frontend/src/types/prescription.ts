export type Pathway = "IN_HOUSE" | "EXTERNAL" | "BOTH";

export type ExternalDeliveryStatus =
  | "NOT_APPLICABLE"
  | "PENDING_PAYMENT"
  | "DELIVERING"
  | "ARRIVED"
  | "PRE_ARRANGED";

export type CheckinEligibilityStatus =
  | "OK"
  | "TIGHT"
  | "RESCHEDULE_REQUIRED"
  | "OUTSIDE_HOURS";

export interface CheckinEligibility {
  total_volume_ml: number;
  current_time: string;
  is_weekday: boolean;
  current_slot_cap_ml: number | null;
  latest_checkin_time: string;
  status: CheckinEligibilityStatus;
  requires_reschedule: boolean;
  headline: string;
  message: string;
  clinic_hours_summary: string;
  clinic_phone: string;
}

export interface EvaluateCheckinPolicyInput {
  items: Array<{ drug_name: string; specification?: string | null }>;
  sim_time?: string | null;
  has_external?: boolean;
}

export interface EvaluateCheckinPolicyResponse {
  total_volume_ml: number;
  checkin_eligibility: CheckinEligibility;
}

export interface PrescriptionItem {
  id: number;
  drug_name: string;
  specification: string | null;
  is_external: boolean;
}

export interface PathwayStageMeta {
  progress_id: number;
  name: string;
  short_name: string;
  actor?: string;
}

export interface Prescription {
  id: number;
  prescription_no: string;
  patient_no: string;
  patient_name: string | null;
  id_card: string | null;
  medication_date: string | null;
  pathway: Pathway;
  pathway_label: string;
  progress_id: number;
  external_delivery_status: ExternalDeliveryStatus;
  external_arrived_at: string | null;
  is_rescheduled: boolean;
  stage_name: string;
  stage_short_name: string;
  next_step_guidance: string;
  next_progress_id: number | null;
  next_stage_name: string | null;
  prev_progress_id: number | null;
  can_advance: boolean;
  can_undo: boolean;
  is_completed: boolean;
  pathway_stages: PathwayStageMeta[];
  step_entered_at: string;
  checkin_time: string | null;
  compounding_time: string | null;
  verification_time: string | null;
  signoff_time: string | null;
  predicted_total_wait_mins: number | null;
  predicted_wait_mins: number | null;
  elapsed_mins: number;
  threshold_mins: number | null;
  is_overdue: boolean;
  overdue_ratio: number;
  alert_acknowledged: boolean;
  exception_note: string | null;
  is_prescription_edited?: boolean;
  prescription_edited_at?: string | null;
  edit_summary?: string | null;
  volume_ml?: number;
  checkin_eligibility?: CheckinEligibility | null;
  created_at: string;
  updated_at: string;
  items: PrescriptionItem[];
}

export interface PrescriptionsResponse {
  prescriptions: Prescription[];
  count: number;
}

export interface CreatePrescriptionItemInput {
  drug_name: string;
  specification?: string;
  is_external: boolean;
}

export interface CreatePrescriptionInput {
  patient_no: string;
  patient_name?: string;
  id_card?: string;
  medication_date?: string;
  is_rescheduled?: boolean;
  items: CreatePrescriptionItemInput[];
}

export interface UpdatePrescriptionInput {
  items: Array<{
    drug_name: string;
    specification?: string | null;
    is_external: boolean;
  }>;
  medication_date?: string;
  edit_note?: string;
  is_rescheduled?: boolean;
}

export interface CreatePrescriptionResponse {
  prescription: Prescription;
  prescriptions: Prescription[];
  pathway: Pathway;
  patient_no: string;
  patient_qr_path: string;
}

export type PatientNotificationEventType =
  | "ADVANCE"
  | "UNDO"
  | "EDIT"
  | "DELIVERY"
  | "DELAY";

export interface NotificationCardRow {
  label: string;
  value: string;
  highlight?: boolean;
}

export interface NotificationCardPayload {
  rows?: NotificationCardRow[];
  external_tip?: string | null;
  volume_tip?: string | null;
  delay_reason?: string | null;
  tag?: string | null;
  predicted_total_wait_mins?: number | null;
  estimated_ready_time?: string | null;
}

export interface PatientNotification {
  id: number;
  patient_no: string;
  prescription_id: number;
  prescription_no: string;
  event_type: PatientNotificationEventType;
  from_progress_id: number | null;
  to_progress_id: number;
  title: string;
  message: string;
  card_payload?: NotificationCardPayload | null;
  is_read: boolean;
  created_at: string;
}

export interface MarkPatientNotificationsReadResponse {
  updated_count: number;
  unread_notification_count: number;
}

export interface PatientStatusResponse {
  patient_no: string;
  patient_name: string | null;
  has_pending_external_alert: boolean;
  pending_external_drugs: string[];
  has_edited_prescription?: boolean;
  show_checkin_notice?: boolean;
  checkin_eligibility?: CheckinEligibility;
  notifications: PatientNotification[];
  unread_notification_count: number;
  prescriptions: Prescription[];
}

export interface NotificationsResponse {
  multiplier: number;
  total_count: number;
  unacknowledged_count: number;
  notifications: Prescription[];
}

export interface HealthResponse {
  status: string;
  database: string;
  model_source?: string;
  predictor: {
    xgboost_available: boolean;
    xgboost_version: string;
    models_dir: string;
    model_source: string;
    models_loaded: string[];
    model_files?: Record<string, string>;
    model_sizes_kb: Record<string, number>;
    metrics: Record<string, Record<string, number>>;
    stages: Record<string, string>;
    metadata_version?: string | null;
  };
}

export interface DrugCatalogEntry {
  drug_name: string;
  specification: string;
  is_external: boolean;
  count: number;
}

export interface DrugCatalogResponse {
  version: string;
  generated_at: string | null;
  total_entries: number;
  entries: DrugCatalogEntry[];
  specifications: string[];
}
