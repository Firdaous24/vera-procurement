import { screen, waitFor, within } from "@testing-library/react";
import { render } from "../test/render";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it } from "vitest";
import { AppRoutes } from "../routes/AppRoutes";
import { mockFetch, tenderTraceFixture } from "../test/mockApi";

const routerFuture = { v7_startTransition: true, v7_relativeSplatPath: true };

function renderTenderWorkspace(path = "/admin/tenders/RFP-2026-DRAFT") {
  render(
    <MemoryRouter initialEntries={[path]} future={routerFuture}>
      <AppRoutes />
    </MemoryRouter>
  );
}

describe("TenderDetailPage", () => {
  beforeEach(() => {
    mockFetch();
  });

  it("loads the tender workspace with lifecycle summary and requirements", async () => {
    renderTenderWorkspace();

    expect(await screen.findByRole("heading", { name: "RFP-2026-DRAFT" })).toBeInTheDocument();
    expect(screen.getByText(/pending validation/i)).toBeInTheDocument();
    expect(screen.getByText(/alpha supplies/i)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /requirements/i })).toBeInTheDocument();

    await userEvent.click(screen.getByRole("button", { name: /requirements/i }));

    expect(await screen.findByText(/cybersecurity monitoring procurement/i)).toBeInTheDocument();
    expect(screen.getByText(/context and objectives/i)).toBeInTheDocument();
  });

  it("shows the latest text when a tender was saved several times", async () => {
    const event = (day: string, text: string) => ({
      ...tenderTraceFixture.pipeline_events[0],
      pipeline_event_id: `EVT-${day}`,
      event_type: "generated_specification_snapshot",
      created_at: `2026-07-${day}T10:00:00+00:00`,
      payload: { specification: { title: "Portables", sections: [{ title: "Contexte", text, needs_review: true }] } }
    });
    const answer = globalThis.fetch;
    globalThis.fetch = (async (input: RequestInfo | URL, init?: RequestInit) =>
      String(input).includes("/trace")
        ? {
            ok: true,
            status: 200,
            json: async () => ({
              status: "ok",
              data: {
                ...tenderTraceFixture,
                pipeline_runs: [],
                pipeline_events: [event("24", "Premier texte"), event("25", "Texte corrigé")]
              }
            })
          }
        : answer(input, init)) as typeof fetch;
    renderTenderWorkspace();
    await userEvent.click(await screen.findByRole("button", { name: /requirements/i }));

    expect(await screen.findByText("Texte corrigé")).toBeInTheDocument();
    expect(screen.queryByText("Premier texte")).not.toBeInTheDocument();
    expect(screen.getByText(/to review: this section/i)).toBeInTheDocument();
  });

  it("shows supplier responses and supports explicit manual assignment", async () => {
    const user = userEvent.setup();
    renderTenderWorkspace();

    await user.click(await screen.findByRole("button", { name: /supplier responses/i }));

    expect(screen.getAllByText("Alpha Supplies").length).toBeGreaterThan(0);
    expect(screen.getByText("Beta Group")).toBeInTheDocument();
    expect(screen.getByText(/human assignment is required/i)).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: /assign to tender/i }));
    await user.click(screen.getByRole("button", { name: /confirm assignment/i }));

    await waitFor(() => {
      expect(fetch).toHaveBeenCalledWith(
        expect.stringContaining("/integrations/gmail/supplier-responses/GSR-BETA/assign-tender"),
        expect.objectContaining({ method: "POST" })
      );
    });
    const calls = (fetch as unknown as { mock: { calls: Array<[string, RequestInit | undefined]> } }).mock.calls;
    const assignmentCall = calls.find(([url]) => String(url).includes("/integrations/gmail/supplier-responses/GSR-BETA/assign-tender"));
    const assignmentBody = JSON.stringify(assignmentCall?.[1]?.body);
    expect(screen.queryByLabelText(/assigned by/i)).not.toBeInTheDocument();
    expect(assignmentBody).toContain("development.user@example.test");
    expect(assignmentBody).not.toContain("Firdaous");
  });

  it("renders evaluation criteria without exposing internal configuration hashes", async () => {
    const user = userEvent.setup();
    renderTenderWorkspace();

    await user.click(await screen.findByRole("button", { name: /^evaluation$/i }));

    expect(screen.getAllByText(/commercial price/i).length).toBeGreaterThan(0);
    expect(screen.getByText(/attachment evidence presence/i)).toBeInTheDocument();
    expect(screen.getByText(/does not establish technical compliance/i)).toBeInTheDocument();
    expect(screen.queryByText(/hidden-from-ui/i)).not.toBeInTheDocument();
  });

  it("renders deterministic comparison ranking and recommendation as decision support", async () => {
    const user = userEvent.setup();
    renderTenderWorkspace();

    await user.click(await screen.findByRole("button", { name: /^comparison$/i }));
    const comparisonTable = await screen.findByRole("table");
    expect(within(comparisonTable).getByText(/top-ranked supplier/i)).toBeInTheDocument();
    expect(within(comparisonTable).getByText(/mandatory failure ranks below compliant/i)).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: /^recommendation$/i }));

    expect(await screen.findByText(/requires human validation/i)).toBeInTheDocument();
    expect(screen.getByText(/alpha supplies can be put forward/i)).toBeInTheDocument();
    expect(screen.queryByText(/^winner$/i)).not.toBeInTheDocument();
  });

  it("records validation only through the persisted validation endpoint", async () => {
    const user = userEvent.setup();
    renderTenderWorkspace();

    await user.click(await screen.findByRole("button", { name: /^validation$/i }));
    await user.clear(screen.getByLabelText(/comments/i));
    await user.type(screen.getByLabelText(/comments/i), "Approved after procurement review.");
    await user.click(screen.getByRole("button", { name: /record human validation decision/i }));

    await waitFor(() => {
      expect(fetch).toHaveBeenCalledWith(
        expect.stringContaining("/validation/VAL-001/decision"),
        expect.objectContaining({ method: "POST" })
      );
    });
    const calls = (fetch as unknown as { mock: { calls: Array<[string, RequestInit | undefined]> } }).mock.calls;
    const validationCall = calls.find(([url]) => String(url).includes("/validation/VAL-001/decision"));
    const validationBody = JSON.stringify(validationCall?.[1]?.body);
    expect(screen.queryByLabelText(/decided by/i)).not.toBeInTheDocument();
    expect(validationBody).not.toContain("development.user@example.test");
    expect(validationBody).not.toContain("Firdaous");
    const resumeCall = calls.find(([url]) => String(url).includes("/eva/workflows/EVA-WF-001/resume"));
    expect(resumeCall).toBeTruthy();
    const resumeBody = JSON.stringify(resumeCall?.[1]?.body);
    expect(resumeBody).toContain("development.user@example.test");
    expect(resumeBody).not.toContain("Firdaous");
    expect(resumeBody).not.toContain("human_validation_status");
    expect(resumeBody).not.toContain("recommendation_id");
    expect(resumeBody).not.toContain("comparison_id");
    expect(resumeBody).not.toContain("evaluation_ids");
    expect(resumeBody).not.toContain("supplier_response_ids");
  });

  it("shows workflow and audit activity without duplicating conversation history", async () => {
    const user = userEvent.setup();
    renderTenderWorkspace();

    await user.click(await screen.findByRole("button", { name: /^activity$/i }));

    expect(await screen.findByText(/workflow status/i)).toBeInTheDocument();
    expect(screen.getByText(/human validation agent/i)).toBeInTheDocument();
    expect(screen.getByText(/action generated/i)).toBeInTheDocument();
  });

  it("handles a missing tender workspace safely", async () => {
    renderTenderWorkspace("/admin/tenders/RFP-MISSING");

    expect(await screen.findByRole("alert")).toHaveTextContent(/request failed|not found/i);
    expect(screen.getByRole("link", { name: /back to tender registry/i })).toBeInTheDocument();
  });
});
