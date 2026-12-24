import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { render } from "../../test/render";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { mockFetch } from "../../test/mockApi";
import { ProcurementAssistantPage } from "./ProcurementAssistantPage";
import { getQuestion, initialQuestionQueue, validateDiscoveryAnswer } from "./interviewDiscovery";
import { clearProcurementState, createInitialProcurementState, saveProcurementState } from "./procurementState";

describe("ProcurementAssistantPage", () => {
  beforeEach(() => {
    clearProcurementState();
    mockFetch();
    vi.stubGlobal("URL", {
      createObjectURL: vi.fn(() => "blob:test"),
      revokeObjectURL: vi.fn()
    });
    vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => undefined);
  });

  it("only looks for interviews to resume when it opens", async () => {
    render(<ProcurementAssistantPage />);

    expect(screen.getByRole("heading", { name: /hi development user, i'm eva/i })).toBeInTheDocument();
    expect(screen.getByText(/eva procurement assistant/i)).toBeInTheDocument();
    expect(screen.getByText(/let's work together to prepare/i)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /process map/i })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /project overview/i })).not.toBeInTheDocument();
    await waitFor(() => expect(fetchCalls()).toHaveLength(1));
    expect(fetchCalls()[0]).toMatch(/\/procurement\/drafts$/);
  });

  it("does not render the full unanswered question bank in the summary panel", () => {
    render(<ProcurementAssistantPage />);

    const summary = screen.getByLabelText(/compact procurement summary/i);
    expect(within(summary).getByRole("heading", { name: /procurement brief/i })).toBeInTheDocument();
    expect(within(summary).getByText(/overall procurement readiness/i)).toBeInTheDocument();
    expect(within(summary).getByText(/inferred category/i)).toBeInTheDocument();
    expect(within(summary).getByText("Highest value question")).toBeInTheDocument();
    expect(within(summary).getByLabelText(/project overview: 0% current/i)).toBeInTheDocument();
    expect(within(summary).queryByText(/products or services/i)).not.toBeInTheDocument();
    expect(within(summary).queryByText(/current limitations/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/not provided yet/i)).not.toBeInTheDocument();
  });

  it("renders all compact stage progress rows only", () => {
    render(<ProcurementAssistantPage />);

    const summary = screen.getByLabelText(/compact procurement summary/i);
    const stageProgress = within(summary).getByRole("list", { name: /stage progress/i });
    const expectedStages = [
      "Project overview",
      "Current situation",
      "Scope",
      "Functional requirements",
      "Technical requirements",
      "Security",
      "Operations",
      "Commercial",
      "Project execution",
      "Supplier evaluation",
      "Risks"
    ];
    for (const stage of expectedStages) {
      expect(within(stageProgress).getByText(stage)).toBeInTheDocument();
    }
    expect(within(stageProgress).getAllByRole("listitem").length).toBe(expectedStages.length);
    expect(within(stageProgress).getByLabelText(/project overview: 0% current/i)).toHaveAttribute(
      "aria-current",
      "step"
    );
    expect(within(stageProgress).getAllByText("0%").length).toBeGreaterThan(0);
    expect(within(stageProgress).queryByRole("button")).not.toBeInTheDocument();
  });

  it("marks completed stages and highlights the current stage", () => {
    const queue = initialQuestionQueue();
    const restored = createInitialProcurementState("TEST-STAGE-PROGRESS");
    restored.questionQueue = queue;
    restored.answeredQuestions = Object.fromEntries(
      queue
        .filter((id) => getQuestion(id).stageId === "project_overview")
        .map((id) => [id, { value: "Completed project overview answer", skipped: false }])
    );
    saveProcurementState(restored);

    render(<ProcurementAssistantPage />);

    const summary = screen.getByLabelText(/compact procurement summary/i);
    const stageProgress = within(summary).getByRole("list", { name: /stage progress/i });
    expect(within(stageProgress).getByLabelText(/project overview: 100% completed/i)).toBeInTheDocument();
    expect(within(stageProgress).getByLabelText(/current situation: 0% current/i)).toHaveAttribute(
      "aria-current",
      "step"
    );
  });

  it("hides optional empty fields and contains no edit actions or detail labels", () => {
    render(<ProcurementAssistantPage />);

    const summary = screen.getByLabelText(/compact procurement summary/i);
    expect(within(summary).queryByText(/project sponsor/i)).not.toBeInTheDocument();
    expect(within(summary).queryByRole("button", { name: /^edit$/i })).not.toBeInTheDocument();
    expect(within(summary).queryByText(/mandatory/i)).not.toBeInTheDocument();
    expect(within(summary).queryByText(/optional/i)).not.toBeInTheDocument();
    expect(within(summary).queryByText(/missing/i)).not.toBeInTheDocument();
  });

  it("keeps edit actions out of the Procurement Brief after answers are provided", async () => {
    const user = userEvent.setup();
    render(<ProcurementAssistantPage />);

    await answerCurrent(user, "Finance laptop renewal project");

    const summary = screen.getByLabelText(/compact procurement summary/i);
    expect(within(summary).queryByRole("button", { name: /^edit$/i })).not.toBeInTheDocument();
    expect(within(summary).queryByText(/project sponsor/i)).not.toBeInTheDocument();
  });

  it("does not render insight tabs or detailed insight lists in the Procurement Brief", () => {
    render(<ProcurementAssistantPage />);

    const summary = screen.getByLabelText(/compact procurement summary/i);
    expect(within(summary).queryByRole("tab")).not.toBeInTheDocument();
    expect(within(summary).queryByText(/multi-factor authentication/i)).not.toBeInTheDocument();
    expect(within(summary).queryByText(/assumptions/i)).not.toBeInTheDocument();
    expect(within(summary).queryByText(/recommended clauses/i)).not.toBeInTheDocument();
    expect(within(summary).queryByText(/evaluation matrix/i)).not.toBeInTheDocument();
    expect(within(summary).queryByText(/procurement review/i)).not.toBeInTheDocument();
    expect(within(summary).queryByRole("button", { name: /view all/i })).not.toBeInTheDocument();
  });

  it("opens and closes the compact summary drawer control", async () => {
    const user = userEvent.setup();
    render(<ProcurementAssistantPage />);

    const toggle = screen.getByRole("button", { name: /show procurement summary/i });
    expect(toggle).toHaveAttribute("aria-expanded", "false");

    await user.click(toggle);
    expect(screen.getByRole("button", { name: /hide procurement summary/i })).toHaveAttribute("aria-expanded", "true");
  });

  it("validates required fields and asks for clarification", async () => {
    const user = userEvent.setup();
    render(<ProcurementAssistantPage />);

    await user.click(screen.getByRole("button", { name: /continue/i }));

    expect(await screen.findByRole("alert")).toHaveTextContent(/short answer/i);
    expect(screen.getByText(/i need one clarification/i)).toBeInTheDocument();
  });

  it("keeps final generation out of view until primary discovery is complete", async () => {
    const user = userEvent.setup();
    render(<ProcurementAssistantPage />);

    await answerCurrent(user, "Finance laptop renewal project");

    expect(screen.queryByRole("button", { name: /generate specification/i })).not.toBeInTheDocument();
    expect(screen.getByText(/let's work together to prepare/i)).toBeInTheDocument();
    expect(screen.queryByText(/questions left/i)).not.toBeInTheDocument();
  });

  it("syncs confirmed answers to the backend procurement session API", async () => {
    const user = userEvent.setup();
    globalThis.fetch = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      const method = init?.method ?? "GET";
      if (url.includes("/procurement/sessions") && method === "POST") {
        return okResponse({
          session: procurementSessionFixture(1),
          next_question_id: "project_overview_primary",
          next_question: "Tell me about the project.",
          agents_run: [],
          audit_events: []
        });
      }
      if (url.includes("/procurement/sessions/SESSION-BACKEND/answers") && method === "PATCH") {
        return okResponse({
          session: {
            ...procurementSessionFixture(2),
            answered_questions: {
              project_overview_primary: { value: "Finance laptop renewal project", skipped: false }
            }
          },
          next_question_id: "current_situation_primary",
          next_question: "What is the current situation?",
          agents_run: ["need_analysis"],
          audit_events: []
        });
      }
      if (url.includes("/eva/analyze-need")) return okResponse(aiData("REQ-AI-CONSULTANT"));
      return procurementResponse(url);
    }) as typeof fetch;

    render(<ProcurementAssistantPage />);
    await answerCurrent(user, "Finance laptop renewal project");

    const calls = fetchCalls();
    expect(calls.some((call) => call.endsWith("/procurement/sessions"))).toBe(true);
    expect(calls.some((call) => call.includes("/procurement/sessions/SESSION-BACKEND/answers"))).toBe(true);
  });

  it("adds targeted optional clarification questions for laptop needs after primary discovery", async () => {
    const user = userEvent.setup();
    render(<ProcurementAssistantPage />);

    await completeInterview(user);

    expect(screen.getAllByText(/operating system, office suite, VPN/i).length).toBeGreaterThan(0);
    expect(screen.getAllByText(/docking stations, screens/i).length).toBeGreaterThan(0);
  }, 60000);

  it("allows optional questions to be skipped", async () => {
    const user = userEvent.setup();
    render(<ProcurementAssistantPage />);

    await answerUntilOptional(user);
    await user.click(screen.getByRole("button", { name: /skip optional/i }));
    await settleAIReview();

    expect(screen.getAllByText("Skipped").length).toBeGreaterThan(0);
  }, 20000);

  it("allows editing a previous answer", async () => {
    const user = userEvent.setup();
    render(<ProcurementAssistantPage />);

    await answerCurrent(user, "Finance laptop renewal project");
    await user.click(screen.getAllByRole("button", { name: /edit/i })[0]);
    await user.clear(screen.getByRole("textbox"));
    await answerCurrent(user, "Operations rugged tablet renewal project");

    expect(screen.getAllByText(/operations rugged tablet/i).length).toBeGreaterThan(0);
  });

  it("blocks evaluation weights that do not total 100%", () => {
    expect(validateDiscoveryAnswer(getQuestion("supplier_evaluation_primary"), "50% technical, 40% price")).toMatch(/total 90%/i);
  });

  it("displays analysis endpoint failures and allows retry", async () => {
    const user = userEvent.setup();
    let failed = false;
    globalThis.fetch = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url.includes("/eva/analyze-need") && isIntelligenceRequest(init)) {
        return okResponse(aiData("REQ-AI-CONSULTANT"));
      }
      if (url.includes("/eva/analyze-need") && !failed) {
        failed = true;
        return errorResponse("NVIDIA request timed out", 504);
      }
      if (url.includes("/eva/analyze-need")) {
        return okResponse({
          ...aiData("REQ-ANALYSIS"),
          generated_text: "Retry analysis succeeded"
        });
      }
      if (url.includes("/eva/generate-specification")) {
        return okResponse(aiData("REQ-SPEC"));
      }
      return procurementResponse(url);
    }) as typeof fetch;

    render(<ProcurementAssistantPage />);
    await completeInterview(user);
    await user.click(screen.getByRole("button", { name: /generate specification/i }));
    expect(await screen.findByText(/nvidia request timed out/i)).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: /generate specification/i }));
    expect(await screen.findByText(/retry analysis succeeded/i)).toBeInTheDocument();
    expect(await screen.findByText(/supply enterprise laptops/i)).toBeInTheDocument();
  }, 30000);

  it("displays generation endpoint failures", async () => {
    const user = userEvent.setup();
    globalThis.fetch = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url.includes("/eva/analyze-need") && isIntelligenceRequest(init)) {
        return okResponse(aiData("REQ-AI-CONSULTANT"));
      }
      if (url.includes("/eva/analyze-need")) return okResponse(aiData("REQ-ANALYSIS"));
      if (url.includes("/eva/generate-specification")) {
        return errorResponse("Generation provider unavailable", 504);
      }
      return procurementResponse(url);
    }) as typeof fetch;

    render(<ProcurementAssistantPage />);
    await completeInterview(user);
    await user.click(screen.getByRole("button", { name: /generate specification/i }));

    expect(await screen.findByText(/generation provider unavailable/i)).toBeInTheDocument();
  }, 30000);

  it("triggers DOCX and PDF exports after generation", async () => {
    const user = userEvent.setup();
    render(<ProcurementAssistantPage />);
    await completeInterview(user);
    await user.click(screen.getByRole("button", { name: /generate specification/i }));
    expect(await screen.findByText(/measurable warranty, delivery, security/i)).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: /docx/i }));
    await waitFor(() => expect(URL.createObjectURL).toHaveBeenCalled());
    await user.click(screen.getByRole("button", { name: /pdf/i }));

    expect(screen.getByRole("button", { name: /save as tender/i })).toBeInTheDocument();
  }, 30000);

  it("saves the generated result as a tender", async () => {
    const user = userEvent.setup();
    render(<ProcurementAssistantPage />);
    await completeInterview(user);
    await user.click(screen.getByRole("button", { name: /generate specification/i }));
    expect(await screen.findByText(/measurable warranty, delivery, security/i)).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: /save as tender/i }));

    expect(await screen.findByText(/saved tender/i)).toBeInTheDocument();
    expect(screen.getByText(/pipe-generated-001/i)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /open tender workspace/i })).toHaveAttribute(
      "href",
      "/admin/tenders/RFP-2026-DRAFT"
    );
    const calls = fetchCalls();
    expect(calls.some((call) => call.includes("/tenders/generated-specification"))).toBe(true);
  }, 30000);

  it("starts AI Brain generation and records a section review", async () => {
    const user = userEvent.setup();
    render(<ProcurementAssistantPage />);
    await completeInterview(user);
    await user.click(screen.getByRole("button", { name: /generate specification/i }));

    expect((await screen.findAllByText(/ai brain generation/i)).length).toBeGreaterThan(0);
    expect(screen.getByText(/ready for human review/i)).toBeInTheDocument();
    expect(screen.getAllByText(/technical requirements/i).length).toBeGreaterThan(0);
    expect(screen.getByText(/quality score: 91%/i)).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: /^approve$/i }));

    expect(await screen.findByText(/review recorded: approve/i)).toBeInTheDocument();
    const calls = fetchCalls();
    expect(calls.some((call) => call.includes("/ai/generations"))).toBe(true);
    expect(calls.some((call) => call.includes("/sections/SEC-AI-001/review"))).toBe(true);
  }, 30000);
});

