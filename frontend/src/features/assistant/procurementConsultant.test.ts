import { describe, expect, it } from "vitest";
import {
  buildConsultantInsights,
  generateConsultantPrompt,
  selectNextBestQuestion
} from "./procurementConsultant";
import { getQuestion, initialQuestionQueue, type DiscoveryAnswers } from "./interviewDiscovery";

describe("procurement consultant engine", () => {
  it("retrieves category knowledge and drafts requirements progressively", () => {
    const queue = initialQuestionQueue();
    const answers: DiscoveryAnswers = {
      scope_primary: { value: "Windows laptops with docking stations for Casablanca and Rabat delivery sites", skipped: false },
      operations_primary: { value: "3-year warranty with next business day replacement", skipped: false },
      security_primary: { value: "VPN and endpoint security controls", skipped: false }
    };

    const insights = buildConsultantInsights(answers, queue, "scope_primary");

    expect(insights.category).toBe("laptop");
    expect(insights.knowledge.some((item) => item.id === "KN-LAPTOP-WARRANTY")).toBe(true);
    expect(insights.requirements.map((item) => item.statement).join(" ")).toMatch(/Windows 11 Pro|docking station|three-year/i);
    expect(insights.clauses.map((item) => item.clause)).toContain("Asset tagging");
  });

  it("detects reasoning issues and risks", () => {
    const queue = initialQuestionQueue();
    const answers: DiscoveryAnswers = {
      scope_primary: { value: "25 laptops", skipped: false },
      commercial_primary: { value: "50000 MAD", skipped: false },
      project_execution_primary: { value: "Delivery within 7 days", skipped: false },
      supplier_evaluation_primary: { value: "70% price, 30% technical", skipped: false }
    };

    const insights = buildConsultantInsights(answers, queue, "project_execution_primary");

    expect(insights.issues.map((issue) => issue.id)).toContain("ISS-BUDGET-LAPTOP");
    expect(insights.issues.map((issue) => issue.id)).toContain("ISS-SHORT-DEADLINE");
    expect(insights.risks.some((risk) => risk.id === "RISK-DELIVERY")).toBe(true);
  });

  it("suggests an editable evaluation matrix before the user provides one", () => {
    const queue = initialQuestionQueue();
    const insights = buildConsultantInsights(
      { scope_primary: { value: "Enterprise laptops", skipped: false } },
      queue,
      "supplier_evaluation_primary"
    );

    expect(insights.evaluationMatrix).toEqual(
      expect.arrayContaining([
        expect.objectContaining({ criterion: "Technical quality", weight: 40 }),
        expect.objectContaining({ criterion: "Price", weight: 30 })
      ])
    );
    expect(generateConsultantPrompt(getQuestion("supplier_evaluation_primary"), insights)).toMatch(/recommend this evaluation matrix/i);
  });

  it("routes next questions toward weak sections and issue targets", () => {
    const queue = initialQuestionQueue();
    const result = selectNextBestQuestion(
      {},
      queue,
      "project_overview_primary",
      [{ stageId: "scope", label: "Scope", score: 20, recommendation: "Needs detail" }],
      []
    );

    expect(result.questionId).toBe("scope_primary");
    expect(result.reason).toMatch(/weakest section/i);
  });

  it("tracks assumptions for skipped or missing information", () => {
    const queue = initialQuestionQueue();
    const insights = buildConsultantInsights(
      {
        scope_primary: { value: "", skipped: true },
        project_overview_primary: { value: "Cloud subscription renewal", skipped: false }
      },
      queue,
      "scope_primary"
    );

    expect(insights.assumptions.map((item) => item.id)).toContain("ASM-SCOPE_PRIMARY");
    expect(insights.assumptions.map((item) => item.id)).toContain("ASM-BUDGET");
  });
});
