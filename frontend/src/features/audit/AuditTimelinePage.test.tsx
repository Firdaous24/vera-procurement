import { act, screen, waitFor } from "@testing-library/react";
import { render } from "../../test/render";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { AuditTimelinePage } from "./AuditTimelinePage";
import {
  mockFetch,
  tenderAuditFixture
} from "../../test/mockApi";

describe("AuditTimelinePage", () => {
  beforeEach(() => {
    mockFetch();
  });

  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("does not request audit data on initial render", async () => {
    render(<AuditTimelinePage />);

    expect(screen.getByRole("heading", { name: /audit & timeline/i })).toBeInTheDocument();
    expect(screen.getByLabelText(/tender reference/i)).toHaveValue("");
    expect(screen.getByPlaceholderText("Search by tender reference or ID...")).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: /what is shown/i })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: /no audit data yet/i })).toBeInTheDocument();
    expect(screen.getByText(/search for a persisted tender reference/i)).toBeInTheDocument();
    expect(screen.getByText("Immutable and secure")).toBeInTheDocument();
    expect(screen.queryByText("Timelines")).not.toBeInTheDocument();

    await waitFor(() => {
      expect(globalThis.fetch).not.toHaveBeenCalled();
    });
  });

  it("loads tender audit only after an explicit lookup", async () => {
    render(<AuditTimelinePage />);

    await userEvent.type(screen.getByLabelText(/tender reference/i), "RFP-2026-IT");
    await userEvent.click(screen.getByRole("button", { name: /^search$/i }));

    await waitFor(() => {
      expect(globalThis.fetch).toHaveBeenCalledWith(
        expect.stringContaining("/tenders/RFP-2026-IT/audit"),
        expect.any(Object)
      );
    });
    expect(await screen.findByText("Action Generated")).toBeInTheDocument();
    expect(screen.getByText("Action Acknowledged")).toBeInTheDocument();
    expect(screen.getByText("RFP-2026-IT:record_final_decision")).toBeInTheDocument();
    expect(screen.getByText("2 events")).toBeInTheDocument();
    expect(screen.getByText("0 events")).toBeInTheDocument();
    expect(screen.getByText("Timelines")).toBeInTheDocument();
  });

  it("loads an action-level audit only after an explicit lookup", async () => {
    render(<AuditTimelinePage />);

    await userEvent.click(screen.getByRole("button", { name: /action/i }));
    await userEvent.type(screen.getByLabelText(/action id/i), "RFP-2026-IT:review_validation");
    await userEvent.click(screen.getByRole("button", { name: /^search$/i }));

    await waitFor(() => {
      expect(globalThis.fetch).toHaveBeenCalledWith(
        expect.stringContaining(
          "/tenders/actions/managed/RFP-2026-IT%3Areview_validation/audit"
        ),
        expect.any(Object)
      );
    });
    expect(await screen.findByText("Action Acknowledged")).toBeInTheDocument();
    expect(screen.getByText("buyer_1")).toBeInTheDocument();
    expect(screen.getByText(/new_state/)).toBeInTheDocument();
  });

  it("does not call an endpoint when switching lookup modes", async () => {
    render(<AuditTimelinePage />);

    await userEvent.type(screen.getByLabelText(/tender reference/i), "RFP-2026-IT");
    await userEvent.click(screen.getByRole("button", { name: /action/i }));

    expect(screen.getByLabelText(/action id/i)).toHaveValue("RFP-2026-IT");
    expect(screen.getByText(/search for a persisted tender reference/i)).toBeInTheDocument();
    expect(globalThis.fetch).not.toHaveBeenCalled();
  });

  it("clears previous results when switching lookup modes", async () => {
    render(<AuditTimelinePage />);

    await userEvent.type(screen.getByLabelText(/tender reference/i), "RFP-2026-IT");
    await userEvent.click(screen.getByRole("button", { name: /^search$/i }));

    expect(await screen.findByText("Action Generated")).toBeInTheDocument();

    await userEvent.click(screen.getByRole("button", { name: /action/i }));

    expect(screen.queryByText("Action Generated")).not.toBeInTheDocument();
    expect(screen.queryByText("Timelines")).not.toBeInTheDocument();
    expect(screen.getByText(/search for a persisted tender reference/i)).toBeInTheDocument();
  });

  it("clears stale results while a new lookup is loading", async () => {
    render(<AuditTimelinePage />);

    await userEvent.type(screen.getByLabelText(/tender reference/i), "RFP-2026-IT");
    await userEvent.click(screen.getByRole("button", { name: /^search$/i }));

    expect(await screen.findByText("Action Generated")).toBeInTheDocument();

    const pending = createDeferred<Response>();
    globalThis.fetch = vi.fn(() => pending.promise) as typeof fetch;

    await userEvent.clear(screen.getByLabelText(/tender reference/i));
    await userEvent.type(screen.getByLabelText(/tender reference/i), "RFP-2026-FAC");
    await userEvent.click(screen.getByRole("button", { name: /^search$/i }));

    expect(await screen.findByText(/loading audit timeline/i)).toBeInTheDocument();
    expect(screen.queryByText("Action Generated")).not.toBeInTheDocument();
    expect(screen.queryByText("Timelines")).not.toBeInTheDocument();

    await act(async () => {
      pending.resolve(makeResponse(tenderAuditFixture));
    });
  });

  it("shows an error state when an audit lookup fails", async () => {
    render(<AuditTimelinePage />);

    await userEvent.type(screen.getByLabelText(/tender reference/i), "RFP-MISSING");
    await userEvent.click(screen.getByRole("button", { name: /^search$/i }));

    expect(await screen.findByText(/request failed with status 404/i)).toBeInTheDocument();
  });

  it("hides summary cards before success and shows them after success", async () => {
    render(<AuditTimelinePage />);

    expect(screen.queryByText("Audit events")).not.toBeInTheDocument();

    await userEvent.click(screen.getByRole("button", { name: /action/i }));
    await userEvent.type(screen.getByLabelText(/action id/i), "RFP-2026-IT:review_validation");
    await userEvent.click(screen.getByRole("button", { name: /^search$/i }));

    expect(await screen.findByText("Audit events")).toBeInTheDocument();
    expect(screen.getByText("Empty timelines")).toBeInTheDocument();
  });
});

function createDeferred<T>() {
  let resolve!: (value: T) => void;
  const promise = new Promise<T>((done) => {
    resolve = done;
  });
  return { promise, resolve };
}

function makeResponse(data: unknown, status = 200): Response {
  return {
    ok: status >= 200 && status < 300,
    status,
    json: async () => ({ status: status === 200 ? "ok" : "error", data })
  } as Response;
}
