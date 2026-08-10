import type { EVAAIResponse } from "../../types/api";
import {
  buildConsultantInsights,
  type ConsultantInsights,
  type DraftRequirement,
  type ProcurementRisk
} from "./procurementConsultant";
import {
  getQuestion,
  validateDiscoveryReadiness,
  type DiscoveryAnswers,
  type QuestionId
} from "./interviewDiscovery";
import { runLLMProcurementConsultant, type LLMConsultantResult } from "./consultantAgents";
import type {
  AgentExecutionRecord,
  AgentName,
  EvidenceMetadata,
  ManagedRequirement,
  ManagedRisk,
  ProcurementSharedState,
  RiskCategory
} from "./procurementState";

export type OrchestrationAction = "answer_submitted" | "answer_edited" | "stage_validated" | "review_requested";

export type GenerationGateResult = {
  allowed: boolean;
  blockingReasons: string[];
};

export type OrchestrationResult = {
  state: ProcurementSharedState;
  insights: ConsultantInsights;
  llmSource: LLMConsultantResult["source"];
  gate: GenerationGateResult;
};

export const AGENT_DEPENDENCIES: Record<AgentName, AgentName[]> = {
  need_analysis: [],
  knowledge_retrieval: ["need_analysis"],
  clarification: ["need_analysis", "knowledge_retrieval"],
  requirement_writer: ["need_analysis", "knowledge_retrieval"],
  risk_analysis: ["need_analysis", "requirement_writer"],
  evaluation: ["need_analysis", "risk_analysis"],
  clause_recommendation: ["knowledge_retrieval", "risk_analysis"],
  quality_review: ["requirement_writer", "risk_analysis", "evaluation", "clause_recommendation"],
  specification_assembly: ["quality_review"]
};

const ROUTING_BY_QUESTION: Array<{ pattern: RegExp; agents: AgentName[] }> = [
  { pattern: /commercial|budget|pricing|payment|warranty|penalties/i, agents: ["need_analysis", "risk_analysis", "evaluation", "clause_recommendation", "quality_review"] },
  { pattern: /security|authentication|authorization|encryption|audit|gdpr|certifications/i, agents: ["knowledge_retrieval", "requirement_writer", "risk_analysis", "clause_recommendation", "quality_review"] },
  { pattern: /quantity|locations|users|scope|products/i, agents: ["need_analysis", "knowledge_retrieval", "requirement_writer", "risk_analysis", "evaluation", "quality_review"] },
  { pattern: /deadline|milestones|acceptance|deployment/i, agents: ["requirement_writer", "risk_analysis", "evaluation", "quality_review"] },
  { pattern: /criteria|weighted|references|supplier/i, agents: ["evaluation", "risk_analysis", "quality_review"] }
];

export class ProcurementAgentOrchestrator {
  private activeController: AbortController | null = null;
  private requestVersion = 0;

  async run(input: {
    state: ProcurementSharedState;
    answers: DiscoveryAnswers;
    queue: QuestionId[];
    changedQuestionId: QuestionId | null;
    action: OrchestrationAction;
    currentQuestionId: QuestionId | null;
    analyzeNeed?: (text: string, options?: { signal?: AbortSignal }) => Promise<EVAAIResponse>;
  }): Promise<OrchestrationResult> {
    this.activeController?.abort();
    const controller = new AbortController();
    this.activeController = controller;
    const version = this.requestVersion + 1;
    this.requestVersion = version;

    const fallbackInsights = buildConsultantInsights(input.answers, input.queue, input.currentQuestionId);
    const agents = routeAgents(input.changedQuestionId, input.action);
    const startedAt = new Date().toISOString();

    const llmResult = await runLLMProcurementConsultant({
      answers: input.answers,
      queue: input.queue,
      currentQuestionId: input.currentQuestionId,
      fallbackInsights,
      analyzeNeed: input.analyzeNeed
        ? (text) => input.analyzeNeed?.(text, { signal: controller.signal }) as Promise<EVAAIResponse>
        : undefined
    });

    if (version !== this.requestVersion || controller.signal.aborted) {
      throw new DOMException("Stale procurement orchestration response ignored.", "AbortError");
    }

    const completedAt = new Date().toISOString();
    const state = updateSharedState({
      previous: input.state,
      answers: input.answers,
      queue: input.queue,
      changedQuestionId: input.changedQuestionId,
      insights: llmResult.insights,
      agents,
      executionRecord: makeExecutionRecord({
        sessionId: input.state.sessionId,
        agents,
        startedAt,
        completedAt,
        status: "completed",
        fallbackUsed: llmResult.source === "fallback",
        validationErrors: llmResult.error ? [llmResult.error] : [],
        sourceCount: llmResult.insights.knowledge.length
      })
    });
    const gate = evaluateGenerationGate(state, input.answers, input.queue);
    return {
      state: { ...state, generationAllowed: gate.allowed, reviewStatus: gate.allowed ? "passed" : "blocked" },
      insights: llmResult.insights,
      llmSource: llmResult.source,
      gate
    };
  }
}