describe("Saving the interview", () => {
  const saved = { value: "Finance laptop renewal project", skipped: false };

  beforeEach(() => {
    clearProcurementState();
  });

  function serve(options: { drafts?: unknown[]; answers?: Record<string, unknown>; offline?: () => boolean }) {
    globalThis.fetch = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (options.offline?.()) throw new TypeError("Failed to fetch");
      if (url.endsWith("/procurement/drafts")) return okResponse({ drafts: options.drafts ?? [] });
      if (url.includes("/eva/analyze-need")) return okResponse(aiData("REQ-AI-CONSULTANT"));
      const session = {
        ...procurementSessionFixture(init?.method === "PATCH" ? 2 : 1),
        tender_reference: "AO-2026-001",
        answered_questions: options.answers ?? {}
      };
      return okResponse(url.endsWith("/SESSION-BACKEND") ? session : { session });
    }) as typeof fetch;
  }

  it("shows the reference assigned by the server once the answer is saved", async () => {
    serve({});
    render(<ProcurementAssistantPage />);
    await answerCurrent(userEvent.setup(), saved.value);

    expect(await screen.findByText("Saved - AO-2026-001")).toBeInTheDocument();
  });

  it("shows an outage, keeps the answer and saves it on retry", async () => {
    let offline = true;
    serve({ offline: () => offline });
    render(<ProcurementAssistantPage />);
    await answerCurrent(userEvent.setup(), saved.value);

    expect(await screen.findByText("Not saved.")).toBeInTheDocument();
    expect(screen.queryByText(/^Saved/)).not.toBeInTheDocument();
    offline = false;
    fireEvent.click(screen.getByRole("button", { name: "Retry" }));

    expect(await screen.findByText("Saved - AO-2026-001")).toBeInTheDocument();
  });

  it("does not generate a specification from answers that are not saved", async () => {
    serve({ offline: () => true });
    render(<ProcurementAssistantPage />);
    await answerCurrent(userEvent.setup(), saved.value);
    await screen.findByText("Not saved.");
    fireEvent.click(screen.getByRole("button", { name: /generate with available/i }));

    expect(await screen.findByText(/save them before generating/i)).toBeInTheDocument();
    expect(fetchCalls().some((url) => url.includes("generate-specification"))).toBe(false);
  });

  it("resumes on a new browser an interview saved elsewhere", async () => {
    serve({
      drafts: [
        {
          session_id: "SESSION-BACKEND",
          tender_reference: "AO-2026-001",
          title: saved.value,
          answered_count: 1,
          updated_at: "2026-07-29T00:00:00+00:00"
        }
      ],
      answers: { project_overview_primary: saved }
    });
    render(<ProcurementAssistantPage />);
    fireEvent.click(await screen.findByRole("button", { name: "Resume AO-2026-001" }));

    expect(await screen.findByText("Saved - AO-2026-001")).toBeInTheDocument();
    expect(screen.getByText(saved.value)).toBeInTheDocument();
    expect(currentQuestionText()).toMatch(/happening today/i);
  });

  it("asks before sending a draft that only exists in this browser", async () => {
    const draft = createInitialProcurementState("OLD-DRAFT");
    draft.answeredQuestions = { project_overview_primary: saved };
    saveProcurementState(draft);
    serve({ answers: draft.answeredQuestions });
    render(<ProcurementAssistantPage />);

    const send = await screen.findByRole("button", { name: /save them on the server/i });
    expect(globalThis.fetch).not.toHaveBeenCalled();
    fireEvent.click(send);

    expect(await screen.findByText("Saved - AO-2026-001")).toBeInTheDocument();
  });

  it("does not start over without agreement when an answer is not saved", async () => {
    serve({ offline: () => true });
    const confirm = vi.spyOn(window, "confirm").mockReturnValue(false);
    render(<ProcurementAssistantPage />);
    await answerCurrent(userEvent.setup(), saved.value);
    await screen.findByText("Not saved.");
    fireEvent.click(screen.getByRole("button", { name: /reset/i }));

    expect(confirm).toHaveBeenCalled();
    expect(screen.getByText(saved.value)).toBeInTheDocument();
    confirm.mockRestore();
  });
});

