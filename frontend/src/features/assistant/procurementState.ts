import type { DiscoveryAnswers, QuestionId, StageId } from "./interviewDiscovery";
import type {
  ClauseRecommendation,
  ConsultantIssue,
  ProcurementAssumption,
  QualitySection
} from "./procurementConsultant";

export type AgentName =
  | "need_analysis"
  | "knowledge_retrieval"
  | "clarification"
  | "requirement_writer"
  | "risk_analysis"
  | "evaluation"
  | "clause_recommendation"
  | "quality_review"
  | "specification_assembly";

export type EvidenceMetadata = {
  sourceIds: string[];
  sourceType: string;
  sourceTitle: string;
  retrievalScore: number;
  evidenceSummary: string;
  agentName: AgentName;
  generatedAt: string;
  confidence: number;
};

export type RequirementStatus = "draft" | "confirmed" | "modified" | "superseded" | "rejected";
export type RequirementPriority = "critical" | "high" | "medium" | "low";

export type ManagedRequirement = {
  id: string;
  title: string;
  statement: string;
  category: string;
  priority: RequirementPriority;
  mandatory: boolean;
  status: RequirementStatus;
  sourceQuestionIds: QuestionId[];
  sourceIds: string[];
  confidence: number;
  revision: number;
  createdByAgent: AgentName;
  createdAt: string;
  updatedAt: string;
  evidence: EvidenceMetadata[];
};

export type RiskStatus = "identified" | "accepted" | "mitigated" | "closed" | "superseded";
export type RiskCategory = "business" | "technical" | "commercial" | "supplier" | "legal" | "operational" | "delivery";

export type ManagedRisk = {
  id: string;
  category: RiskCategory;
  title: string;
  description: string;
  cause: string;
  consequence: string;
  probability: "low" | "medium" | "high";
  impact: "low" | "medium" | "high";
  severity: "low" | "medium" | "high" | "critical";
  mitigation: string;
  owner: string;
  status: RiskStatus;
  sourceQuestionIds: QuestionId[];
  sourceIds: string[];
  confidence: number;
  revision: number;
  evidence: EvidenceMetadata[];
};

export type AgentExecutionRecord = {
  executionId: string;
  sessionId: string;
  agentName: AgentName;
  startedAt: string;
  completedAt: string;
  durationMs: number;
  status: "completed" | "failed" | "skipped";
  fallbackUsed: boolean;
  provider?: string;
  model?: string;
  sourceCount: number;
  validationErrors: string[];
  tokenUsage?: Record<string, unknown>;
  errorSummary?: string;
};

export type HumanValidationCheckpoint = {
  id: string;
  label: string;
  status: "pending" | "confirmed" | "not_required";
  blocking: boolean;
};

export type ProcurementSharedState = {
  sessionId: string;
  tenderReference: string;
  currentStage: StageId | "not_started" | "completed";
  questionQueue: QuestionId[];
  answeredQuestions: DiscoveryAnswers;
  skippedQuestions: QuestionId[];
  procurementCategory: string;
  procurementComplexity: "low" | "medium" | "high";
  businessContext: string;
  currentSituation: string;
  scope: string;
  functionalRequirements: string;
  technicalRequirements: string;
  securityRequirements: string;
  operationalRequirements: string;
  commercialRequirements: string;
  executionPlan: string;
  supplierEvaluation: string;
  risks: ManagedRisk[];
  assumptions: ProcurementAssumption[];
  recommendedClauses: ClauseRecommendation[];
  draftedRequirements: ManagedRequirement[];
  contradictions: ConsultantIssue[];
  missingInformation: ConsultantIssue[];
  retrievedEvidence: EvidenceMetadata[];
  qualityScores: QualitySection[];
  overallReadiness: number;
  reviewStatus: "not_started" | "in_progress" | "blocked" | "passed";
  generationAllowed: boolean;
  validationCheckpoints: HumanValidationCheckpoint[];
  revisionNumber: number;
  createdAt: string;
  updatedAt: string;
  executionLog: AgentExecutionRecord[];
  conversationMessages?: ProcurementConversationMessage[];
};

export type ProcurementConversationMessage = {
  id: string;
  role: "assistant" | "user" | "system";
  text: string;
};

const STORAGE_KEY = "eva.procurementAssistant.state.v1";
export const PROCUREMENT_SYNC_KEY = "eva.procurementAssistant.sync.v1";
export const PROCUREMENT_STORAGE_KEYS = [STORAGE_KEY, PROCUREMENT_SYNC_KEY];

export function createInitialProcurementState(sessionId: string = crypto.randomUUID()): ProcurementSharedState {
  const now = new Date().toISOString();
  return {
    sessionId,
    // Assigned by the server when the first answer is saved.
    tenderReference: "",
    currentStage: "not_started",
    questionQueue: [],
    answeredQuestions: {},
    skippedQuestions: [],
    procurementCategory: "unknown",
    procurementComplexity: "medium",
    businessContext: "",
    currentSituation: "",
    scope: "",
    functionalRequirements: "",
    technicalRequirements: "",
    securityRequirements: "",
    operationalRequirements: "",
    commercialRequirements: "",
    executionPlan: "",
    supplierEvaluation: "",
    risks: [],
    assumptions: [],
    recommendedClauses: [],
    draftedRequirements: [],
    contradictions: [],
    missingInformation: [],
    retrievedEvidence: [],
    qualityScores: [],
    overallReadiness: 0,
    reviewStatus: "not_started",
    generationAllowed: false,
    validationCheckpoints: defaultValidationCheckpoints(),
    revisionNumber: 1,
    createdAt: now,
    updatedAt: now,
    executionLog: []
  };
}

export function defaultValidationCheckpoints(): HumanValidationCheckpoint[] {
  return [
    { id: "scope_confirmation", label: "Scope confirmation", status: "pending", blocking: true },
    { id: "technical_confirmation", label: "Technical requirements confirmation", status: "pending", blocking: true },
    { id: "commercial_confirmation", label: "Commercial confirmation", status: "pending", blocking: true },
    { id: "evaluation_confirmation", label: "Evaluation matrix confirmation", status: "pending", blocking: true },
    { id: "assumptions_confirmation", label: "Assumptions confirmation", status: "pending", blocking: true },
    { id: "final_review", label: "Final procurement review", status: "pending", blocking: true }
  ];
}

export function saveProcurementState(state: ProcurementSharedState): void {
  try {
    localStorage.setItem(STORAGE_KEY, JSON.stringify(state));
  } catch {
    // Storage is best-effort; the in-memory interview remains usable.
  }
}

export function loadProcurementState(): ProcurementSharedState | null {
  try {
    const raw = localStorage.getItem(STORAGE_KEY);
    if (!raw) return null;
    const parsed = JSON.parse(raw) as ProcurementSharedState;
    return parsed?.sessionId && parsed?.answeredQuestions ? parsed : null;
  } catch {
    return null;
  }
}

export function clearProcurementState(): void {
  try {
    PROCUREMENT_STORAGE_KEYS.forEach((key) => localStorage.removeItem(key));
  } catch {
    // Ignore unavailable storage.
  }
}
