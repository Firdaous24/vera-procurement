import { getQuestion, type DiscoveryAnswers, type QuestionId } from "./interviewDiscovery";
import type { ConsultantInsights } from "./procurementConsultant";

export type ConsultantAgentName =
  | "need_analysis"
  | "knowledge_retrieval"
  | "clarification"
  | "requirement_writer"
  | "risk_analysis"
  | "evaluation"
  | "review"
  | "specification_assembly";

export const CONSULTANT_AGENT_PROMPTS: Record<ConsultantAgentName, string> = {
  need_analysis:
    "Analyze the procurement need, infer category and complexity, detect contradictions, and estimate confidence.",
  knowledge_retrieval:
    "Use the GraphRAG-retrieved procurement context to identify relevant templates, clauses, previous tenders, evaluation grids, and enterprise standards.",
  clarification:
    "Plan the next highest-value procurement question. Do not repeat questions already answered or skipped.",
  requirement_writer:
    "Progressively draft professional supplier-facing requirements from the discovered information.",
  risk_analysis:
    "Identify business, technical, commercial, supplier, legal, operational, and delivery risks.",
  evaluation:
    "Propose a balanced supplier evaluation matrix with weights totaling 100%.",
  review:
    "Review completeness, consistency, clarity, procurement quality, evaluation methodology, commercial balance, legal concerns, and technical concerns.",
  specification_assembly:
    "Prepare structured intelligence that can be injected into the final cahier des charges generation prompt."
};

export function buildConsultantIntelligencePrompt(input: {
  answers: DiscoveryAnswers;
  queue: QuestionId[];
  currentQuestionId: QuestionId | null;
  fallbackInsights: ConsultantInsights;
}): string {
  const answered = input.queue
    .map((questionId) => {
      const question = getQuestion(questionId);
      const answer = input.answers[questionId];
      return {
        question_id: questionId,
        stage: question.stageLabel,
        label: question.label,
        required: question.required,
        answer: answer?.skipped ? "[skipped]" : answer?.value ?? null
      };
    })
    .filter((item) => item.answer !== null);

  const unanswered = input.queue
    .filter((questionId) => !input.answers[questionId])
    .map((questionId) => {
      const question = getQuestion(questionId);
      return {
        question_id: questionId,
        stage: question.stageLabel,
        label: question.label,
        required: question.required,
        question: question.question
      };
    });

  const currentQuestion = input.currentQuestionId ? getQuestion(input.currentQuestionId) : null;

  return [
    "# EVA LLM Procurement Intelligence Request",
    "You are EVA's enterprise AI Procurement Consultant. Use GraphRAG retrieval from the EVA backend and reason like an experienced procurement consultant.",
    "",
    "## Agent Responsibilities",
    ...Object.entries(CONSULTANT_AGENT_PROMPTS).map(([name, prompt]) => `- ${name}: ${prompt}`),
    "",
    "## Critical Instructions",
    "- Return valid JSON only. Do not wrap it in Markdown.",
    "- Do not invent final facts. Use assumptions when information is missing but drafting can continue.",
    "- Do not ask a question already answered or skipped.",
    "- Use GraphRAG evidence from retrieved templates, clauses, previous tenders, evaluation grids, suppliers, and prior specifications when available.",
    "- Requirements must be supplier-facing and written as 'The supplier shall...'.",
    "- The next question must be the highest-value question for procurement quality, not necessarily the next sequential question.",
    "- Overall readiness must be a 0-100 score based on completeness, consistency, clarity, risk, commercial quality, and evaluation maturity.",
    "",
    "## Current Question",
    currentQuestion
      ? JSON.stringify(
          {
            question_id: currentQuestion.id,
            stage: currentQuestion.stageLabel,
            label: currentQuestion.label,
            question: currentQuestion.question
          },
          null,
          2
        )
      : "None",
    "",
    "## Answered Procurement Memory",
    JSON.stringify(answered, null, 2),
    "",
    "## Available Unanswered Questions",
    JSON.stringify(unanswered, null, 2),
    "",
    "## Local Fallback Snapshot For Continuity",
    JSON.stringify(
      {
        category: input.fallbackInsights.category,
        readiness: input.fallbackInsights.readiness,
        missing_information: input.fallbackInsights.review.missingInformation,
        current_requirements: input.fallbackInsights.requirements,
        current_risks: input.fallbackInsights.risks,
        current_assumptions: input.fallbackInsights.assumptions,
        current_evaluation_matrix: input.fallbackInsights.evaluationMatrix
      },
      null,
      2
    ),
    "",
    "## Required JSON Schema",
    JSON.stringify(expectedSchema(), null, 2)
  ].join("\n");
}

function expectedSchema(): Record<string, unknown> {
  return {
    category: "string",
    complexity: "low | medium | high",
    confidence: "number between 0 and 1",
    readiness: "number between 0 and 100",
    next_question_id: "one of the unanswered question_id values, or null",
    next_question: "string",
    next_question_reason: "string",
    missing_information: ["string"],
    contradictions: ["string"],
    recommendations: ["string"],
    requirements: [
      {
        id: "REQ-001",
        title: "string",
        statement: "The supplier shall..."
      }
    ],
    risks: [
      {
        id: "RISK-001",
        title: "string",
        description: "string",
        probability: "low | medium | high",
        impact: "low | medium | high",
        mitigation: "string",
        owner: "string"
      }
    ],
    assumptions: [
      {
        id: "ASM-001",
        statement: "string",
        reason: "string",
        validation_needed: true
      }
    ],
    evaluation_matrix: [
      {
        criterion: "string",
        weight: 40,
        rationale: "string"
      }
    ],
    recommended_clauses: [
      {
        clause: "string",
        rationale: "string",
        source_id: "optional string"
      }
    ],
    quality_dashboard: [
      {
        stage_id: "string",
        label: "string",
        score: 90,
        recommendation: "string"
      }
    ],
    review: {
      generation_allowed: false,
      strengths: ["string"],
      weaknesses: ["string"],
      missing_information: ["string"],
      recommendations: ["string"]
    }
  };
}