async function completeInterview(user: ReturnType<typeof userEvent.setup>) {
  for (let index = 0; index < 140; index += 1) {
    const generate = screen.queryByRole("button", { name: /generate specification/i });
    if (generate && !generate.hasAttribute("disabled")) return;
    const skip = screen.queryByRole("button", { name: /skip optional/i });
    if (skip) {
      fireEvent.click(skip);
      await settleAIReview();
    } else {
      await answerCurrent(user, answerForCurrentQuestion());
    }
  }
  throw new Error(`Discovery interview did not reach generation readiness. Current question: ${currentQuestionText()}`);
}

async function answerCurrent(_user: ReturnType<typeof userEvent.setup>, value: string) {
  fireEvent.change(screen.getByRole("textbox"), { target: { value } });
  fireEvent.click(screen.getByRole("button", { name: /continue/i }));
  await settleAIReview();
}

async function answerUntilOptional(user: ReturnType<typeof userEvent.setup>) {
  for (let index = 0; index < 140; index += 1) {
    if (screen.queryByRole("button", { name: /skip optional/i })) return;
    await answerCurrent(user, answerForCurrentQuestion());
  }
  throw new Error(`No optional question reached. Current question: ${currentQuestionText()}`);
}

function currentQuestionText(): string {
  const assistantMessages = [...document.querySelectorAll(".chat-bubble.assistant .chat-message-body p")];
  return assistantMessages[assistantMessages.length - 1]?.textContent ?? "";
}

