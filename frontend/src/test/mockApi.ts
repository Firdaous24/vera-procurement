import type {
  ActionItem,
  ActionList,
  ManagedActionDashboard,
  ManagedActionsResponse,
  AIGenerationJob,
  Dossier,
  DossierList,
  Home,
  HomeTask,
  AISpecification,
  AISpecificationRun,
  EVAAIResponse,
  EVACentralWorkflowState,
  EVAWorkflowEventsResponse,
  GmailAwardRecommendation,
  GmailSupplierComparison,
  GmailSupplierEvaluationListResponse,
  GmailSupplierResponseListResponse,
  TenderActionAuditTimeline,
  TenderAuditResponse,
  TenderLifecycleSummary,
  TenderLifecycleTrace,
  TenderSLAResponse,
  TenderRegistryResponse,
  ValidationRecord
} from "../types/api";

export const aiResponseFixture: EVAAIResponse = {
  metadata: {
    request_id: "REQ-AI-001",
    operation: "generate_specification_draft",
    created_at: "2026-07-23T12:00:00+00:00",
    input_text: "Need laptops",
    retrieval_method: "retrieve_complete_procurement_context",
    prompt_type: "specification_generation"
  },
  generated_text:
    "Specification draft\n\n1. Scope: Supply enterprise laptops.\n2. Warranty: Minimum three years.\n3. Evaluation: Price, compliance, delivery, and support.",
  llm_response: {
    provider: "mock",
    model: "mock-model"
  },
  source_ids: ["PN1001", "TPL_IT_HARDWARE"],
  confidence_score: 0.82
};

export const specificationFixture: AISpecification = {
  session_id: "SESSION-BACKEND",
  tender_reference: "AO-2026-001",
  title: "Renouvellement des ordinateurs portables",
  generation_id: "GEN-AI-001",
  version_number: 1,
  status: "generated",
  generated_at: "2026-07-30T00:01:00+00:00",
  sections: [
    {
      section_id: "SEC-AI-001",
      section_type: "technical_requirements",
      title: "Exigences techniques",
      paragraphs: [
        {
          paragraph_id: "PAR-AI-001",
          text: "The supplier shall deliver enterprise laptops with measurable warranty, delivery, security, and acceptance commitments.",
          evidence_ids: ["EVID-AI-001"],
          evidence_source_ids: ["TPL_IT_HARDWARE"],
          confidence: 0.9,
          origin: "ai",
          needs_review: false
        }
      ],
      requirements: ["Enterprise laptop delivery commitment"],
      evidence_source_ids: ["TPL_IT_HARDWARE"],
      assumptions_used: ["Human review remains required"],
      unresolved_questions: [],
      confidence: 0.9,
      review: {
        quality_score: 92,
        issues: [],
        critic_issues: [],
        strengths: ["Measurable and evidence-aware"],
        rewrite_required: false,
        confidence: 0.91
      }
    }
  ],
  quality_dashboard: {
    session_id: "SESSION-BACKEND",
    overall_score: 91,
    generated_at: "2026-07-30T00:01:00+00:00",
    scores: [{ dimension: "Technical Quality", score: 92, explanation: "Clear measurable requirements." }]
  },
  evidence: [
    {
      evidence_id: "EVID-AI-001",
      source_id: "TPL_IT_HARDWARE",
      source_type: "SpecificationTemplate",
      source_title: "IT hardware template",
      evidence_summary: "Template supports laptop procurement requirements.",
      confidence: 0.9
    }
  ],
  global_review: { quality_score: 94, ready_for_approval: true, issues: [] },
  metrics: {}
};

/** A finished version, as the server stores it. */
export const specificationRunFixture: AISpecificationRun = {
  generation_id: "GEN-AI-001",
  session_id: "SESSION-BACKEND",
  tender_reference: "AO-2026-001",
  session_revision: 2,
  status: "generated",
  version_number: 1,
  generated_by: "local_user",
  created_at: "2026-07-30T00:01:00+00:00",
  validation_id: null,
  submitted_at: null,
  submitted_by_name: null,
  approved_by_name: null,
  approved_at: null,
  specification: specificationFixture
};

export const aiGenerationJobFixture: AIGenerationJob = {
  job_id: "JOB-AI-001",
  generation_id: "GEN-AI-001",
  session_id: "SESSION-BACKEND",
  status: "completed",
  current_section: null,
  completed_sections: 1,
  total_sections: 1,
  progress_percent: 100,
  started_at: "2026-07-30T00:00:00+00:00",
  updated_at: "2026-07-30T00:01:00+00:00",
  completed_at: "2026-07-30T00:01:00+00:00",
  error_code: null,
  error_message: null,
  retry_count: 0,
  cancellation_requested: false,
  last_successful_step: "final_version_persisted",
  specification: null,
  sections: [{ section_type: "technical_requirements", title: "Exigences techniques" }]
};