export function routeAgents(changedQuestionId: QuestionId | null, action: OrchestrationAction): AgentName[] {
  if (action === "review_requested") {
    return orderedAgents(["quality_review", "specification_assembly"]);
  }
  if (!changedQuestionId) {
    return orderedAgents(["need_analysis", "clarification", "quality_review"]);
  }
  const question = getQuestion(changedQuestionId);
  const descriptor = `${question.id} ${question.label} ${question.stageId}`;
  const matched = ROUTING_BY_QUESTION.find((rule) => rule.pattern.test(descriptor));
  return orderedAgents(matched?.agents ?? ["need_analysis", "clarification", "requirement_writer", "quality_review"]);
}

export function orderedAgents(agents: AgentName[]): AgentName[] {
  const result: AgentName[] = [];
  const visit = (agent: AgentName) => {
    for (const dependency of AGENT_DEPENDENCIES[agent]) visit(dependency);
    if (!result.includes(agent)) result.push(agent);
  };
  agents.forEach(visit);
  return result;
}

export function updateSharedState(input: {
  previous: ProcurementSharedState;
  answers: DiscoveryAnswers;
  queue: QuestionId[];
  changedQuestionId: QuestionId | null;
  insights: ConsultantInsights;
  agents: AgentName[];
  executionRecord: AgentExecutionRecord;
}): ProcurementSharedState {
  const now = new Date().toISOString();
  const answeredQuestionIds = Object.keys(input.answers);
  const evidence = evidenceFromInsights(input.insights, input.agents[input.agents.length - 1] ?? "quality_review");
  return {
    ...input.previous,
    currentStage: input.changedQuestionId ? getQuestion(input.changedQuestionId).stageId : input.previous.currentStage,
    answeredQuestions: input.answers,
    skippedQuestions: input.queue.filter((id) => input.answers[id]?.skipped),
    procurementCategory: input.insights.category,
    procurementComplexity: complexityFromReadiness(input.insights.readiness),
    businessContext: sectionText(input.answers, ["project_overview_primary"]),
    currentSituation: sectionText(input.answers, ["current_situation_primary"]),
    scope: sectionText(input.answers, ["scope_primary"]),
    functionalRequirements: sectionText(input.answers, ["functional_requirements_primary"]),
    technicalRequirements: sectionText(input.answers, ["technical_requirements_primary"]),
    securityRequirements: sectionText(input.answers, ["security_primary"]),
    operationalRequirements: sectionText(input.answers, ["operations_primary"]),
    commercialRequirements: sectionText(input.answers, ["commercial_primary"]),
    executionPlan: sectionText(input.answers, ["project_execution_primary"]),
    supplierEvaluation: sectionText(input.answers, ["supplier_evaluation_primary"]),
    draftedRequirements: mergeRequirements(input.previous.draftedRequirements, input.insights.requirements, input.changedQuestionId, evidence, input.previous.revisionNumber),
    risks: mergeRisks(input.previous.risks, input.insights.risks, input.changedQuestionId, evidence, input.previous.revisionNumber),
    assumptions: input.insights.assumptions,
    recommendedClauses: input.insights.clauses,
    contradictions: input.insights.issues.filter((issue) => issue.id.includes("CONTRADICTION") || /contradiction|inconsistent/i.test(issue.title)),
    missingInformation: input.insights.issues.filter((issue) => !issue.id.includes("CONTRADICTION")),
    retrievedEvidence: mergeEvidence(input.previous.retrievedEvidence, evidence),
    qualityScores: input.insights.qualitySections,
    overallReadiness: input.insights.readiness,
    reviewStatus: input.insights.review.ready ? "passed" : "blocked",
    generationAllowed: input.insights.review.ready,
    validationCheckpoints: updateValidationCheckpoints(input.previous.validationCheckpoints, input.insights),
    revisionNumber: answeredQuestionIds.length ? input.previous.revisionNumber + 1 : input.previous.revisionNumber,
    updatedAt: now,
    executionLog: [...input.previous.executionLog, input.executionRecord].slice(-50)
  };
}

