export type ApiEnvelope<T> = {
  status: string;
  data: T;
};

export type EVAAIResponse = {
  metadata: {
    request_id: string;
    operation: string;
    created_at: string;
    input_text: string;
    retrieval_method: string;
    prompt_type: string;
  };
  generated_text: string;
  llm_response?: {
    provider: string;
    model: string;
    usage?: Record<string, unknown>;
    latency?: number;
    timestamp?: string;
  };
  source_ids: string[];
  confidence_score: number;
  metadata_extra?: Record<string, unknown>;
};

export type GeneratedTenderSaveResponse = {
  tender_reference: string;
  pipeline_run_id: string;
  synced_action_count: number;
  pipeline_run: Record<string, unknown>;
};

export type ProcurementAnswer = {
  value: string;
  skipped: boolean;
};

export type ProcurementGenerationBlocker = {
  code: string;
  message: string;
  related_question_id: string | null;
};

export type ProcurementSession = {
  session_id: string;
  user_id: string;
  tender_reference: string;
  status: string;
  current_stage: string;
  procurement_category: string;
  procurement_complexity: "low" | "medium" | "high";
  answered_questions: Record<string, ProcurementAnswer>;
  skipped_questions: string[];
  question_queue: string[];
  readiness: number;
  review_status: string;
  generation_allowed: boolean;
  generation_gate: {
    generation_allowed: boolean;
    blocking_reasons: ProcurementGenerationBlocker[];
  };
  validation_checkpoints: Array<{
    checkpoint_id: string;
    status: string;
    blocking: boolean;
    confirmed_by: string | null;
    confirmed_at: string | null;
    revision: number | null;
    comments: string;
  }>;
  revision_number: number;
  created_at: string;
  updated_at: string;
};

export type ProcurementSessionResult = {
  session: ProcurementSession;
  next_question_id: string | null;
  next_question: string | null;
  agents_run: string[];
  audit_events: Array<Record<string, unknown>>;
};

export type ProcurementGenerationResult = {
  session: ProcurementSession;
  generation_allowed: boolean;
  blocking_reasons: ProcurementGenerationBlocker[];
  specification: Record<string, unknown> | null;
};

export type AIGenerationBlocker = ProcurementGenerationBlocker;

export type AISpecificationParagraph = {
  paragraph_id: string;
  text: string;
  evidence_ids?: string[];
  evidence_source_ids?: string[];
  confidence: number;
};

export type AISpecificationSection = {
  section_id: string;
  section_type: string;
  title: string;
  paragraphs: AISpecificationParagraph[];
  requirements?: string[];
  evidence_source_ids?: string[];
  assumptions_used?: string[];
  unresolved_questions?: string[];
  confidence: number;
  review?: {
    quality_score: number;
    issues: string[];
    critic_issues?: Array<{
      code: string;
      severity: string;
      message: string;
      recommended_fix?: string;
    }>;
    strengths?: string[];
    rewrite_required: boolean;
    confidence: number;
  } | null;
};

export type AIQualityDashboard = {
  session_id: string;
  overall_score: number;
  generated_at: string;
  scores: Array<{ dimension: string; score: number; explanation: string }>;
};

export type AISpecification = {
  session_id: string;
  tender_reference: string;
  generation_id: string;
  version_number: number;
  status: string;
  generated_at: string;
  sections: AISpecificationSection[];
  quality_dashboard: AIQualityDashboard;
  evidence: Array<{
    evidence_id: string;
    source_id: string;
    source_type: string;
    source_title: string;
    evidence_summary: string;
    confidence: number;
  }>;
  global_review?: {
    quality_score: number;
    ready_for_approval: boolean;
    issues: Array<{ code: string; severity: string; message: string }>;
  } | null;
  metrics?: Record<string, unknown>;
};

export type AIGenerationJob = {
  job_id: string;
  generation_id: string;
  session_id: string;
  status: "queued" | "running" | "reviewing" | "rewriting" | "completed" | "failed" | "cancelled" | "paused";
  current_section: string | null;
  completed_sections: number;
  total_sections: number;
  progress_percent: number;
  started_at: string | null;
  updated_at: string;
  completed_at: string | null;
  error_code: string | null;
  error_message: string | null;
  retry_count: number;
  cancellation_requested: boolean;
  last_successful_step: string | null;
  specification: AISpecification | null;
};