export const dashboardFixture: ManagedActionDashboard = {
  total_managed_actions: 3,
  open_actions: 1,
  acknowledged_actions: 1,
  completed_actions: 1,
  dismissed_actions: 0,
  overdue_actions: 1,
  actions_by_priority: { critical: 1, high: 2, medium: 0, low: 0 },
  actions_by_category: { review_validation: 1, record_final_decision: 1 },
  actions_by_assignee: { buyer_1: 2, unassigned: 1 },
  actions_by_role: { buyer: 2, unassigned: 1 },
  actions_by_tender: { "RFP-2026-IT": 2, "RFP-2026-FAC": 1 },
  upcoming_due_actions: []
};

export const actionsFixture: ManagedActionsResponse = {
  actions: [
    {
      action_id: "RFP-2026-IT:review_validation",
      tender_reference: "RFP-2026-IT",
      action_type: "review_validation",
      priority: "high",
      lifecycle_status: "pending_validation",
      state: "open",
      assigned_to: "buyer_1",
      assigned_role: "buyer",
      acknowledged_by: null,
      acknowledged_at: null,
      resolution_note: "",
      created_at: "2026-07-20T09:00:00+00:00",
      updated_at: "2026-07-20T09:00:00+00:00",
      source_pipeline_run_id: "PIPE-001",
      validation_id: "VAL-001",
      metadata: { due_at: "2026-07-21T09:00:00+00:00" },
      sla_status: "warning",
      escalation_level: 0,
      due_at: "2026-07-21T09:00:00+00:00"
    }
  ],
  pagination: { limit: 20, offset: 0, returned: 1, total: 1, has_more: false }
};

const procurementSessionFixture = {
  session_id: "SESSION-BACKEND",
  user_id: "local_user",
  tender_reference: "RFP-2026-DRAFT",
  status: "generation_ready",
  current_stage: "final_validation",
  procurement_category: "IT Equipment",
  procurement_complexity: "medium",
  answered_questions: {},
  skipped_questions: [],
  question_queue: [],
  readiness: 95,
  review_status: "passed",
  generation_allowed: true,
  generation_gate: { generation_allowed: true, blocking_reasons: [] },
  validation_checkpoints: [],
  revision_number: 2,
  created_at: "2026-07-30T00:00:00+00:00",
  updated_at: "2026-07-30T00:00:00+00:00"
};

export const slaFixture: TenderSLAResponse = {
  slas: [
    {
      action_id: "RFP-2026-IT:review_validation",
      tender_reference: "RFP-2026-IT",
      priority: "high",
      action_type: "review_validation",
      sla_policy_id: "SLA_DEFAULT_HIGH",
      created_at: "2026-07-20T09:00:00+00:00",
      due_at: "2026-07-21T09:00:00+00:00",
      status: "warning",
      breached_at: null,
      completed_at: null,
      remaining_seconds: 3600,
      elapsed_seconds: 82800,
      escalation_level: 0
    }
  ],
  summary: {
    total_sla_records: 1,
    healthy: 0,
    warning: 1,
    breached: 0,
    completed: 0,
    average_remaining_hours: 1,
    average_overdue_hours: null,
    highest_escalation_level: 0
  },
  pagination: { limit: 20, offset: 0, returned: 1, total: 1, has_more: false }
};

export function dossier(changes: Partial<Dossier> = {}): Dossier {
  return {
    tender_reference: "RFP-2026-DRAFT",
    title: "Ordinateurs portables",
    owner_user_id: "user-1",
    owner_name: "Development User",
    stage: "drafting",
    lifecycle_status: "intake_started",
    document_status: null,
    session_id: null,
    saved_as_tender: true,
    needs_check: false,
    offer_count: 0,
    next_step: "finish_intake",
    next_role: "buyer",
    action_id: null,
    action_type: null,
    due_at: null,
    late: false,
    created_at: "2026-07-24T15:20:00+00:00",
    updated_at: "2026-07-24T16:20:00+00:00",
    ...changes
  };
}

const stageCounts = { drafting: 1, offers_expected: 2, evaluation: 0, validation: 1, awarded: 0, cancelled: 1 };

export const dossiersFixture: DossierList = {
  dossiers: [dossier()],
  stage_counts: stageCounts,
  owners: [
    { user_id: "user-1", name: "Development User" },
    { user_id: "user-2", name: "Autre Personne" }
  ],
  total_dossiers: 5,
  pagination: { limit: 20, offset: 0, returned: 1, total: 1, has_more: false }
};