export function evaluateGenerationGate(
  state: ProcurementSharedState,
  answers: DiscoveryAnswers,
  queue: QuestionId[]
): GenerationGateResult {
  const blockingReasons = validateDiscoveryReadiness(answers, queue).map((issue) => issue.message);
  if (state.contradictions.some((issue) => issue.severity === "high")) {
    blockingReasons.push("One or more high-severity contradictions remain unresolved.");
  }
  const weights = answers.supplier_evaluation_primary?.value ?? "";
  if (weights && evaluationTotal(weights) !== 100) {
    blockingReasons.push(`Evaluation weights total ${evaluationTotal(weights) ?? 0}%, not 100%.`);
  }
  return { allowed: blockingReasons.length === 0, blockingReasons: [...new Set(blockingReasons)] };
}

function mergeRequirements(
  existing: ManagedRequirement[],
  incoming: DraftRequirement[],
  changedQuestionId: QuestionId | null,
  evidence: EvidenceMetadata[],
  revision: number
): ManagedRequirement[] {
  const now = new Date().toISOString();
  const byKey = new Map(existing.map((item) => [normalKey(item.title || item.statement), item]));
  for (const item of incoming) {
    const key = normalKey(item.title || item.statement);
    const previous = byKey.get(key);
    byKey.set(key, {
      id: previous?.id ?? item.id,
      title: item.title,
      statement: item.statement,
      category: "technical",
      priority: "high",
      mandatory: true,
      status: previous ? "modified" : "draft",
      sourceQuestionIds: [...new Set([...(previous?.sourceQuestionIds ?? []), ...item.sourceQuestionIds, ...(changedQuestionId ? [changedQuestionId] : [])])],
      sourceIds: [...new Set([...(previous?.sourceIds ?? []), ...evidence.flatMap((entry) => entry.sourceIds)])],
      confidence: evidence[0]?.confidence ?? previous?.confidence ?? 0.75,
      revision: revision + 1,
      createdByAgent: "requirement_writer",
      createdAt: previous?.createdAt ?? now,
      updatedAt: now,
      evidence: mergeEvidence(previous?.evidence ?? [], evidence)
    });
  }
  return [...byKey.values()];
}

function mergeRisks(
  existing: ManagedRisk[],
  incoming: ProcurementRisk[],
  changedQuestionId: QuestionId | null,
  evidence: EvidenceMetadata[],
  revision: number
): ManagedRisk[] {
  const byKey = new Map(existing.map((item) => [normalKey(item.title), item]));
  for (const item of incoming) {
    const previous = byKey.get(normalKey(item.title));
    byKey.set(normalKey(item.title), {
      id: previous?.id ?? item.id,
      category: riskCategory(item.title),
      title: item.title,
      description: item.description,
      cause: previous?.cause ?? "Identified during procurement discovery.",
      consequence: item.description,
      probability: item.probability,
      impact: item.impact,
      severity: severity(item.probability, item.impact),
      mitigation: item.mitigation,
      owner: item.owner,
      status: previous ? "identified" : "identified",
      sourceQuestionIds: [...new Set([...(previous?.sourceQuestionIds ?? []), ...(changedQuestionId ? [changedQuestionId] : [])])],
      sourceIds: [...new Set([...(previous?.sourceIds ?? []), ...evidence.flatMap((entry) => entry.sourceIds)])],
      confidence: evidence[0]?.confidence ?? previous?.confidence ?? 0.75,
      revision: revision + 1,
      evidence: mergeEvidence(previous?.evidence ?? [], evidence)
    });
  }
  return [...byKey.values()];
}

