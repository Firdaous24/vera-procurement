import { screen, waitFor } from "@testing-library/react";
import { render } from "../../test/render";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";
import { SLAManagementPage } from "./SLAManagementPage";
import { slaFixture } from "../../test/mockApi";

const routerFuture = { v7_startTransition: true, v7_relativeSplatPath: true };

describe("SLAManagementPage", () => {
  it("renders filtered summary and SLA records", async () => {
    globalThis.fetch = vi.fn().mockResolvedValue(ok(slaFixture)) as typeof fetch;

    render(
      <MemoryRouter initialEntries={["/sla?status=warning"]} future={routerFuture}>
        <SLAManagementPage />
      </MemoryRouter>
    );

    expect(await screen.findByText("SLA records")).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: /sla management/i })).toBeInTheDocument();
    expect(screen.getByLabelText("Warning")).toBeInTheDocument();
    expect(screen.getByText("review validation")).toBeInTheDocument();
    expect(screen.getByText("Level 0")).toBeInTheDocument();

    await userEvent.click(screen.getByRole("button", { name: /review validation/i }));

    expect(screen.getByText("SLA_DEFAULT_HIGH")).toBeInTheDocument();
  });

  it("updates URL-backed filters and shows loading state", async () => {
    globalThis.fetch = vi.fn().mockResolvedValue(ok(slaFixture)) as typeof fetch;

    render(
      <MemoryRouter future={routerFuture}>
        <SLAManagementPage />
      </MemoryRouter>
    );

    expect(screen.getByRole("status")).toHaveTextContent("Loading SLA records");
    await userEvent.selectOptions(await screen.findByLabelText(/sla status/i), "breached");

    await waitFor(() => {
      expect(globalThis.fetch).toHaveBeenCalled();
    });
  });

  it("renders empty state", async () => {
    globalThis.fetch = vi.fn().mockResolvedValueOnce(
      ok({
        slas: [],
        summary: {
          total_sla_records: 0,
          healthy: 0,
          warning: 0,
          breached: 0,
          completed: 0,
          average_remaining_hours: null,
          average_overdue_hours: null,
          highest_escalation_level: 0
        },
        pagination: { limit: 20, offset: 0, returned: 0, total: 0, has_more: false }
      })
    ) as typeof fetch;

    render(
      <MemoryRouter future={routerFuture}>
        <SLAManagementPage />
      </MemoryRouter>
    );

    expect(await screen.findByText("No SLA records")).toBeInTheDocument();
  });

  it("renders error state", async () => {
    globalThis.fetch = vi.fn().mockResolvedValueOnce({
      ok: false,
      status: 500,
      json: async () => ({ detail: "SLA unavailable" })
    }) as typeof fetch;

    render(
      <MemoryRouter future={routerFuture}>
        <SLAManagementPage />
      </MemoryRouter>
    );

    expect(await screen.findByRole("alert")).toHaveTextContent("SLA unavailable");
  });
});

function ok(data: unknown): Response {
  return { ok: true, status: 200, json: async () => ({ status: "ok", data }) } as Response;
}