export function homeTask(changes: Partial<HomeTask> = {}): HomeTask {
  return {
    id: "resume_interview:AO-2026-001",
    kind: "resume_interview",
    title: "Ordinateurs portables",
    tender_reference: "AO-2026-001",
    session_id: "S1",
    validation_id: null,
    saved_as_tender: false,
    due_at: null,
    late: false,
    since: "2026-07-24T16:20:00+00:00",
    ...changes
  };
}

export const homeFixture: Home = {
  tasks: [homeTask()],
  task_total: 1,
  done_today: [],
  unavailable: [],
  stages: { team: stageCounts, mine: { ...stageCounts, offers_expected: 0, validation: 0 } },
  upcoming: { team: [], mine: [] },
  late: { team: 0, mine: 0 },
  decisions: { count: 0, supplier_choices: 0, amount: null }
};

export const tendersFixture: TenderRegistryResponse = {
  tenders: [
    {
      tender_reference: "RFP-2026-DRAFT",
      lifecycle_status: "intake_started",
      latest_pipeline_run_id: "PIPE-DRAFT",
      pipeline_run_count: 1,
      supplier_count: 0,
      best_supplier_name: null,
      validation_status: null,
      final_decision_status: null,
      selected_supplier_name: null,
      created_at: "2026-07-24T15:20:00+00:00",
      updated_at: "2026-07-24T16:20:00+00:00",
      warning_count: 0
    },
    {
      tender_reference: "RFP-2026-RUNTIME-UI",
      lifecycle_status: "intake_started",
      latest_pipeline_run_id: "PIPE-RUNTIME",
      pipeline_run_count: 1,
      supplier_count: 0,
      best_supplier_name: null,
      validation_status: null,
      final_decision_status: null,
      selected_supplier_name: null,
      created_at: "2026-07-23T18:17:00+00:00",
      updated_at: "2026-07-23T19:17:00+00:00",
      warning_count: 0
    }
  ],
  pagination: { limit: 20, offset: 0, returned: 2, total: 2, has_more: false }
};

export const tenderLifecycleFixture: TenderLifecycleSummary = {
  tender_reference: "RFP-2026-DRAFT",
  lifecycle_status: "pending_validation",
  latest_pipeline_run_id: "PIPE-DRAFT",
  pipeline_run_count: 1,
  supplier_count: 2,
  best_supplier_name: "Alpha Supplies",
  validation_id: "VAL-001",
  validation_status: "pending",
  final_decision_status: null,
  selected_supplier_name: null,
  created_at: "2026-07-24T15:20:00+00:00",
  updated_at: "2026-07-24T16:20:00+00:00",
  warning_count: 1,
  warnings: ["manual_assignment_required"]
};

