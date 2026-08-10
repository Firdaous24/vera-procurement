import { evaApi } from "../../api/client";
import {
  buildConsultantInsights,
  type ClauseRecommendation,
  type ConsultantInsights,
  type ConsultantIssue,
  type DraftRequirement,
  type EvaluationCriterionProposal,
  type ProcurementAssumption,
  type ProcurementRisk,
  type QualitySection
} from "./procurementConsultant";
import {
  type DiscoveryAnswers,
  type QuestionId,
  type StageId
} from "./interviewDiscovery";
import { buildConsultantIntelligencePrompt } from "./consultantPrompts";

export type LLMConsultantResult = {
  insights: ConsultantInsights;
  source: "llm" | "fallback";
  rawText?: string;
  error?: string;
};

export async function runLLMProcurementConsultant(input: {
  answers: DiscoveryAnswers;
  queue: QuestionId[];
  currentQuestionId: QuestionId | null;
  fallbackInsights?: ConsultantInsights;
  analyzeNeed?: typeof evaApi.analyzeNeed;
}): Promise<LLMConsultantResult> {
  const fallbackInsights =
    input.fallbackInsights ??
    buildConsultantInsights(input.answers, input.queue, input.currentQuestionId);
  const analyzeNeed = input.analyzeNeed ?? evaApi.analyzeNeed;
  try {
    const response = await analyzeNeed(
      buildConsultantIntelligencePrompt({
        answers: input.answers,
        queue: input.queue,
        currentQuestionId: input.currentQuestionId,
        fallbackInsights
      })
    );
    const parsed = parseConsultantJSON(response.generated_text);
    if (!parsed) {
      return {
        insights: fallbackInsights,
        source: "fallback",
        rawText: response.generated_text,
        error: "LLM did not return parseable structured consultant JSON."
      };
    }
    return {
      insights: toConsultantInsights(parsed, fallbackInsights, input.queue),
      source: "llm",
      rawText: response.generated_text
    };
  } catch (error) {
    return {
      insights: fallbackInsights,
      source: "fallback",
      error: error instanceof Error ? error.message : "LLM consultant request failed."
    };
  }
}

export function parseConsultantJSON(text: string): Record<string, unknown> | null {
  const trimmed = text.trim();
  const candidates = [
    trimmed,
    trimmed.match(/```json\s*([\s\S]*?)```/i)?.[1],
    trimmed.match(/```\s*([\s\S]*?)```/i)?.[1],
    trimmed.match(/\{[\s\S]*\}/)?.[0]
  ].filter(Boolean) as string[];

  for (const candidate of candidates) {
    try {
      const parsed = JSON.parse(candidate);
      if (parsed && typeof parsed === "object" && !Array.isArray(parsed)) {
        return parsed as Record<string, unknown>;
      }
    } catch {
      // Try the next candidate.
    }
  }
  return null;
}

function toConsultantInsights(
  data: Record<string, unknown>,
  fallback: ConsultantInsights,
  queue: QuestionId[]
): ConsultantInsights {
  const nextQuestionId = validQuestionId(asString(data.next_question_id), queue)
    ? asString(data.next_question_id)
    : fallback.nextQuestionId;
  return {
    category: asString(data.category) || fallback.category,
    nextQuestionId,
    nextQuestionReason: asString(data.next_question_reason) || fallback.nextQuestionReason,
    knowledge: fallback.knowledge,
    issues: [
      ...toIssues(data.missing_information, "missing"),
      ...toIssues(data.contradictions, "contradiction")
    ],
    requirements: toRequirements(data.requirements, fallback.requirements),
    risks: toRisks(data.risks, fallback.risks),
    assumptions: toAssumptions(data.assumptions, fallback.assumptions),
    evaluationMatrix: toEvaluation(data.evaluation_matrix, fallback.evaluationMatrix),
    clauses: toClauses(data.recommended_clauses, fallback.clauses),
    qualitySections: toQualitySections(data.quality_dashboard, fallback.qualitySections),
    readiness: clampNumber(data.readiness, fallback.readiness, 0, 100),
    review: {
      ready: Boolean((data.review as Record<string, unknown> | undefined)?.generation_allowed ?? fallback.review.ready),
      strengths: stringArray((data.review as Record<string, unknown> | undefined)?.strengths, fallback.review.strengths),
      weaknesses: stringArray((data.review as Record<string, unknown> | undefined)?.weaknesses, fallback.review.weaknesses),
      missingInformation: stringArray(
        (data.review as Record<string, unknown> | undefined)?.missing_information,
        fallback.review.missingInformation
      ),
      recommendations: stringArray((data.review as Record<string, unknown> | undefined)?.recommendations, fallback.review.recommendations)
    }
  };
}

