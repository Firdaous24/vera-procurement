import type {
  ManagedActionDashboard,
  ManagedActionsResponse,
  AIGenerationJob,
  EVAAIResponse,
  TenderActionAuditTimeline,
  TenderAuditResponse,
  TenderSLAResponse,
  TenderRegistryResponse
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
  specification: {
    session_id: "SESSION-BACKEND",
    tender_reference: "RFP-2026-DRAFT",
    generation_id: "GEN-AI-001",
    version_number: 1,
    status: "generated",
    generated_at: "2026-07-30T00:01:00+00:00",
    sections: [
      {
        section_id: "SEC-AI-001",
        section_type: "technical_requirements",
        title: "Technical Requirements",
        paragraphs: [
          {
            paragraph_id: "PAR-AI-001",
            text: "The supplier shall deliver enterprise laptops with measurable warranty, delivery, security, and acceptance commitments.",
            evidence_ids: ["EVID-AI-001"],
            evidence_source_ids: ["TPL_IT_HARDWARE"],
            confidence: 0.9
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
  }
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

export function mockFetch() {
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
    if (url.includes("/eva/generate-specification") && method === "POST") {
      return response(aiResponseFixture);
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
    if (url.includes("/procurement/sessions/SESSION-BACKEND/ai/generations") && method === "POST") {
      return response(aiGenerationJobFixture);
    }
    if (url.includes("/procurement/sessions/SESSION-BACKEND/ai/specifications/GEN-AI-001/sections/SEC-AI-001/review") && method === "POST") {
      return response({
        decision_id: "DEC-AI-001",
        generation_id: "GEN-AI-001",
        section_id: "SEC-AI-001",
        reviewer_id: "local_reviewer",
        decision: "approve",
        comments: "Section reviewed and approved from the Procurement Assistant.",
        reviewed_at: "2026-07-30T00:02:00+00:00",
        specification_version: 1
      });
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
