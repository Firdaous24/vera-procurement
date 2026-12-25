export type ApiEnvelope<T> = {
  status: string;
  data: T;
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
  data?: Record<string, unknown> | null;
};

export type ProcurementDraft = {
  session_id: string;
  tender_reference: string;
  title: string;
  answered_count: number;
  updated_at: string;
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

export type AIGenerationBlocker = ProcurementGenerationBlocker;

export type AISpecificationParagraph = {
  paragraph_id: string;
  text: string;
  evidence_ids?: string[];
  evidence_source_ids?: string[];
  confidence: number;
  /** Who wrote it: the AI, the buyer's answers copied as they are, nobody yet, or a correction. */
  origin: "ai" | "answers" | "missing" | "user";
  needs_review: boolean;
  /** Words of an AI passage that commit to nothing. */
  vague_terms?: string[];
};

/** An approved dossier, with the answers that can be taken again. */
export type ApprovedDossier = {
  session_id: string;
  tender_reference: string;
  title: string;
  approved_by_name: string | null;
  approved_at: string | null;
  /** The words it has in common with the interview: why it is proposed. */
  shared_words: string[];
  answers: Record<string, { value: string; skipped: boolean; data?: Record<string, unknown> | null }>;
};

/** A point of the answers a supplier could misunderstand. It never blocks. */
export type RequirementRemark = {
  code: string;
  kind: "vague" | "missing" | "conflict";
  question_id: string;
  quote: string;
  other_question_id: string | null;
  other_quote: string;
  terms: string[];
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
  title: string;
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
  status: "queued" | "running" | "reviewing" | "rewriting" | "completed" | "failed" | "cancelled" | "paused" | "interrupted";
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
  /** Every section of the document, in writing order. */
  sections: Array<{ section_type: string; title: string }>;
};

export type AISpecificationSummary = {
  generation_id: string;
  session_id: string;
  tender_reference: string;
  session_revision: number;
  status:
    | "in_progress"
    | "generated"
    | "review_required"
    | "submitted"
    | "approved"
    | "changes_requested"
    | "rejected"
    | "superseded"
    | "failed";
  version_number: number;
  generated_by: string | null;
  created_at: string;
  validation_id: string | null;
  submitted_at: string | null;
  submitted_by_name: string | null;
  /** Null when the approval was recorded before approvers were. */
  approved_by_name: string | null;
  approved_at: string | null;
};

export type AISpecificationRun = AISpecificationSummary & { specification: AISpecification | null };

export type PassageChange = {
  paragraph_id: string;
  action: "keep" | "correct" | "remove";
  text?: string;
};

export type AIGenerationStartResponse =
  | AIGenerationJob
  | {
      generation_allowed: false;
      blocking_reasons: AIGenerationBlocker[];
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

/** An action as the lists show it: with its dossier, its person and its due date. */
export type ActionItem = {
  action_id: string;
  action_type: string;
  tender_reference: string;
  title: string | null;
  owner_name: string | null;
  priority: TenderActionPriority;
  state: TenderActionState;
  open: boolean;
  assigned_to: string | null;
  assigned_name: string | null;
  assigned_role: string | null;
  assigned_automatically?: boolean;
  validation_id: string | null;
  resolution_note: string;
  created_at: string;
  updated_at: string;
  due_at: string | null;
  late: boolean;
  completed_at: string | null;
  escalation_level: number;
  mine: boolean;
};

/** An action of the reader, late or due within a day. */
export type Reminder = Pick<
  ActionItem,
  "action_id" | "action_type" | "tender_reference" | "title" | "validation_id" | "late"
> & { due_at: string };

export type ActionList = {
  actions: ActionItem[];
  todo_count: number;
  late_count: number;
  people: Array<{ user_id: string; name: string }>;
  pagination: Pagination;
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

export type TenderRegistryItem = {
  tender_reference: string;
  lifecycle_status: string;
  latest_pipeline_run_id: string | null;
  pipeline_run_count: number;
  supplier_count: number;
  best_supplier_name: string | null;
  validation_id?: string | null;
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

export type TenderLifecycleSummary = TenderRegistryItem & {
  final_decision_id?: string | null;
  warnings: string[];
};

export type TenderPipelineEvent = {
  event_id?: string;
  pipeline_event_id?: string;
  pipeline_run_id?: string;
  event_type: string;
  created_at: string;
  sequence?: number;
  payload?: Record<string, unknown>;
};

export type TenderLifecycleTrace = {
  summary: TenderLifecycleSummary;
  pipeline_runs: Array<Record<string, unknown>>;
  pipeline_events: TenderPipelineEvent[];
  ranking_snapshot: Record<string, unknown> | null;
  award_recommendation_snapshot: Record<string, unknown> | null;
  validation_record: ValidationRecord | null;
  final_decision: Record<string, unknown> | null;
};

export type GmailSupplierResponseField = {
  field: string;
  value: unknown;
  confidence: number;
  source_type: string;
  source_attachment_id: string | null;
  evidence: string;
};

export type GmailSupplierResponseSource = {
  source_type: string;
  attachment_id: string | null;
  filename: string | null;
  mime_type: string | null;
  extraction_status: string | null;
  warning_count: number;
};

export type GmailSupplierResponseExtraction = {
  response_id: string;
  message_id: string;
  supplier_classification: {
    message_id: string;
    is_supplier_email: boolean;
    confidence: number;
    matched_rules: string[];
    matched_keywords: string[];
  };
  extracted_fields: GmailSupplierResponseField[];
  missing_fields: string[];
  warnings: string[];
  extraction_status: string;
  created_at: string;
  source_message_id: string;
  source_attachment_ids: string[];
  sources: GmailSupplierResponseSource[];
  tender_resolution_status: string | null;
  resolved_tender_reference: string | null;
  tender_resolution_evidence: string[];
  tender_resolution_warnings: string[];
  candidate_tender_references: string[];
  requires_human_tender_assignment: boolean;
  processing_run_id: string | null;
  manual_assignment: Record<string, unknown> | null;
};

export type GmailSupplierResponseListResponse = {
  tender_reference: string;
  responses: GmailSupplierResponseExtraction[];
  pagination: Pagination;
};

export type GmailSupplierEvaluationCriterionResult = {
  criterion_id: string;
  criterion_name: string;
  criterion_type: string;
  weight: number;
  raw_value: unknown;
  score: number;
  maximum_score: number;
  passed: boolean;
  mandatory: boolean;
  evidence_field: string | null;
  explanation: string;
};

export type GmailSupplierResponseEvaluation = {
  evaluation_id: string;
  response_id: string;
  message_id: string;
  supplier_name: string | null;
  supplier_email: string | null;
  tender_reference: string | null;
  criterion_results: GmailSupplierEvaluationCriterionResult[];
  total_score: number;
  maximum_score: number;
  normalized_score: number;
  mandatory_failures: string[];
  missing_information: string[];
  warnings: string[];
  evaluation_status: string;
  matrix_id: string;
  matrix_version: string;
  configuration_hash: string;
  evaluated_at: string;
  created_at: string;
  updated_at: string;
};

export type GmailSupplierEvaluationListResponse = {
  tender_reference: string;
  evaluations: GmailSupplierResponseEvaluation[];
  pagination: Pagination;
};

export type GmailRankedSupplier = {
  rank: number;
  evaluation_id: string;
  response_id: string;
  supplier_name: string | null;
  supplier_email: string | null;
  normalized_score: number;
  mandatory_failure_count: number;
  total_price: number | null;
  currency: string | null;
  delivery_days: number | null;
  warranty_months: number | null;
  response_completeness_score: number | null;
  ranking_reason: string;
};

export type GmailSupplierComparison = {
  comparison_id: string;
  tender_reference: string | null;
  evaluation_ids: string[];
  evaluation_source_hash?: string | null;
  ranked_suppliers: GmailRankedSupplier[];
  winner: GmailRankedSupplier | null;
  ranking_reason: string;
  comparison_warnings: string[];
  comparison_timestamp: string;
  created_at: string;
  updated_at: string;
};

export type GmailAwardRecommendation = {
  recommendation_id: string;
  comparison_id: string;
  tender_reference: string | null;
  recommended_supplier: string | null;
  recommended_evaluation_id: string | null;
  recommendation_status: "supported" | "supported_with_warnings" | "blocked" | "insufficient_data" | string;
  recommendation_summary: string;
  recommendation_reasons: string[];
  recommendation_warnings: string[];
  blocked_reasons: string[];
  requires_human_validation: boolean;
  created_at: string;
  updated_at: string;
};

export type GmailSupplierResponseTenderAssignmentResponse = {
  response: GmailSupplierResponseExtraction;
  tender_resolution: Record<string, unknown>;
};

export type ValidationRecord = {
  validation_id: string;
  request: {
    target_id: string;
    validation_type: string;
    requested_by?: string | null;
    summary?: string;
    metadata?: Record<string, unknown>;
    [key: string]: unknown;
  };
  status: "pending" | "approved" | "changes_requested" | "rejected" | string;
  decision: {
    status: string;
    decided_by?: string | null;
    decided_by_name?: string | null;
    comments?: string;
    changes_requested?: string[];
    metadata?: Record<string, unknown>;
    decided_at?: string;
  } | null;
  created_at?: string;
  updated_at?: string;
};

export type ApprovalGroup = "pending" | "decided";

export type AwardStatus = "awarded" | "negotiation_required" | "rejected" | "tender_relaunched" | "cancelled";

/** One decision of the validators' list, with the facts it rests on. */
export type ScoreEntry = { value: unknown; comment: string; by: string; at: string };

export type ScoreLine = {
  criterion_id: string;
  kind: "price" | "delay" | "warranty" | "human";
  weight: number;
  ratio: number | null;
  /** Empty when the value is missing: it is never guessed. */
  points: number | null;
  value: number | null;
  best: number | null;
  reason: string | null;
  source: string | null;
  entry: ScoreEntry | null;
};

export type ScoredOffer = {
  response_id: string;
  supplier_name: string | null;
  supplier_email: string | null;
  lines: ScoreLine[];
  missing: string[];
  excluded: ScoreEntry | null;
  accepted: ScoreEntry | null;
  total: number | null;
  rank: number | null;
};

/** The offers scored with the points of the document. */
export type OfferScoring = {
  tender_reference: string;
  state: "ready" | "no_criteria" | "invalid_criteria" | "no_offers";
  criteria: Array<{ id: string; name: string; weight: number; kind: ScoreLine["kind"] }>;
  conditions: string;
  total_weight: number;
  currency: string | null;
  price_basis: "ht" | "ttc" | null;
  offers: ScoredOffer[];
  ignored: Array<{ response_id: string; supplier_name: string | null; reason: "replaced" | "unlinked" }>;
  warnings: string[];
  proposal: {
    status: "ready" | "provisional" | "tie" | "none";
    response_id: string | null;
    supplier_name: string | null;
    supplier_email: string | null;
    total: number | null;
    incomplete_count: number;
  } | null;
  locked: "pending" | "decided" | null;
};

export type Approval = {
  validation_id: string;
  kind: "specification" | "supplier_choice" | "other";
  /** What is still expected, if anything. */
  step: "decide" | "award" | null;
  status: string;
  title: string;
  tender_reference: string | null;
  requested_by_name: string | null;
  requested_at: string;
  is_own_request: boolean;
  decision: { status: string; decided_by_name: string; decided_at: string; comments: string } | null;
  award: {
    decision_status: AwardStatus;
    selected_supplier_name: string | null;
    decided_by_name: string;
    decided_at: string;
    comments: string;
  } | null;
  document: { session_id: string; generation_id: string; version_number: number | null } | null;
  workflow_id: string | null;
  pipeline_run_id: string | null;
  proposed_supplier: string | null;
  offers: Array<{
    supplier_name: string | null;
    supplier_email: string | null;
    total_price: number | null;
    currency: string | null;
    delivery_days: number | null;
    warranty_months: number | null;
    unmet_requirements: number | null;
  }>;
  warnings: string[];
  /** The calculation kept with the request, when the document gives points. */
  scoring?: OfferScoring | null;
  offers_changed?: boolean;
};

export type ApprovalList = { approvals: Approval[]; pagination: Pagination };

export type AwardDecisionRequest = {
  validation_id: string;
  pipeline_run_id: string | null;
  tender_reference: string | null;
  decision_status: AwardStatus;
  selected_supplier_name: string | null;
  selected_supplier_email: string | null;
  comments: string;
};

export type ValidationDecisionRequest = {
  status: "approved" | "changes_requested" | "rejected";
  comments?: string;
  changes_requested?: string[];
  metadata?: Record<string, unknown>;
};

export type EVACentralWorkflowState = {
  workflow_id: string;
  tender_reference: string | null;
  status: string;
  current_stage: string | null;
  supplier_response_ids: string[];
  evaluation_ids: string[];
  comparison_id: string | null;
  recommendation_id: string | null;
  human_validation_id: string | null;
  human_validation_status: string | null;
  blocking_reasons: string[];
  warnings: string[];
  created_at: string;
  updated_at: string;
  [key: string]: unknown;
};

export type EVAWorkflowEvent = {
  event_id: string;
  workflow_id: string;
  agent_name: string;
  stage: string;
  status: string;
  sequence: number;
  started_at: string;
  completed_at: string | null;
  warnings: string[];
  errors: string[];
};

export type EVAWorkflowEventsResponse = {
  events: EVAWorkflowEvent[];
};

export type QueryValue = string | number | boolean | null | undefined;

export type Stage = "drafting" | "offers_expected" | "evaluation" | "validation" | "awarded" | "cancelled";

export type StageCounts = Record<Stage, number>;

/** One tender, or one interview not saved as a tender yet. */
export type Dossier = {
  tender_reference: string;
  title: string | null;
  owner_user_id: string | null;
  owner_name: string | null;
  stage: Stage;
  lifecycle_status: string;
  document_status: string | null;
  session_id: string | null;
  saved_as_tender: boolean;
  needs_check: boolean;
  offer_count: number;
  next_step: string | null;
  next_role: "buyer" | "validator" | null;
  action_id: string | null;
  action_type: string | null;
  due_at: string | null;
  late: boolean;
  created_at: string | null;
  updated_at: string | null;
};

export type DossierList = {
  dossiers: Dossier[];
  stage_counts: StageCounts;
  owners: Array<{ user_id: string; name: string }>;
  total_dossiers: number;
  pagination: Pagination;
};

export type HomeTask = {
  id: string;
  kind: string;
  title: string | null;
  tender_reference: string | null;
  session_id: string | null;
  validation_id: string | null;
  saved_as_tender: boolean | null;
  due_at: string | null;
  late: boolean;
  since: string | null;
  /** The other person this decision was given to. The reader may still decide. */
  given_to?: string | null;
};

export type ConnectionState = {
  service: "gmail" | "writing" | "microsoft365";
  state:
    | "not_configured"
    | "not_connected"
    | "connected"
    | "connected_manual"
    | "configured"
    | "simulated"
    | "interrupted";
  account: string | null;
  last_activity_at: string | null;
  since: string | null;
  missing: string[];
  last_was_fallback?: boolean | null;
  settings_saved_at?: string | null;
};

type Shares<T> = { team: T; mine: T };

/** A null part could not be read. It is never the same as zero. */
export type Home = {
  tasks: HomeTask[];
  task_total: number;
  done_today: Array<{
    kind: "requested" | "decided" | "awarded";
    id: string;
    at: string;
    title: string | null;
    tender_reference: string | null;
  }> | null;
  unavailable: string[];
  stages: Shares<StageCounts> | null;
  upcoming: Shares<Dossier[]> | null;
  late: Shares<number> | null;
  decisions?: {
    count: number;
    supplier_choices: number;
    amount: { total: number; currency: string } | null;
  } | null;
  connections?: ConnectionState[] | null;
  accounts?: { active: number; waiting_first_login: number } | null;
};