export const supplierResponsesFixture: GmailSupplierResponseListResponse = {
  tender_reference: "RFP-2026-DRAFT",
  responses: [
    {
      response_id: "GSR-ALPHA",
      message_id: "MSG-ALPHA",
      supplier_classification: {
        message_id: "MSG-ALPHA",
        is_supplier_email: true,
        confidence: 0.9,
        matched_rules: ["subject_keyword_match", "attachment_keyword_match"],
        matched_keywords: ["offer", "quotation"]
      },
      extracted_fields: [
        { field: "supplier_name", value: "Alpha Supplies", confidence: 0.9, source_type: "message", source_attachment_id: null, evidence: "Supplier: Alpha Supplies" },
        { field: "supplier_email", value: "sales@alpha.example", confidence: 0.9, source_type: "message", source_attachment_id: null, evidence: "From header" },
        { field: "quotation_reference", value: "Q-ALPHA-2026", confidence: 0.8, source_type: "attachment", source_attachment_id: "ATT-ALPHA", evidence: "Quotation: Q-ALPHA-2026" },
        { field: "tender_reference", value: "RFP-2026-DRAFT", confidence: 0.95, source_type: "attachment", source_attachment_id: "ATT-ALPHA", evidence: "Tender: RFP-2026-DRAFT" },
        { field: "total_price", value: 1000, confidence: 0.9, source_type: "attachment", source_attachment_id: "ATT-ALPHA", evidence: "Total: 1000 MAD" },
        { field: "currency", value: "MAD", confidence: 0.9, source_type: "attachment", source_attachment_id: "ATT-ALPHA", evidence: "Total: 1000 MAD" },
        { field: "delivery_lead_time", value: "10 days", confidence: 0.75, source_type: "attachment", source_attachment_id: "ATT-ALPHA", evidence: "Delivery: 10 days" },
        { field: "warranty", value: "36 months", confidence: 0.75, source_type: "attachment", source_attachment_id: "ATT-ALPHA", evidence: "Warranty: 36 months" }
      ],
      missing_fields: [],
      warnings: [],
      extraction_status: "completed",
      created_at: "2026-07-24T16:00:00+00:00",
      source_message_id: "MSG-ALPHA",
      source_attachment_ids: ["ATT-ALPHA"],
      sources: [
        { source_type: "message", attachment_id: null, filename: null, mime_type: null, extraction_status: "completed", warning_count: 0 },
        { source_type: "attachment", attachment_id: "ATT-ALPHA", filename: "technical_offer.pdf", mime_type: "application/pdf", extraction_status: "completed", warning_count: 0 }
      ],
      tender_resolution_status: "resolved",
      resolved_tender_reference: "RFP-2026-DRAFT",
      tender_resolution_evidence: ["Exact tender reference match"],
      tender_resolution_warnings: [],
      candidate_tender_references: ["RFP-2026-DRAFT"],
      requires_human_tender_assignment: false,
      processing_run_id: "GIP-001",
      manual_assignment: null
    },
    {
      response_id: "GSR-BETA",
      message_id: "MSG-BETA",
      supplier_classification: {
        message_id: "MSG-BETA",
        is_supplier_email: true,
        confidence: 0.72,
        matched_rules: ["snippet_keyword_match"],
        matched_keywords: ["proposal"]
      },
      extracted_fields: [
        { field: "supplier_name", value: "Beta Group", confidence: 0.8, source_type: "message", source_attachment_id: null, evidence: "Supplier: Beta Group" },
        { field: "supplier_email", value: "offers@beta.example", confidence: 0.8, source_type: "message", source_attachment_id: null, evidence: "From header" },
        { field: "total_price", value: 1200, confidence: 0.8, source_type: "attachment", source_attachment_id: "ATT-BETA", evidence: "Total: 1200 MAD" },
        { field: "currency", value: "MAD", confidence: 0.8, source_type: "attachment", source_attachment_id: "ATT-BETA", evidence: "Total: 1200 MAD" }
      ],
      missing_fields: ["tender_reference", "delivery_lead_time", "warranty"],
      warnings: ["Tender reference was not found in the supplier response."],
      extraction_status: "completed_with_warnings",
      created_at: "2026-07-24T16:05:00+00:00",
      source_message_id: "MSG-BETA",
      source_attachment_ids: ["ATT-BETA"],
      sources: [
        { source_type: "attachment", attachment_id: "ATT-BETA", filename: "commercial_offer.xlsx", mime_type: "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", extraction_status: "completed", warning_count: 1 }
      ],
      tender_resolution_status: "ambiguous",
      resolved_tender_reference: null,
      tender_resolution_evidence: ["Supplier mentioned several references"],
      tender_resolution_warnings: ["Human assignment is required."],
      candidate_tender_references: ["RFP-2026-DRAFT", "RFP-2026-RUNTIME-UI"],
      requires_human_tender_assignment: true,
      processing_run_id: "GIP-001",
      manual_assignment: null
    }
  ],
  pagination: { limit: 100, offset: 0, returned: 2, total: 2, has_more: false }
};

