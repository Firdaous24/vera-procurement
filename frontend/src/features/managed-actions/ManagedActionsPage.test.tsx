import { screen, waitFor } from "@testing-library/react";
import { render } from "../../test/render";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";
import { ManagedActionsPage } from "./ManagedActionsPage";
import { mockFetch } from "../../test/mockApi";

const routerFuture = { v7_startTransition: true, v7_relativeSplatPath: true };

describe("ManagedActionsPage", () => {
  it("renders the managed actions reference layout, filters, SLA status, and pagination", async () => {
    mockFetch();

    render(
      <MemoryRouter initialEntries={["/actions"]} future={routerFuture}>
        <ManagedActionsPage />
      </MemoryRouter>
    );

    expect(await screen.findByRole("heading", { name: "Managed Actions" })).toBeInTheDocument();
    expect(screen.getByText("Operational handling queue for tender actions requiring human attention.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /export/i })).toBeInTheDocument();

    expect(screen.getByText("Total Actions")).toBeInTheDocument();
    expect(screen.getAllByText("Open").length).toBeGreaterThan(0);
    expect(screen.getByText("Due Soon")).toBeInTheDocument();
    expect(screen.getByText("Overdue")).toBeInTheDocument();
    expect(screen.getByText("Unassigned")).toBeInTheDocument();

    expect(screen.getByRole("heading", { name: /filters/i })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /hide filters/i })).toBeInTheDocument();
    expect(screen.getByLabelText(/priority/i)).toBeInTheDocument();
    expect(screen.getByLabelText(/^state$/i)).toBeInTheDocument();
    expect(screen.getByLabelText(/assigned user/i)).toBeInTheDocument();
    expect(screen.getByLabelText(/assigned role/i)).toBeInTheDocument();

    expect(screen.getByText("Review Validation")).toBeInTheDocument();
    expect(screen.getByText("RFP-2026-IT")).toBeInTheDocument();
    expect(screen.getByText("Warning")).toBeInTheDocument();
    expect(screen.getByText("Level 0")).toBeInTheDocument();
    expect(screen.getByText("Showing 1 of 1 results")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /next/i })).toBeDisabled();
    expect(screen.getByText("Keep your actions on track")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /go to sla overview/i })).toHaveAttribute("href", "/admin/sla");

    await userEvent.type(screen.getByLabelText(/tender reference/i), "RFP");

    await waitFor(() => {
      expect(globalThis.fetch).toHaveBeenCalled();
    });
    const fetchCalls = (globalThis.fetch as unknown as { mock: { calls: Array<[RequestInfo | URL]> } }).mock.calls;
    expect(String(fetchCalls[0][0])).toContain("/tenders/actions/managed");
    expect(
      fetchCalls.some((call) => String(call[0]).includes("/tenders/actions/managed/sla"))
    ).toBe(false);
  });

  it("renders empty state", async () => {
    globalThis.fetch = vi.fn(async () =>
      ok({ actions: [], pagination: page(0) })
    ) as typeof fetch;

    render(
      <MemoryRouter future={routerFuture}>
        <ManagedActionsPage />
      </MemoryRouter>
    );

    expect(await screen.findByText("No managed actions")).toBeInTheDocument();
  });
});

function ok(data: unknown): Response {
  return { ok: true, status: 200, json: async () => ({ status: "ok", data }) } as Response;
}

function page(total: number) {
  return { limit: 20, offset: 0, returned: total, total, has_more: false };
}
