import { screen, within } from "@testing-library/react";
import { render } from "../test/render";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { evaApi } from "../api/client";
import { AppRoutes } from "../routes/AppRoutes";
import { mockFetch, tendersFixture } from "../test/mockApi";

const routerFuture = { v7_startTransition: true, v7_relativeSplatPath: true };

describe("TendersPage", () => {
  beforeEach(() => {
    mockFetch();
  });

  afterEach(() => vi.restoreAllMocks());

  it("renders the reference-style Tender Registry header, metrics, and filters", async () => {
    render(
      <MemoryRouter initialEntries={["/admin/tenders"]} future={routerFuture}>
        <AppRoutes />
      </MemoryRouter>
    );

    expect(await screen.findByRole("heading", { name: /^tender registry$/i })).toBeInTheDocument();
    expect(screen.getByText(/read-only registry of persisted tender references/i)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /^export$/i })).toBeInTheDocument();

    const metrics = screen.getByLabelText(/tender registry metrics/i);
    expect(within(metrics).getAllByRole("article")).toHaveLength(5);
    for (const label of ["Total Tenders", "Intake Started", "Suppliers Involved", "Pending Validation", "Last Updated"]) {
      expect(within(metrics).getByText(label)).toBeInTheDocument();
    }
    expect(metricValue(metrics, "Total Tenders")).toBe("2");
    expect(metricValue(metrics, "Intake Started")).toBe("2");
    expect(metricValue(metrics, "Suppliers Involved")).toBe("0");
    expect(metricValue(metrics, "Pending Validation")).toBe("0");
    expect(within(metrics).getByText(/24 Jul\. 2026/i)).toBeInTheDocument();

    const filters = screen.getByLabelText(/search and filters/i);
    expect(within(filters).getByPlaceholderText(/search by tender name/i)).toBeInTheDocument();
    expect(within(filters).getByLabelText(/lifecycle/i)).toBeInTheDocument();
    expect(within(filters).getByLabelText(/validation/i)).toBeInTheDocument();
    expect(within(filters).getByRole("button", { name: /more filters/i })).toBeInTheDocument();
    expect(within(filters).getByRole("button", { name: /clear filters/i })).toBeInTheDocument();
  });

  it("counts only tenders whose validation is actually pending", async () => {
    const [tender] = tendersFixture.tenders;
    const statuses = ["pending", null, "not_requested", "approved", "rejected"];
    vi.spyOn(evaApi, "getTenders").mockResolvedValue({
      tenders: statuses.map((validation_status, index) => ({
        ...tender,
        tender_reference: `RFP-${index}`,
        validation_status
      })),
      pagination: { ...tendersFixture.pagination, returned: 5, total: 5 }
    });
    render(
      <MemoryRouter initialEntries={["/admin/tenders"]} future={routerFuture}>
        <AppRoutes />
      </MemoryRouter>
    );

    await screen.findByRole("table");
    expect(metricValue(screen.getByLabelText(/tender registry metrics/i), "Pending Validation")).toBe("1");
  });

  it("renders the Tender Registry table, pagination, security banner, and active sidebar item", async () => {
    render(
      <MemoryRouter initialEntries={["/admin/tenders"]} future={routerFuture}>
        <AppRoutes />
      </MemoryRouter>
    );

    const table = await screen.findByRole("table");
    for (const header of ["Tender", "Lifecycle", "Suppliers", "Best supplier", "Validation", "Updated", "Actions"]) {
      expect(within(table).getByRole("columnheader", { name: header })).toBeInTheDocument();
    }
    expect(within(table).getAllByRole("row")).toHaveLength(3);
    expect(within(table).getAllByText("RFP-2026-DRAFT")).toHaveLength(2);
    expect(within(table).getAllByText("RFP-2026-RUNTIME-UI")).toHaveLength(2);
    expect(within(table).getAllByText(/intake started/i)).toHaveLength(2);
    expect(within(table).getAllByText(/not requested/i)).toHaveLength(2);

    expect(screen.getByText(/showing 2 of 2 results/i)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /previous/i })).toBeDisabled();
    expect(screen.getByRole("button", { name: /^1$/i })).toHaveAttribute("aria-current", "page");
    expect(screen.getByRole("button", { name: /next/i })).toBeDisabled();

    expect(screen.getByText(/your data is secure and confidential/i)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /security overview/i })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /tender registry/i })).toHaveAttribute("aria-current", "page");
  });

  it("links registry rows to the Tender Detail Workspace", async () => {
    render(
      <MemoryRouter initialEntries={["/admin/tenders"]} future={routerFuture}>
        <AppRoutes />
      </MemoryRouter>
    );

    const table = await screen.findByRole("table");
    expect(within(table).getAllByRole("link", { name: /rfp-2026-draft/i })[0]).toHaveAttribute(
      "href",
      "/admin/tenders/RFP-2026-DRAFT"
    );
    expect(
      screen.getByRole("link", { name: /open tender workspace for rfp-2026-draft/i })
    ).toHaveAttribute("href", "/admin/tenders/RFP-2026-DRAFT");
  });

  it("keeps search wired to the existing tender query parameter", async () => {
    const user = userEvent.setup();
    render(
      <MemoryRouter initialEntries={["/admin/tenders"]} future={routerFuture}>
        <AppRoutes />
      </MemoryRouter>
    );

    await screen.findByRole("heading", { name: /^tender registry$/i });
    await user.type(screen.getByPlaceholderText(/search by tender name/i), "draft");

    expect(await screen.findByDisplayValue("draft")).toBeInTheDocument();
  });
});

function metricValue(metrics: HTMLElement, label: string): string | null | undefined {
  return within(metrics).getByText(label).closest("article")?.querySelector("strong")?.textContent;
}