function evidenceFromInsights(insights: ConsultantInsights, agentName: AgentName): EvidenceMetadata[] {
  const now = new Date().toISOString();
  return insights.knowledge.map((item) => ({
    sourceIds: [item.id],
    sourceType: "GraphRAGContext",
    sourceTitle: item.title,
    retrievalScore: 0.8,
    evidenceSummary: item.rationale,
    agentName,
    generatedAt: now,
    confidence: Math.max(0.5, insights.readiness / 100)
  }));
}

function makeExecutionRecord(input: {
  sessionId: string;
  agents: AgentName[];
  startedAt: string;
  completedAt: string;
  status: AgentExecutionRecord["status"];
  fallbackUsed: boolean;
  sourceCount: number;
  validationErrors: string[];
}): AgentExecutionRecord {
  return {
    executionId: crypto.randomUUID(),
    sessionId: input.sessionId,
    agentName: input.agents[input.agents.length - 1] ?? "quality_review",
    startedAt: input.startedAt,
    completedAt: input.completedAt,
    durationMs: Math.max(0, Date.parse(input.completedAt) - Date.parse(input.startedAt)),
    status: input.status,
    fallbackUsed: input.fallbackUsed,
    sourceCount: input.sourceCount,
    validationErrors: input.validationErrors
  };
}

function sectionText(answers: DiscoveryAnswers, ids: QuestionId[]): string {
  return ids.map((id) => answers[id]?.value).filter(Boolean).join("\n");
}

function complexityFromReadiness(readiness: number): ProcurementSharedState["procurementComplexity"] {
  if (readiness < 50) return "high";
  if (readiness < 80) return "medium";
  return "low";
}

function updateValidationCheckpoints(
  checkpoints: ProcurementSharedState["validationCheckpoints"],
  insights: ConsultantInsights
): ProcurementSharedState["validationCheckpoints"] {
  return checkpoints.map((checkpoint) => ({
    ...checkpoint,
    status: insights.readiness >= 90 && !insights.review.missingInformation.length ? "confirmed" : checkpoint.status
  }));
}

function mergeEvidence(existing: EvidenceMetadata[], incoming: EvidenceMetadata[]): EvidenceMetadata[] {
  const map = new Map(existing.map((item) => [`${item.agentName}:${item.sourceTitle}`, item]));
  for (const item of incoming) map.set(`${item.agentName}:${item.sourceTitle}`, item);
  return [...map.values()].slice(-30);
}

function normalKey(value: string): string {
  return value.toLowerCase().replace(/[^a-z0-9]+/g, " ").trim().slice(0, 80);
}

function riskCategory(title: string): RiskCategory {
  if (/budget|price|commercial|payment/i.test(title)) return "commercial";
  if (/supplier|vendor/i.test(title)) return "supplier";
  if (/legal|gdpr|data|contract/i.test(title)) return "legal";
  if (/delivery|deadline|timeline/i.test(title)) return "delivery";
  if (/technical|security|integration/i.test(title)) return "technical";
  return "operational";
}

function severity(probability: "low" | "medium" | "high", impact: "low" | "medium" | "high"): ManagedRisk["severity"] {
  if (probability === "high" && impact === "high") return "critical";
  if (probability === "high" || impact === "high") return "high";
  if (probability === "medium" || impact === "medium") return "medium";
  return "low";
}

function evaluationTotal(value: string): number | null {
  const matches = [...value.matchAll(/(\d+(?:\.\d+)?)\s*%/g)];
  if (!matches.length) return null;
  return Math.round(matches.reduce((total, item) => total + Number(item[1]), 0));
}