async function settleAIReview() {
  await screen.findByText(/AI consultant is reviewing/i, {}, { timeout: 250 }).catch(() => null);
  await waitFor(
    () => expect(screen.queryByText(/AI consultant is reviewing/i)).not.toBeInTheDocument(),
    { timeout: 2000 }
  );
}

function answerForCurrentQuestion(): string {
  const text = currentQuestionText();
  if (/evaluated|eliminate|weighted/i.test(text)) return "Mandatory criteria: tax certificate, compliance matrix, warranty certificate, delivery commitment, and manufacturer authorization. Scoring: 40% technical quality, 30% price, 15% delivery time, 15% support and warranty.";
  if (/project.*title|department|owner|sponsor|strategic/i.test(text)) return "Finance laptop renewal 2026 for the Finance Department, owned by Finance Operations and sponsored by the CFO, to improve secure hybrid work and reporting continuity.";
  if (/current situation|happening today|need to change/i.test(text)) return "Existing devices are aging, slow, and hard to support during reporting deadlines. The previous purchase lacked asset tracking and warranty clarity.";
  if (/suppliers provide|scope|where will it be used/i.test(text)) return "Business laptops, docking stations, headsets, delivery, asset tagging, and support for 25 finance users in Casablanca and Rabat over a three-year lifecycle.";
  if (/business terms|enable people/i.test(text)) return "Monthly reporting, secure remote work, spreadsheet analysis, video meetings, VPN access, and simple user onboarding.";
  if (/technical constraints|performance/i.test(text)) return "Windows 11 Pro, 16GB RAM, 512GB SSD, TPM 2.0, MDM compatibility, VPN readiness, stable video conferencing, and three-year lifecycle performance.";
  if (/security and compliance/i.test(text)) return "MFA, role-based access, disk encryption, endpoint protection, auditability, GDPR/RGPD alignment, and supplier security documentation.";
  if (/supported after delivery|operating model/i.test(text)) return "Next business day response, replacement within five business days, French and English support, monthly incident reporting, training, and full delivery documentation.";
  if (/commercial constraints/i.test(text)) return "Estimated ceiling is 450000 MAD excluding taxes, with unit pricing by item, delivery included, optional quantities separated, three-year warranty, and late delivery penalties.";
  if (/implementation|acceptance/i.test(text)) return "Kickoff after purchase order, delivery within 30 days, conformity check, documentation review, user pilot, final acceptance, and support start.";
  if (/risks/i.test(text)) return "Budget pressure, stock availability, delivery delays, endpoint security gaps, insufficient warranty evidence, and low supplier competition should be mitigated.";
  return "Detailed procurement information with constraints, evidence, assumptions, and acceptance expectations.";
}

