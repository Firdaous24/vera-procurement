import { describe, expect, it } from "vitest";
import {
  ProcurementAgentOrchestrator,
  evaluateGenerationGate,
  orderedAgents,
  routeAgents,
  updateSharedState
} from "./agentOrchestrator";
import { initialQuestionQueue, type DiscoveryAnswers } from "./interviewDiscovery";
import { buildConsultantInsights } from "./procurementConsultant";
import { createInitialProcurementState } from "./procurementState";

describe("procurement agent orchestrator", () => {
  it("routes budget changes through dependent commercial agents", () => {
    const agents = routeAgents("commercial_primary", "answer_submitted");

    expect(agents).toEqual(
      expect.arrayContaining(["need_analysis", "risk_analysis", "evaluation", "clause_recommendation", "quality_review"])
    );
    expect(agents.indexOf("need_analysis")).toBeLessThan(agents.indexOf("risk_analysis"));
  });

  it("orders dependencies before dependent agents", () => {
    expect(orderedAgents(["quality_review"])).toEqual([
      "need_analysis",
      "knowledge_retrieval",
      "requirement_writer",
      "risk_analysis",
      "evaluation",
      "clause_recommendation",
      "quality_review"
    ]);
  });

  it("merges requirement lifecycle instead of blindly replacing requirements", () => {
    const queue = initialQuestionQueue();
    const answers: DiscoveryAnswers = {
      scope_primary: { value: "Windows laptops with docking stations", skipped: false },
      operations_primary: { value: "3-year warranty", skipped: false }
    };
    const insights = buildConsultantInsights(answers, queue, "scope_primary");
    const initial = createInitialProcurementState("SESSION-1");

    const first = updateSharedState({
      previous: initial,
      answers,
      queue,
      changedQuestionId: "scope_primary",
      insights,
      agents: ["requirement_writer", "quality_review"],
      executionRecord: execution("SESSION-1")
    });
    const second = updateSharedState({
      previous: first,
      answers: { ...answers, operations_primary: { value: "5-year warranty", skipped: false } },
      queue,
      changedQuestionId: "operations_primary",
      insights,
      agents: ["requirement_writer", "risk_analysis", "quality_review"],
      executionRecord: execution("SESSION-1")
    });

    expect(second.draftedRequirements.length).toBe(first.draftedRequirements.length);
    expect(second.draftedRequirements.some((item) => item.status === "modified")).toBe(true);
    expect(second.draftedRequirements.every((item) => item.revision >= 2)).toBe(true);
  });

  it("blocks generation with explicit reasons", () => {
    const queue = initialQuestionQueue();
    const state = {
      ...createInitialProcurementState("SESSION-1"),
      overallReadiness: 80,
      reviewStatus: "blocked" as const
    };

    const gate = evaluateGenerationGate(state, {}, queue);

    expect(gate.allowed).toBe(false);
    expect(gate.blockingReasons.join(" ")).toMatch(/Project overview/i);
  });

  it("protects against stale orchestration responses", async () => {
    const queue = initialQuestionQueue();
    const orchestrator = new ProcurementAgentOrchestrator();
    const state = createInitialProcurementState("SESSION-1");
    const slow = orchestrator.run({
      state,
      answers: { project_overview_primary: { value: "Old laptop project", skipped: false } },
      queue,
      changedQuestionId: "project_overview_primary",
      action: "answer_submitted",
      currentQuestionId: "project_overview_primary",
      analyzeNeed: () =>
        new Promise((resolve) =>
          setTimeout(() => resolve(aiResponse(JSON.stringify({ category: "old", readiness: 10 }))), 20)
        )
    });
    const fast = orchestrator.run({
      state,
      answers: { project_overview_primary: { value: "New laptop project", skipped: false } },
      queue,
      changedQuestionId: "project_overview_primary",
      action: "answer_edited",
      currentQuestionId: "project_overview_primary",
      analyzeNeed: async () => aiResponse(JSON.stringify({ category: "new", readiness: 20 }))
    });

    await expect(slow).rejects.toMatchObject({ name: "AbortError" });
    await expect(fast).resolves.toMatchObject({ state: expect.objectContaining({ procurementCategory: "new" }) });
  });
});

function execution(sessionId: string) {
  return {
    executionId: "EXEC-1",
    sessionId,
    agentName: "quality_review" as const,
    startedAt: "2026-07-29T00:00:00.000Z",
    completedAt: "2026-07-29T00:00:00.010Z",
    durationMs: 10,
    status: "completed" as const,
    fallbackUsed: false,
    sourceCount: 1,
    validationErrors: []
  };
}

function aiResponse(generatedText: string) {
  return {
    metadata: {
      request_id: "REQ-AI",
      operation: "analyze_purchasing_need",
      created_at: "2026-07-29T00:00:00+00:00",
      input_text: "context",
      retrieval_method: "retrieve_complete_procurement_context",
      prompt_type: "purchasing_need_analysis"
    },
    generated_text: generatedText,
    llm_response: { provider: "mock", model: "mock" },
    source_ids: [],
    confidence_score: 0.5
  };
}