export type AIGenerationStartResponse =
  | AIGenerationJob
  | {
      generation_allowed: false;
      blocking_reasons: AIGenerationBlocker[];
    };

export type AISectionReviewRecord = {
  decision_id: string;
  generation_id: string;
  section_id: string;
  reviewer_id: string;
  decision: "approve" | "request_changes" | "reject";
  comments: string;
  reviewed_at: string;
  specification_version: number;
};

export type Pagination = {
  limit: number;
  offset: number;
  returned: number;
  total: number;
  has_more: boolean;
};

export type TenderActionPriority = "critical" | "high" | "medium" | "low";
export type TenderActionState =
  | "open"
  | "acknowledged"
  | "in_progress"
  | "resolved"
  | "dismissed";

export type TenderSLAStatus = "healthy" | "warning" | "breached" | "completed";

export type ManagedAction = {
  action_id: string;
  tender_reference: string;
  action_type: string;
  priority: TenderActionPriority;
  lifecycle_status: string;
  state: TenderActionState;
  assigned_to: string | null;
  assigned_role: string | null;
  acknowledged_by: string | null;
  acknowledged_at: string | null;
  resolution_note: string;
  created_at: string;
  updated_at: string;
  source_pipeline_run_id: string | null;
  validation_id: string | null;
  metadata: Record<string, unknown>;
  sla_status?: TenderSLAStatus | null;
  escalation_level?: number | null;
  due_at?: string | null;
};

export type ManagedActionsResponse = {
  actions: ManagedAction[];
  pagination: Pagination;
};

export type ManagedActionDashboard = {
  total_managed_actions: number;
  open_actions: number;
  acknowledged_actions: number;
  completed_actions: number;
  dismissed_actions: number;
  overdue_actions: number;
  actions_by_priority: Record<string, number>;
  actions_by_category: Record<string, number>;
  actions_by_assignee: Record<string, number>;
  actions_by_role: Record<string, number>;
  actions_by_tender: Record<string, number>;
  upcoming_due_actions: Array<{
    action_id: string;
    tender_reference: string;
    action_type: string;
    priority: TenderActionPriority;
    state: TenderActionState;
    assigned_to: string | null;
    assigned_role: string | null;
    due_at: string;
    updated_at: string;
  }>;
};

export type TenderSLA = {
  action_id: string;
  tender_reference: string;
  priority: TenderActionPriority;
  action_type: string;
  sla_policy_id: string;
  created_at: string;
  due_at: string;
  status: TenderSLAStatus;
  breached_at: string | null;
  completed_at: string | null;
  remaining_seconds: number;
  elapsed_seconds: number;
  escalation_level: number;
};

export type TenderActionAssignRequest = {
  assigned_to?: string | null;
  assigned_role?: string | null;
};

export type TenderActionAcknowledgeRequest = {
  acknowledged_by: string;
};

export type TenderActionResolutionRequest = {
  resolution_note: string;
};

export type TenderSLASummary = {
  total_sla_records: number;
  healthy: number;
  warning: number;
  breached: number;
  completed: number;
  average_remaining_hours: number | null;
  average_overdue_hours: number | null;
  highest_escalation_level: number;
};

export type TenderSLAResponse = {
  slas: TenderSLA[];
  summary: TenderSLASummary;
  pagination: Pagination;
};

export type TenderRegistryItem = {
  tender_reference: string;
  lifecycle_status: string;
  latest_pipeline_run_id: string | null;
  pipeline_run_count: number;
  supplier_count: number;
  best_supplier_name: string | null;
  validation_status: string | null;
  final_decision_status: string | null;
  selected_supplier_name: string | null;
  created_at: string | null;
  updated_at: string | null;
  warning_count: number;
};

export type TenderRegistryResponse = {
  tenders: TenderRegistryItem[];
  pagination: Pagination;
};

export type TenderActionAuditEvent = {
  audit_event_id: string;
  action_id: string;
  tender_reference: string;
  event_type: string;
  performed_by: string | null;
  performed_role: string | null;
  created_at: string;
  sequence: number;
  payload: Record<string, unknown>;
};

export type TenderActionAuditTimeline = {
  action_id: string;
  tender_reference: string;
  events: TenderActionAuditEvent[];
};

export type TenderAuditResponse = {
  tender_reference: string;
  timelines: TenderActionAuditTimeline[];
};

export type QueryValue = string | number | boolean | null | undefined;