export const supplierEvaluationsFixture: GmailSupplierEvaluationListResponse = {
  tender_reference: "RFP-2026-DRAFT",
  evaluations: [
    {
      evaluation_id: "GSE-ALPHA",
      response_id: "GSR-ALPHA",
      message_id: "MSG-ALPHA",
      supplier_name: "Alpha Supplies",
      supplier_email: "sales@alpha.example",
      tender_reference: "RFP-2026-DRAFT",
      total_score: 86,
      maximum_score: 100,
      normalized_score: 86,
      mandatory_failures: [],
      missing_information: [],
      warnings: [],
      evaluation_status: "completed",
      matrix_id: "MATRIX-RFP-2026-DRAFT",
      matrix_version: "v1",
      configuration_hash: "hidden-from-ui",
      evaluated_at: "2026-07-24T16:10:00+00:00",
      created_at: "2026-07-24T16:10:00+00:00",
      updated_at: "2026-07-24T16:10:00+00:00",
      criterion_results: [
        { criterion_id: "total_price", criterion_name: "Commercial price", criterion_type: "maximum_threshold", weight: 35, raw_value: 1000, score: 33, maximum_score: 35, passed: true, mandatory: true, evidence_field: "total_price", explanation: "Price is within the tender budget." },
        { criterion_id: "attachment_evidence_presence", criterion_name: "Attachment evidence presence", criterion_type: "presence_required", weight: 20, raw_value: ["ATT-ALPHA"], score: 20, maximum_score: 20, passed: true, mandatory: false, evidence_field: "source_attachment_ids", explanation: "Supplier provided attachment evidence; this does not establish technical compliance." }
      ]
    },
    {
      evaluation_id: "GSE-BETA",
      response_id: "GSR-BETA",
      message_id: "MSG-BETA",
      supplier_name: "Beta Group",
      supplier_email: "offers@beta.example",
      tender_reference: "RFP-2026-DRAFT",
      total_score: 62,
      maximum_score: 100,
      normalized_score: 62,
      mandatory_failures: ["delivery_lead_time"],
      missing_information: ["delivery_lead_time", "warranty"],
      warnings: ["Evaluation completed with missing information."],
      evaluation_status: "completed_with_warnings",
      matrix_id: "MATRIX-RFP-2026-DRAFT",
      matrix_version: "v1",
      configuration_hash: "hidden-from-ui",
      evaluated_at: "2026-07-24T16:12:00+00:00",
      created_at: "2026-07-24T16:12:00+00:00",
      updated_at: "2026-07-24T16:12:00+00:00",
      criterion_results: [
        { criterion_id: "total_price", criterion_name: "Commercial price", criterion_type: "maximum_threshold", weight: 35, raw_value: 1200, score: 26, maximum_score: 35, passed: true, mandatory: true, evidence_field: "total_price", explanation: "Price is within the comparable range." },
        { criterion_id: "delivery_lead_time", criterion_name: "Delivery lead time", criterion_type: "duration_lower_is_better", weight: 15, raw_value: null, score: 0, maximum_score: 15, passed: false, mandatory: true, evidence_field: "delivery_lead_time", explanation: "Delivery lead time is mandatory and missing." }
      ]
    }
  ],
  pagination: { limit: 100, offset: 0, returned: 2, total: 2, has_more: false }
};

export const supplierComparisonFixture: GmailSupplierComparison = {
  comparison_id: "GSC-DRAFT",
  tender_reference: "RFP-2026-DRAFT",
  evaluation_ids: ["GSE-ALPHA", "GSE-BETA"],
  evaluation_source_hash: "hash-not-rendered",
  ranked_suppliers: [
    {
      rank: 1,
      evaluation_id: "GSE-ALPHA",
      response_id: "GSR-ALPHA",
      supplier_name: "Alpha Supplies",
      supplier_email: "sales@alpha.example",
      normalized_score: 86,
      mandatory_failure_count: 0,
      total_price: 1000,
      currency: "MAD",
      delivery_days: 10,
      warranty_months: 36,
      response_completeness_score: 100,
      ranking_reason: "Highest normalized score with no mandatory failures."
    },
    {
      rank: 2,
      evaluation_id: "GSE-BETA",
      response_id: "GSR-BETA",
      supplier_name: "Beta Group",
      supplier_email: "offers@beta.example",
      normalized_score: 62,
      mandatory_failure_count: 1,
      total_price: 1200,
      currency: "MAD",
      delivery_days: null,
      warranty_months: null,
      response_completeness_score: 70,
      ranking_reason: "Mandatory failure ranks below compliant responses."
    }
  ],
  winner: null,
  ranking_reason: "Suppliers ranked by normalized score, mandatory failures, commercial price, delivery, and warranty.",
  comparison_warnings: [],
  comparison_timestamp: "2026-07-24T16:15:00+00:00",
  created_at: "2026-07-24T16:15:00+00:00",
  updated_at: "2026-07-24T16:15:00+00:00"
};

export const awardRecommendationFixture: GmailAwardRecommendation = {
  recommendation_id: "GAR-DRAFT",
  comparison_id: "GSC-DRAFT",
  tender_reference: "RFP-2026-DRAFT",
  recommended_supplier: "Alpha Supplies",
  recommended_evaluation_id: "GSE-ALPHA",
  recommendation_status: "supported",
  recommendation_summary: "Alpha Supplies can be put forward for human validation as decision support.",
  recommendation_reasons: ["Ranked first with no mandatory failures.", "Evaluation status is completed."],
  recommendation_warnings: [],
  blocked_reasons: [],
  requires_human_validation: true,
  created_at: "2026-07-24T16:16:00+00:00",
  updated_at: "2026-07-24T16:16:00+00:00"
};

export const validationRecordFixture: ValidationRecord = {
  validation_id: "VAL-001",
  request: {
    target_id: "GAR-DRAFT",
    validation_type: "eva_central_orchestration_checkpoint",
    requested_by: "procurement",
    summary: "Human validation required before final supplier decision.",
    metadata: { workflow_id: "EVA-WF-001", recommendation_id: "GAR-DRAFT" }
  },
  status: "pending",
  decision: null,
  created_at: "2026-07-24T16:17:00+00:00",
  updated_at: "2026-07-24T16:17:00+00:00"
};

