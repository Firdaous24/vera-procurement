import { describe, expect, it, vi } from "vitest";
import { initialQuestionQueue, type DiscoveryAnswers } from "./interviewDiscovery";
import { buildConsultantInsights } from "./procurementConsultant";
import { parseConsultantJSON, runLLMProcurementConsultant } from "./consultantAgents";

describe("LLM procurement consultant agents", () => {
  it("parses structured JSON even when wrapped in markdown", () => {
    const parsed = parseConsultantJSON('```json\n{"category":"laptop","readiness":91}\n```');

    expect(parsed).toEqual({ category: "laptop", readiness: 91 });
  });

  it("returns LLM insights from structured AI output", async () => {
    const queue = initialQuestionQueue();
    const answers: DiscoveryAnswers = {
      scope_primary: { value: "Secure laptops for remote engineers", skipped: false }
    };
    const fallbackInsights = buildConsultantInsights(answers, queue, "scope_primary");
    const analyzeNeed = vi.fn(async () => ({
      metadata: {
        request_id: "REQ-AI",
        operation: "analyze_purchasing_need",
        created_at: "2026-07-29T00:00:00+00:00",
        input_text: "context",
        retrieval_method: "retrieve_complete_procurement_context",
        prompt_type: "purchasing_need_analysis"
      },
      generated_text: JSON.stringify({
        category: "IT Equipment",
        confidence: 0.94,
        readiness: 92,
        next_question_id: "operations_primary",
        next_question_reason: "Warranty is a high-value lifecycle clarification.",
        missing_information: [],
        contradictions: [],
        requirements: [
          {
            id: "REQ-001",
            title: "Secure laptop baseline",
            statement: "The supplier shall provide business-grade laptops with TPM 2.0."
          }
        ],
        risks: [
          {
            id: "RISK-001",
            title: "Endpoint security risk",
            description: "Remote engineers require secure endpoints.",
            probability: "medium",
            impact: "high",
            mitigation: "Require encryption and MDM compatibility.",
            owner: "IT Security"
          }
        ],
        assumptions: [],
        evaluation_matrix: [
          { criterion: "Technical quality", weight: 40, rationale: "Security and performance." },
          { criterion: "Price", weight: 30, rationale: "Cost control." },
          { criterion: "Warranty", weight: 15, rationale: "Lifecycle support." },
          { criterion: "Delivery", weight: 10, rationale: "Deployment timing." },
          { criterion: "Sustainability", weight: 5, rationale: "Environmental criteria." }
        ],
        recommended_clauses: [{ clause: "Warranty", rationale: "Protects lifecycle support." }],
        quality_dashboard: [
          { stage_id: "scope", label: "Scope", score: 92, recommendation: "Strong enough." }
        ],
        review: {
          generation_allowed: true,
          strengths: ["Scope is clear."],
          weaknesses: [],
          missing_information: [],
          recommendations: ["Proceed after warranty confirmation."]
        }
      }),
      llm_response: { provider: "mock", model: "mock" },
      source_ids: ["TPL_IT_HARDWARE"],
      confidence_score: 0.9
    }));

    const result = await runLLMProcurementConsultant({
      answers,
      queue,
      currentQuestionId: "scope_primary",
      fallbackInsights,
      analyzeNeed
    });

    expect(result.source).toBe("llm");
    expect(result.insights.category).toBe("IT Equipment");
    expect(result.insights.readiness).toBe(92);
    expect(result.insights.nextQuestionId).toBe("operations_primary");
    expect(result.insights.requirements[0].statement).toMatch(/TPM 2.0/);
  });

  it("falls back safely when the LLM returns unstructured text", async () => {
    const queue = initialQuestionQueue();
    const answers: DiscoveryAnswers = {
      scope_primary: { value: "Cloud subscription", skipped: false }
    };
    const fallbackInsights = buildConsultantInsights(answers, queue, "scope_primary");
    const analyzeNeed = vi.fn(async () => ({
      metadata: {
        request_id: "REQ-AI",
        operation: "analyze_purchasing_need",
        created_at: "2026-07-29T00:00:00+00:00",
        input_text: "context",
        retrieval_method: "retrieve_complete_procurement_context",
        prompt_type: "purchasing_need_analysis"
      },
      generated_text: "This is not JSON.",
      llm_response: { provider: "mock", model: "mock" },
      source_ids: [],
      confidence_score: 0.5
    }));

    const result = await runLLMProcurementConsultant({
      answers,
      queue,
      currentQuestionId: "scope_primary",
      fallbackInsights,
      analyzeNeed
    });

    expect(result.source).toBe("fallback");
    expect(result.insights).toBe(fallbackInsights);
    expect(result.error).toMatch(/structured consultant JSON/i);
  });
});
