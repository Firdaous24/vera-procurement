import { act, screen, waitFor } from "@testing-library/react";
import { render } from "../../test/render";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ManagedActionDetailPage } from "./ManagedActionDetailPage";
import {
  actionAuditFixture,
  actionsFixture,
  slaFixture
} from "../../test/mockApi";
import type {
  ManagedAction,
  TenderActionAuditTimeline
} from "../../types/api";

const route = "/actions/RFP-2026-IT%3Areview_validation";
const actionPath = "/tenders/actions/managed/RFP-2026-IT%3Areview_validation";
const routerFuture = { v7_startTransition: true, v7_relativeSplatPath: true };

describe("ManagedActionDetailPage", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("loads managed action details, SLA, and audit timeline", async () => {
    const fetchSpy = installDetailMock();

    renderPage();

    expect(await screen.findByText("RFP-2026-IT:review_validation")).toBeInTheDocument();
    expect(screen.getByText("warning")).toBeInTheDocument();
    expect(screen.getByText("Level 0")).toBeInTheDocument();
    expect(screen.getByText("Action Generated")).toBeInTheDocument();
    expect(screen.getByText(/due_at/)).toBeInTheDocument();
    expect(fetchSpy).toHaveBeenCalledWith(
      expect.stringContaining(`${actionPath}/audit`),
      expect.any(Object)
    );
  });

  it("shows a missing action error", async () => {
    globalThis.fetch = vi.fn(async () => error("Action not found", 404)) as typeof fetch;

    renderPage();

    expect(await screen.findByText("Action not found")).toBeInTheDocument();
  });

  it("shows only valid controls for the current action state", async () => {
    installDetailMock({ action: { ...baseAction(), state: "resolved" } });

    renderPage();

    expect(await screen.findByText(/this action is closed/i)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /save assignment/i })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /acknowledge action/i })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /start progress/i })).not.toBeInTheDocument();
  });

  it("acknowledges an action and refreshes details and audit", async () => {
    const fetchSpy = installDetailMock({
      afterMutationAction: { ...baseAction(), state: "acknowledged", acknowledged_by: "buyer_2" },
      afterMutationAudit: withExtraAuditEvent("action_acknowledged")
    });

    renderPage();

    await screen.findByText("RFP-2026-IT:review_validation");
    await userEvent.click(screen.getByRole("button", { name: /acknowledge action/i }));

    expect(await screen.findByText("buyer_2")).toBeInTheDocument();
    expect(screen.getAllByText("Action Acknowledged").length).toBeGreaterThan(0);
    expect(countCalls(fetchSpy, actionPath)).toBeGreaterThanOrEqual(2);
    expect(countCalls(fetchSpy, `${actionPath}/audit`)).toBeGreaterThanOrEqual(2);
  });

  it("assigns an action successfully", async () => {
    installDetailMock({
      afterMutationAction: {
        ...baseAction(),
        assigned_to: "buyer_3",
        assigned_role: "procurement_buyer"
      },
      afterMutationAudit: withExtraAuditEvent("action_assigned")
    });

    renderPage();

    await screen.findByText("RFP-2026-IT:review_validation");
    await userEvent.clear(screen.getByLabelText(/assigned user/i));
    await userEvent.type(screen.getByLabelText(/assigned user/i), "buyer_3");
    await userEvent.clear(screen.getByLabelText(/assigned role/i));
    await userEvent.type(screen.getByLabelText(/assigned role/i), "procurement_buyer");
    await userEvent.click(screen.getByRole("button", { name: /save assignment/i }));

    expect(await screen.findByText("buyer_3")).toBeInTheDocument();
    expect(screen.getByText("procurement_buyer")).toBeInTheDocument();
  });

  it("resolves an action after confirmation", async () => {
    vi.spyOn(window, "confirm").mockReturnValue(true);
    installDetailMock({
      afterMutationAction: {
        ...baseAction(),
        state: "resolved",
        resolution_note: "Committee approved closure."
      },
      afterMutationAudit: withExtraAuditEvent("action_resolved")
    });

    renderPage();

    await screen.findByText("RFP-2026-IT:review_validation");
    await userEvent.type(screen.getByLabelText(/resolution note/i), "Committee approved closure.");
    await userEvent.click(screen.getByRole("button", { name: /resolve action/i }));

    expect(await screen.findByText(/this action is closed/i)).toBeInTheDocument();
    expect(screen.getAllByText("Action Resolved").length).toBeGreaterThan(0);
  });

  it("displays backend validation errors", async () => {
    installDetailMock({ mutationError: "Only open actions can be acknowledged." });

    renderPage();

    await screen.findByText("RFP-2026-IT:review_validation");
    await userEvent.click(screen.getByRole("button", { name: /acknowledge action/i }));

    expect(await screen.findByText(/only open actions can be acknowledged/i)).toBeInTheDocument();
  });

  it("prevents duplicate submission while a mutation is pending", async () => {
    const pending = createDeferred<Response>();
    const fetchSpy = installDetailMock({ pendingMutation: pending.promise });

    renderPage();

    await screen.findByText("RFP-2026-IT:review_validation");
    await userEvent.click(screen.getByRole("button", { name: /acknowledge action/i }));
    await userEvent.click(screen.getByRole("button", { name: /acknowledging/i }));

    expect(countCalls(fetchSpy, `${actionPath}/acknowledge`)).toBe(1);
    await act(async () => {
      pending.resolve(ok(baseAction()));
    });
  });

  it("records acknowledgement as the current authenticated user", async () => {
    const fetchSpy = installDetailMock();

    renderPage();

    await screen.findByText("RFP-2026-IT:review_validation");
    expect(screen.queryByLabelText(/acknowledging user/i)).not.toBeInTheDocument();
    expect(screen.getByText(/acknowledgement will be recorded as development user/i)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: /acknowledge action/i }));

    await waitFor(() => {
      expect(countCalls(fetchSpy, `${actionPath}/acknowledge`)).toBe(1);
    });
    const acknowledgeCall = fetchSpy.mock.calls.find((call) => String(call[0]).includes(`${actionPath}/acknowledge`));
    expect(JSON.stringify(acknowledgeCall?.[1]?.body)).toContain("development.user@example.test");
  });
});