export const workflowFixture: EVACentralWorkflowState = {
  workflow_id: "EVA-WF-001",
  tender_reference: "RFP-2026-DRAFT",
  status: "awaiting_award_validation",
  current_stage: "human_validation",
  supplier_response_ids: ["GSR-ALPHA", "GSR-BETA"],
  evaluation_ids: ["GSE-ALPHA", "GSE-BETA"],
  comparison_id: "GSC-DRAFT",
  recommendation_id: "GAR-DRAFT",
  human_validation_id: "VAL-001",
  human_validation_status: "pending",
  blocking_reasons: ["Human validation status is pending; workflow cannot complete."],
  warnings: [],
  created_at: "2026-07-24T16:00:00+00:00",
  updated_at: "2026-07-24T16:17:00+00:00"
};

export const workflowEventsFixture: EVAWorkflowEventsResponse = {
  events: [
    {
      event_id: "WF-EVT-001",
      workflow_id: "EVA-WF-001",
      agent_name: "supplier_evaluation_agent",
      stage: "supplier_evaluation",
      status: "completed",
      sequence: 1,
      started_at: "2026-07-24T16:11:00+00:00",
      completed_at: "2026-07-24T16:12:00+00:00",
      warnings: [],
      errors: []
    },
    {
      event_id: "WF-EVT-002",
      workflow_id: "EVA-WF-001",
      agent_name: "human_validation_agent",
      stage: "human_validation",
      status: "completed",
      sequence: 2,
      started_at: "2026-07-24T16:17:00+00:00",
      completed_at: "2026-07-24T16:17:00+00:00",
      warnings: [],
      errors: []
    }
  ]
};

export const tenderTraceFixture: TenderLifecycleTrace = {
  summary: tenderLifecycleFixture,
  pipeline_runs: [
    {
      pipeline_run_id: "PIPE-DRAFT",
      tender_reference: "RFP-2026-DRAFT",
      status: "completed",
      supplier_count: 2,
      best_supplier_name: "Alpha Supplies",
      validation_id: "VAL-001",
      generated_specification_snapshot: {
        title: "Cybersecurity Monitoring Procurement",
        version: "1.0",
        generated_at: "2026-07-24T15:30:00+00:00",
        sections: [
          { title: "Context and objectives", text: "Acquire a managed cybersecurity monitoring and response service." },
          { title: "Evaluation criteria", text: "Technical quality, commercial price, delivery readiness, and support." }
        ]
      }
    }
  ],
  pipeline_events: [
    {
      pipeline_event_id: "PIPE-EVT-001",
      pipeline_run_id: "PIPE-DRAFT",
      event_type: "generated_tender_saved",
      created_at: "2026-07-24T15:30:00+00:00",
      sequence: 1,
      payload: { metadata: { workflow_id: "EVA-WF-001" } }
    },
    {
      pipeline_event_id: "PIPE-EVT-002",
      pipeline_run_id: "PIPE-DRAFT",
      event_type: "ranking_completed",
      created_at: "2026-07-24T16:15:00+00:00",
      sequence: 2,
      payload: { comparison_id: "GSC-DRAFT" }
    }
  ],
  ranking_snapshot: supplierComparisonFixture,
  award_recommendation_snapshot: awardRecommendationFixture,
  validation_record: validationRecordFixture,
  final_decision: null
};

export const actionAuditFixture: TenderActionAuditTimeline = {
  action_id: "RFP-2026-IT:review_validation",
  tender_reference: "RFP-2026-IT",
  events: [
    {
      audit_event_id: "AUD-001",
      action_id: "RFP-2026-IT:review_validation",
      tender_reference: "RFP-2026-IT",
      event_type: "action_generated",
      performed_by: "system",
      performed_role: null,
      created_at: "2026-07-20T09:00:00+00:00",
      sequence: 1,
      payload: { lifecycle_status: "pending_validation" }
    },
    {
      audit_event_id: "AUD-002",
      action_id: "RFP-2026-IT:review_validation",
      tender_reference: "RFP-2026-IT",
      event_type: "action_acknowledged",
      performed_by: "buyer_1",
      performed_role: "buyer",
      created_at: "2026-07-20T10:00:00+00:00",
      sequence: 2,
      payload: { old_state: "open", new_state: "acknowledged" }
    }
  ]
};

export const tenderAuditFixture: TenderAuditResponse = {
  tender_reference: "RFP-2026-IT",
  timelines: [
    actionAuditFixture,
    {
      action_id: "RFP-2026-IT:record_final_decision",
      tender_reference: "RFP-2026-IT",
      events: []
    }
  ]
};

