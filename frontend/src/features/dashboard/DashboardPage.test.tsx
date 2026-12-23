import { screen, within } from "@testing-library/react";
import { render } from "../../test/render";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";
import { AppRoutes } from "../../routes/AppRoutes";
import { dashboardFixture, slaFixture } from "../../test/mockApi";
import { DashboardPage } from "./DashboardPage";

const routerFuture = { v7_startTransition: true, v7_relativeSplatPath: true };

describe("DashboardPage", () => {
  it("renders the reference-style administration dashboard", async () => {
    mockDashboardFetch();

    render(<DashboardPage />);

    expect(await screen.findByRole("heading", { name: /administration dashboard/i })).toBeInTheDocument();
    expect(screen.getByText(/monitor procurement activities/i)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /may 20 - may 27, 2025/i })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /export report/i })).toBeInTheDocument();

    const kpiRegion = screen.getByLabelText(/dashboard kpi cards/i);
    expect(within(kpiRegion).getAllByRole("article")).toHaveLength(6);
    for (const label of ["Managed actions", "Open actions", "Completed actions", "Healthy SLA", "Warning SLA", "Breached SLA"]) {
      expect(within(kpiRegion).getByText(label)).toBeInTheDocument();
    }

    expect(screen.getByRole("heading", { name: /actions overview/i })).toBeInTheDocument();
    expect(screen.getByRole("img", { name: /actions overview line chart/i })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: /sla health overview/i })).toBeInTheDocument();
    expect(screen.getByText("26")).toBeInTheDocument();
  });

  it("renders recent managed actions and top projects", async () => {
    mockDashboardFetch();

    render(<DashboardPage />);

    expect(await screen.findByRole("heading", { name: /recent managed actions/i })).toBeInTheDocument();
    const table = screen.getByRole("table");
    expect(within(table).getAllByRole("row")).toHaveLength(6);
    expect(within(table).getByText("Review technical proposal")).toBeInTheDocument();
    expect(within(table).getByText("PRJ-2025-014")).toBeInTheDocument();

    const projectsCard = screen.getByLabelText(/top projects by activity/i);
    expect(within(projectsCard).getByRole("heading", { name: /top projects by activity/i })).toBeInTheDocument();
    expect(within(projectsCard).getByText("Cybersecurity Platform")).toBeInTheDocument();
    expect(within(projectsCard).getByText("Network Infrastructure Upgrade")).toBeInTheDocument();
    expect(within(projectsCard).getAllByText(/actions$/i)).toHaveLength(5);
  });

  it("renders the security banner", async () => {
    mockDashboardFetch();

    render(<DashboardPage />);

    expect(await screen.findByText(/your data is secure and confidential/i)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /security overview/i })).toBeInTheDocument();
  });

  it("shows Admin Dashboard as active in the sidebar and keeps mobile navigation behavior", async () => {
    mockDashboardFetch();
    const user = userEvent.setup();

    render(
      <MemoryRouter initialEntries={["/admin/dashboard"]} future={routerFuture}>
        <AppRoutes />
      </MemoryRouter>
    );

    expect(await screen.findByRole("heading", { name: /administration dashboard/i })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /admin dashboard/i })).toHaveAttribute("aria-current", "page");

    const sidebar = screen.getByLabelText(/main navigation/i);
    expect(sidebar).not.toHaveClass("open");

    await user.click(screen.getByRole("button", { name: /open navigation/i }));
    expect(sidebar).toHaveClass("open");
  });

  it("renders API error state", async () => {
    globalThis.fetch = vi.fn().mockResolvedValue({
      ok: false,
      status: 500,
      json: async () => ({ detail: "Backend unavailable" })
    }) as typeof fetch;

    render(<DashboardPage />);

    expect(await screen.findByRole("alert")).toHaveTextContent("Backend unavailable");
  });
});

function mockDashboardFetch() {
  globalThis.fetch = vi
    .fn()
    .mockResolvedValueOnce(ok(dashboardFixture))
    .mockResolvedValueOnce(ok(slaFixture)) as typeof fetch;
}

function ok(data: unknown): Response {
  return {
    ok: true,
    status: 200,
    json: async () => ({ status: "ok", data })
  } as Response;
}
