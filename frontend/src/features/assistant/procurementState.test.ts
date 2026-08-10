import { beforeEach, describe, expect, it } from "vitest";
import {
  clearProcurementState,
  createInitialProcurementState,
  loadProcurementState,
  saveProcurementState
} from "./procurementState";

describe("procurement shared state persistence", () => {
  beforeEach(() => {
    clearProcurementState();
  });

  it("persists and restores procurement memory", () => {
    const state = {
      ...createInitialProcurementState("SESSION-RESTORE"),
      questionQueue: ["project_overview_primary", "current_situation_primary"],
      answeredQuestions: {
        project_overview_primary: { value: "Secure laptop procurement", skipped: false }
      },
      revisionNumber: 4
    };

    saveProcurementState(state);
    const restored = loadProcurementState();

    expect(restored?.sessionId).toBe("SESSION-RESTORE");
    expect(restored?.answeredQuestions.project_overview_primary.value).toBe("Secure laptop procurement");
    expect(restored?.revisionNumber).toBe(4);
  });

  it("clears persisted procurement memory", () => {
    saveProcurementState(createInitialProcurementState("SESSION-CLEAR"));

    clearProcurementState();

    expect(loadProcurementState()).toBeNull();
  });
});