export const actionItem: ActionItem = {
  action_id: "RFP-2026-IT:review_validation",
  action_type: "review_validation",
  tender_reference: "RFP-2026-IT",
  title: "Ordinateurs portables",
  owner_name: "Development User",
  priority: "high",
  state: "open",
  open: true,
  assigned_to: null,
  assigned_name: null,
  assigned_role: "validator",
  validation_id: "VAL-001",
  resolution_note: "",
  created_at: "2026-07-20T09:00:00+00:00",
  updated_at: "2026-07-20T10:00:00+00:00",
  due_at: "2026-07-21T09:00:00+00:00",
  late: true,
  completed_at: null,
  escalation_level: 2,
  mine: true
};

export function actionList(actions: ActionItem[]): ActionList {
  const todo = actions.filter((action) => action.open);
  return {
    actions,
    todo_count: todo.length,
    late_count: todo.filter((action) => action.late).length,
    people: [
      { user_id: "user-1", name: "Development User" },
      { user_id: "user-2", name: "Collègue Test" }
    ],
    pagination: { limit: 20, offset: 0, returned: actions.length, total: actions.length, has_more: false }
  };
}

export function mockFetch() {
  let written = false;
  globalThis.fetch = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input);
    const method = init?.method ?? "GET";
    if (url.includes("/eva/analyze-need") && method === "POST") {
      return response({
        ...aiResponseFixture,
        metadata: {
          ...aiResponseFixture.metadata,
          request_id: "REQ-ANALYSIS-001",
          operation: "analyze_purchasing_need",
          prompt_type: "purchasing_need_analysis"
        },
        generated_text: "EVA analysis: the request is complete enough to draft a specification."
      });
    }
    if (url.includes("/home?")) {
      return response(homeFixture);
    }
    if (url.includes("/tenders/actions/overview")) {
      return response(actionList([actionItem]));
    }
    if (url.includes("/tenders/overview")) {
      return response(dossiersFixture);
    }
    if (url.endsWith("/procurement/drafts")) {
      return response({ drafts: [] });
    }
    if (url.endsWith("/procurement/sessions") && method === "POST") {
      return response({
        session: procurementSessionFixture,
        next_question_id: null,
        next_question: null,
        agents_run: [],
        audit_events: []
      });
    }
    if (url.includes("/procurement/sessions/SESSION-BACKEND/answers") && method === "PATCH") {
      return response({
        session: procurementSessionFixture,
        next_question_id: null,
        next_question: null,
        agents_run: ["need_analysis"],
        audit_events: []
      });
    }
    if (url.includes("/procurement/sessions/SESSION-BACKEND/skip") && method === "POST") {
      return response({
        session: procurementSessionFixture,
        next_question_id: null,
        next_question: null,
        agents_run: ["clarification"],
        audit_events: []
      });
    }
    if (url.endsWith("/SESSION-BACKEND/ai/generations")) {
      if (method === "POST") written = true;
      return response(method === "POST" ? aiGenerationJobFixture : { job: written ? aiGenerationJobFixture : null });
    }
    if (url.includes("/SESSION-BACKEND/ai/specifications?")) {
      return response({ specifications: written ? [specificationRunFixture] : [] });
    }
    if (url.endsWith("/ai/specifications/GEN-AI-001")) {
      return response(specificationRunFixture);
    }
    if (url.includes("/tenders/generated-specification") && method === "POST") {
      return response({
        tender_reference: "RFP-2026-DRAFT",
        pipeline_run_id: "PIPE-GENERATED-001",
        synced_action_count: 1,
        pipeline_run: {
          pipeline_run_id: "PIPE-GENERATED-001",
          tender_reference: "RFP-2026-DRAFT",
          status: "started"
        }
      });
    }
    if (url.includes("/tenders/actions/managed/dashboard")) {
      return response(dashboardFixture);
    }
    if (url.includes("/tenders/RFP-MISSING/")) {
      return response({ detail: "Tender not found" }, 404);
    }
    if (url.includes("/tenders/RFP-2026-DRAFT/lifecycle")) {
      return response(tenderLifecycleFixture);
    }
    if (url.includes("/tenders/RFP-2026-DRAFT/trace")) {
      return response(tenderTraceFixture);
    }
    if (url.includes("/tenders/RFP-2026-DRAFT/gmail/supplier-responses")) {
      return response(supplierResponsesFixture);
    }
    if (url.includes("/tenders/RFP-2026-DRAFT/gmail/supplier-evaluations")) {
      return response(supplierEvaluationsFixture);
    }
    if (url.includes("/tenders/RFP-2026-DRAFT/gmail/latest-comparison")) {
      return response(supplierComparisonFixture);
    }
    if (url.includes("/tenders/RFP-2026-DRAFT/gmail/recommendation")) {
      return response(awardRecommendationFixture);
    }
    if (url.includes("/tenders/RFP-2026-DRAFT/audit")) {
      return response({
        tender_reference: "RFP-2026-DRAFT",
        timelines: [
          {
            action_id: "RFP-2026-DRAFT:review_validation",
            tender_reference: "RFP-2026-DRAFT",
            events: [
              {
                audit_event_id: "AUD-DRAFT-001",
                action_id: "RFP-2026-DRAFT:review_validation",
                tender_reference: "RFP-2026-DRAFT",
                event_type: "action_generated",
                performed_by: "system",
                performed_role: null,
                created_at: "2026-07-24T16:17:00+00:00",
                sequence: 1,
                payload: { validation_id: "VAL-001" }
              }
            ]
          }
        ]
      });
    }
    if (url.includes("/integrations/gmail/supplier-responses/GSR-BETA/assign-tender") && method === "POST") {
      return response({
        response: {
          ...supplierResponsesFixture.responses[1],
          tender_resolution_status: "resolved",
          resolved_tender_reference: "RFP-2026-DRAFT",
          requires_human_tender_assignment: false,
          manual_assignment: {
            assigned_by: "procurement.assignee",
            assigned_at: "2026-07-24T16:30:00+00:00",
            reason: "Manual procurement review from Tender Workspace."
          }
        },
        tender_resolution: {
          tender_reference: "RFP-2026-DRAFT",
          status: "resolved",
          evidence: ["Manual assignment"]
        }
      });
    }
    if (url.includes("/validation/VAL-001/decision") && method === "POST") {
      return response({
        ...validationRecordFixture,
        status: "approved",
        decision: {
          status: "approved",
          decided_by: "procurement.reviewer",
          comments: "Approved after procurement review.",
          changes_requested: [],
          metadata: { source: "tender_workspace" },
          decided_at: "2026-07-24T16:35:00+00:00"
        },
        updated_at: "2026-07-24T16:35:00+00:00"
      });
    }
    if (url.includes("/validation/VAL-001")) {
      return response(validationRecordFixture);
    }
    if (url.includes("/eva/workflows/EVA-WF-001/events")) {
      return response(workflowEventsFixture);
    }
    if (url.includes("/eva/workflows/EVA-WF-001/resume") && method === "POST") {
      return response({
        ...workflowFixture,
        status: "completed",
        human_validation_status: "approved",
        updated_at: "2026-07-24T16:36:00+00:00"
      });
    }
    if (url.includes("/eva/workflows/EVA-WF-001")) {
      return response(workflowFixture);
    }
    if (url.includes("/tenders/actions/managed/sla")) {
      return response(slaFixture);
    }
    if (url.includes("/tenders/actions/managed/RFP-2026-IT%3Areview_validation/audit")) {
      return response(actionAuditFixture);
    }
    if (url.includes("/tenders/actions/managed/RFP-2026-IT%3Areview_validation/sla")) {
      return response(slaFixture.slas[0]);
    }
    if (
      url.includes("/tenders/actions/managed/RFP-2026-IT%3Areview_validation/") &&
      method === "POST"
    ) {
      return response({
        ...actionsFixture.actions[0],
        state: url.includes("/resolve")
          ? "resolved"
          : url.includes("/dismiss")
            ? "dismissed"
            : url.includes("/start")
              ? "in_progress"
              : url.includes("/acknowledge")
                ? "acknowledged"
                : actionsFixture.actions[0].state,
        updated_at: "2026-07-20T11:00:00+00:00"
      });
    }
    if (url.includes("/tenders/actions/managed/RFP-2026-IT%3Areview_validation")) {
      return response(actionsFixture.actions[0]);
    }
    if (url.includes("/tenders/actions/managed/missing/audit")) {
      return response({ detail: "Action not found" }, 404);
    }
    if (url.includes("/tenders/actions/managed/missing")) {
      return response({ detail: "Action not found" }, 404);
    }
    if (url.includes("/tenders/actions/managed")) {
      return response(actionsFixture);
    }
    if (url.includes("/tenders/RFP-2026-IT/audit")) {
      return response(tenderAuditFixture);
    }
    if (url.includes("/tenders/RFP-MISSING/audit")) {
      return response({ detail: "Tender audit not found" }, 404);
    }
    if (url.includes("/tenders")) {
      return response(tendersFixture);
    }
    return response({}, 404);
  }) as typeof fetch;
}

function response(data: unknown, status = 200): Response {
  return {
    ok: status >= 200 && status < 300,
    status,
    json: async () => ({ status: status === 200 ? "ok" : "error", data })
  } as Response;
}