function renderPage() {
  render(
    <MemoryRouter initialEntries={[route]} future={routerFuture}>
      <Routes>
        <Route path="/actions/:actionId" element={<ManagedActionDetailPage />} />
      </Routes>
    </MemoryRouter>
  );
}

function installDetailMock(options: {
  action?: ManagedAction;
  afterMutationAction?: ManagedAction;
  afterMutationAudit?: TenderActionAuditTimeline;
  mutationError?: string;
  pendingMutation?: Promise<Response>;
} = {}) {
  let mutated = false;
  const fetchSpy = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input);
    const method = init?.method ?? "GET";

    if (url.includes(`${actionPath}/audit`)) {
      return ok(mutated && options.afterMutationAudit ? options.afterMutationAudit : actionAuditFixture);
    }
    if (url.includes(`${actionPath}/sla`)) {
      return ok(slaFixture.slas[0]);
    }
    if (url.includes(`${actionPath}/`) && method === "POST") {
      if (options.pendingMutation) {
        mutated = true;
        return options.pendingMutation;
      }
      if (options.mutationError) {
        return error(options.mutationError, 400);
      }
      mutated = true;
      return ok(options.afterMutationAction ?? options.action ?? baseAction());
    }
    if (url.includes(actionPath)) {
      return ok(mutated ? options.afterMutationAction ?? baseAction() : options.action ?? baseAction());
    }
    return error("Not found", 404);
  });
  globalThis.fetch = fetchSpy as typeof fetch;
  return fetchSpy;
}

function baseAction(): ManagedAction {
  return { ...actionsFixture.actions[0] };
}

function withExtraAuditEvent(eventType: string): TenderActionAuditTimeline {
  return {
    ...actionAuditFixture,
    events: [
      ...actionAuditFixture.events,
      {
        audit_event_id: `AUD-${eventType}`,
        action_id: actionAuditFixture.action_id,
        tender_reference: actionAuditFixture.tender_reference,
        event_type: eventType,
        performed_by: "buyer_2",
        performed_role: "buyer",
        created_at: "2026-07-20T11:00:00+00:00",
        sequence: 3,
        payload: { new_state: "acknowledged" }
      }
    ]
  };
}

function countCalls(fetchSpy: ReturnType<typeof vi.fn>, path: string): number {
  return fetchSpy.mock.calls.filter((call) => String(call[0]).includes(path)).length;
}

function createDeferred<T>() {
  let resolve!: (value: T) => void;
  const promise = new Promise<T>((done) => {
    resolve = done;
  });
  return { promise, resolve };
}

function ok(data: unknown): Response {
  return { ok: true, status: 200, json: async () => ({ status: "ok", data }) } as Response;
}

function error(detail: string, status: number): Response {
  return { ok: false, status, json: async () => ({ detail }) } as Response;
}