function toIssues(value: unknown, kind: "missing" | "contradiction"): ConsultantIssue[] {
  return stringArray(value, []).map((item, index) => ({
    id: `AI-${kind.toUpperCase()}-${index + 1}`,
    severity: kind === "contradiction" ? "high" : "medium",
    title: item,
    why: kind === "contradiction" ? "The procurement brief contains inconsistent information." : "The procurement brief is missing useful information.",
    impact: "The final cahier des charges may be harder to evaluate or may require supplier clarification.",
    recommendation: kind === "contradiction" ? "Resolve the contradiction before generation." : "Clarify this point before tender publication."
  }));
}

function toRequirements(value: unknown, fallback: DraftRequirement[]): DraftRequirement[] {
  if (!Array.isArray(value)) return fallback;
  return value.map((item, index) => {
    const record = asRecord(item);
    return {
      id: asString(record.id) || `REQ-AI-${index + 1}`,
      title: asString(record.title) || "AI drafted requirement",
      statement: asString(record.statement) || asString(record.requirement) || "The supplier shall provide a compliant response.",
      sourceQuestionIds: []
    };
  });
}

function toRisks(value: unknown, fallback: ProcurementRisk[]): ProcurementRisk[] {
  if (!Array.isArray(value)) return fallback;
  return value.map((item, index) => {
    const record = asRecord(item);
    return {
      id: asString(record.id) || `RISK-AI-${index + 1}`,
      title: asString(record.title) || "AI identified risk",
      description: asString(record.description),
      probability: riskLevel(record.probability),
      impact: riskLevel(record.impact),
      mitigation: asString(record.mitigation),
      owner: asString(record.owner) || "Procurement team"
    };
  });
}

function toAssumptions(value: unknown, fallback: ProcurementAssumption[]): ProcurementAssumption[] {
  if (!Array.isArray(value)) return fallback;
  return value.map((item, index) => {
    const record = asRecord(item);
    return {
      id: asString(record.id) || `ASM-AI-${index + 1}`,
      statement: asString(record.statement),
      reason: asString(record.reason),
      validationNeeded: Boolean(record.validation_needed ?? record.validationNeeded ?? true)
    };
  });
}

function toEvaluation(value: unknown, fallback: EvaluationCriterionProposal[]): EvaluationCriterionProposal[] {
  if (!Array.isArray(value)) return fallback;
  const parsed = value.map((item) => {
    const record = asRecord(item);
    return {
      criterion: asString(record.criterion),
      weight: clampNumber(record.weight, 0, 0, 100),
      rationale: asString(record.rationale)
    };
  });
  const total = parsed.reduce((sum, item) => sum + item.weight, 0);
  return total === 100 ? parsed : fallback;
}

function toClauses(value: unknown, fallback: ClauseRecommendation[]): ClauseRecommendation[] {
  if (!Array.isArray(value)) return fallback;
  return value.map((item) => {
    const record = asRecord(item);
    return {
      clause: asString(record.clause),
      rationale: asString(record.rationale)
    };
  });
}

function toQualitySections(value: unknown, fallback: QualitySection[]): QualitySection[] {
  if (!Array.isArray(value)) return fallback;
  const knownStageIds = new Set(fallback.map((item) => item.stageId));
  const parsed = value
    .map((item) => {
      const record = asRecord(item);
      const stageId = asString(record.stage_id) as StageId;
      if (!knownStageIds.has(stageId)) return null;
      return {
        stageId,
        label: asString(record.label) || getQuestionForStageLabel(stageId, fallback),
        score: clampNumber(record.score, 0, 0, 100),
        recommendation: asString(record.recommendation)
      };
    })
    .filter(Boolean) as QualitySection[];
  return parsed.length ? mergeQualitySections(parsed, fallback) : fallback;
}

function mergeQualitySections(parsed: QualitySection[], fallback: QualitySection[]): QualitySection[] {
  const byStage = new Map(parsed.map((item) => [item.stageId, item]));
  return fallback.map((item) => byStage.get(item.stageId) ?? item);
}

function getQuestionForStageLabel(stageId: StageId, fallback: QualitySection[]): string {
  return fallback.find((item) => item.stageId === stageId)?.label ?? stageId;
}

function validQuestionId(questionId: string, queue: QuestionId[]): questionId is QuestionId {
  return Boolean(questionId && queue.includes(questionId));
}

function asRecord(value: unknown): Record<string, unknown> {
  return value && typeof value === "object" && !Array.isArray(value) ? (value as Record<string, unknown>) : {};
}

function asString(value: unknown): string {
  return typeof value === "string" ? value.trim() : "";
}

function stringArray(value: unknown, fallback: string[]): string[] {
  return Array.isArray(value) ? value.map(asString).filter(Boolean) : fallback;
}

function riskLevel(value: unknown): "low" | "medium" | "high" {
  const normalized = asString(value).toLowerCase();
  return normalized === "low" || normalized === "medium" || normalized === "high" ? normalized : "medium";
}

function clampNumber(value: unknown, fallback: number, min: number, max: number): number {
  const numeric = typeof value === "number" ? value : Number(value);
  return Number.isFinite(numeric) ? Math.max(min, Math.min(max, numeric)) : fallback;
}