function fetchCalls(): string[] {
  return (globalThis.fetch as unknown as { mock: { calls: Array<[RequestInfo | URL]> } }).mock.calls.map(
    (call) => String(call[0])
  );
}

function aiData(requestId: string) {
  return {
    metadata: {
      request_id: requestId,
      operation: "generate_specification_draft",
      created_at: "2026-07-23T12:00:00+00:00",
      input_text: "Need laptops",
      retrieval_method: "retrieve_complete_procurement_context",
      prompt_type: "specification_generation"
    },
    generated_text:
      "Specification draft\n\n1. Scope: Supply enterprise laptops.\n2. Warranty: Minimum three years.",
    llm_response: { provider: "mock", model: "mock-model" },
    source_ids: ["PN1001"],
    confidence_score: 0.82
  };
}

function okResponse(data: unknown): Response {
  return {
    ok: true,
    status: 200,
    json: async () => ({ status: "ok", data })
  } as Response;
}

/** Answer the interview requests that a test does not care about. */
function procurementResponse(url: string): Response {
  if (url.endsWith("/procurement/drafts")) return okResponse({ drafts: [] });
  if (url.includes("/ai/generations")) {
    return okResponse({ generation_allowed: false, blocking_reasons: [] });
  }
  return okResponse({ session: procurementSessionFixture(1) });
}

function errorResponse(detail: string, status: number): Response {
  return {
    ok: false,
    status,
    json: async () => ({ detail })
  } as Response;
}

function isIntelligenceRequest(init?: RequestInit): boolean {
  return typeof init?.body === "string" && init.body.includes("EVA LLM Procurement Intelligence Request");
}

function procurementSessionFixture(revision: number) {
  return {
    session_id: "SESSION-BACKEND",
    user_id: "local_user",
    tender_reference: "RFP-2026-DRAFT",
    status: "active",
    current_stage: "project_overview",
    procurement_category: "IT Equipment",
    procurement_complexity: "medium",
    answered_questions: {},
    skipped_questions: [],
    question_queue: [],
    readiness: 10,
    review_status: "blocked",
    generation_allowed: false,
    generation_gate: {
      generation_allowed: false,
      blocking_reasons: [{ code: "READINESS", message: "More information required.", related_question_id: null }]
    },
    validation_checkpoints: [],
    revision_number: revision,
    created_at: "2026-07-29T00:00:00+00:00",
    updated_at: "2026-07-29T00:00:00+00:00"
  };
}
