import { screen, within } from "@testing-library/react";
import { render, testUser } from "../test/render";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { AppRoutes } from "./AppRoutes";
import { mockFetch } from "../test/mockApi";

const routerFuture = { v7_startTransition: true, v7_relativeSplatPath: true };

describe("AppRoutes", () => {
  beforeEach(() => {
    localStorage.clear();
    document.documentElement.removeAttribute("data-theme");
    mockFetch();
  });

  it("renders the assistant at the root route", async () => {
    render(
      <MemoryRouter initialEntries={["/"]} future={routerFuture}>
        <AppRoutes />
      </MemoryRouter>
    );

    expect(
      await screen.findByRole("heading", { name: /hi development user, i'm eva/i })
    ).toBeInTheDocument();
  });

  it("places process controls in the sidebar without duplicating them in the assistant workspace", async () => {
    render(
      <MemoryRouter initialEntries={["/"]} future={routerFuture}>
        <AppRoutes />
      </MemoryRouter>
    );

    expect(
      await screen.findByRole("heading", { name: /hi development user, i'm eva/i })
    ).toBeInTheDocument();

    const sidebar = screen.getByLabelText(/main navigation/i);
    expect(within(sidebar).getByRole("link", { name: /^assistant$/i })).toHaveAttribute("aria-current", "page");
    expect(within(sidebar).getByRole("button", { name: /process map/i })).toBeInTheDocument();
    expect(within(sidebar).getByRole("button", { name: /project overview/i })).toBeInTheDocument();
    expect(screen.getAllByText(/process map/i)).toHaveLength(1);

    const conversation = screen.getByLabelText(/^conversation$/i);
    expect(within(conversation).queryByText(/process map/i)).not.toBeInTheDocument();
    expect(within(conversation).queryByRole("button", { name: /project overview/i })).not.toBeInTheDocument();
  });

  it("keeps the mobile sidebar toggle behavior", async () => {
    render(
      <MemoryRouter initialEntries={["/"]} future={routerFuture}>
        <AppRoutes />
      </MemoryRouter>
    );

    const sidebar = screen.getByLabelText(/main navigation/i);
    expect(sidebar).not.toHaveClass("open");

    await userEvent.click(screen.getByRole("button", { name: /open navigation/i }));
    expect(sidebar).toHaveClass("open");

    await userEvent.click(screen.getByRole("button", { name: /close navigation/i }));
    expect(sidebar).not.toHaveClass("open");
  });

  it("navigates to implemented routes", async () => {
    render(
      <MemoryRouter initialEntries={["/admin/dashboard"]} future={routerFuture}>
        <AppRoutes />
      </MemoryRouter>
    );

    await userEvent.click(screen.getByRole("link", { name: /managed actions/i }));

    expect(await screen.findByRole("heading", { name: /managed actions/i })).toBeInTheDocument();

    await userEvent.click(screen.getByRole("link", { name: /audit & timeline/i }));

    expect(await screen.findByRole("heading", { name: /audit & timeline/i })).toBeInTheDocument();
  });

  it("navigates between the assistant and administration screens", async () => {
    render(
      <MemoryRouter initialEntries={["/"]} future={routerFuture}>
        <AppRoutes />
      </MemoryRouter>
    );

    expect(
      await screen.findByRole("heading", { name: /hi development user, i'm eva/i })
    ).toBeInTheDocument();

    await userEvent.click(screen.getByRole("link", { name: /admin dashboard/i }));
    expect(
      await screen.findByRole("heading", { name: /administration dashboard/i })
    ).toBeInTheDocument();

    await userEvent.click(screen.getByRole("link", { name: /^assistant$/i }));
    expect(
      await screen.findByRole("heading", { name: /hi development user, i'm eva/i })
    ).toBeInTheDocument();
  });

  it("navigates from managed actions to the action detail page", async () => {
    render(
      <MemoryRouter initialEntries={["/admin/actions"]} future={routerFuture}>
        <AppRoutes />
      </MemoryRouter>
    );

    await userEvent.click(await screen.findByRole("link", { name: /review validation/i }));

    expect(await screen.findByRole("heading", { name: /managed action detail/i })).toBeInTheDocument();
    expect(screen.getByText("RFP-2026-IT:review_validation")).toBeInTheDocument();
  });

  it("opens a tender workspace from the Tender Registry route", async () => {
    render(
      <MemoryRouter initialEntries={["/admin/tenders"]} future={routerFuture}>
        <AppRoutes />
      </MemoryRouter>
    );

    const draftLinks = await screen.findAllByRole("link", { name: /rfp-2026-draft/i });
    await userEvent.click(draftLinks[0]);

    expect(await screen.findByRole("heading", { name: "RFP-2026-DRAFT" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /supplier responses/i })).toBeInTheDocument();
  });

  it("redirects legacy tender detail URLs to the admin workspace", async () => {
    render(
      <MemoryRouter initialEntries={["/tenders/RFP-2026-DRAFT"]} future={routerFuture}>
        <AppRoutes />
      </MemoryRouter>
    );

    expect(await screen.findByRole("heading", { name: "RFP-2026-DRAFT" })).toBeInTheDocument();
  });

  it("opens and closes the empty notification popover", async () => {
    render(
      <MemoryRouter initialEntries={["/missing"]} future={routerFuture}>
        <AppRoutes />
      </MemoryRouter>
    );

    const notificationButton = screen.getByRole("button", { name: /notifications/i });
    expect(notificationButton).toHaveAttribute("aria-expanded", "false");
    expect(screen.queryByText("You're all caught up")).not.toBeInTheDocument();
    expect(screen.queryByText(/unread/i)).not.toBeInTheDocument();

    await userEvent.click(notificationButton);

    expect(notificationButton).toHaveAttribute("aria-expanded", "true");
    expect(screen.getByRole("dialog", { name: /notifications/i })).toBeInTheDocument();
    expect(screen.getByText("You're all caught up")).toBeInTheDocument();
    expect(screen.getByText("No new notifications.")).toBeInTheDocument();

    await userEvent.click(document.body);
    expect(screen.queryByRole("dialog", { name: /notifications/i })).not.toBeInTheDocument();
  });

  it("toggles light and dark mode and persists the selected theme", async () => {
    render(
      <MemoryRouter initialEntries={["/missing"]} future={routerFuture}>
        <AppRoutes />
      </MemoryRouter>
    );

    const themeButton = screen.getByRole("button", { name: /switch to dark mode/i });

    await userEvent.click(themeButton);

    expect(document.documentElement.dataset.theme).toBe("dark");
    expect(localStorage.getItem("eva.theme")).toBe("dark");
    expect(screen.getByRole("button", { name: /switch to light mode/i })).toBeInTheDocument();
  });

  it("restores the saved theme on render", () => {
    localStorage.setItem("eva.theme", "dark");

    render(
      <MemoryRouter initialEntries={["/missing"]} future={routerFuture}>
        <AppRoutes />
      </MemoryRouter>
    );

    expect(document.documentElement.dataset.theme).toBe("dark");
    expect(screen.getByRole("button", { name: /switch to light mode/i })).toBeInTheDocument();
  });

  it("opens the account dropdown from the account area and exposes settings there", async () => {
    render(
      <MemoryRouter initialEntries={["/missing"]} future={routerFuture}>
        <AppRoutes />
      </MemoryRouter>
    );

    expect(screen.queryByRole("button", { name: /settings and theme/i })).not.toBeInTheDocument();
    const accountButton = screen.getByRole("button", { name: /open account menu/i });

    await userEvent.click(within(accountButton).getByText("Development User"));

    expect(accountButton).toHaveAttribute("aria-expanded", "true");
    expect(screen.getByRole("menu", { name: /account menu/i })).toBeInTheDocument();
    expect(screen.getByRole("menuitem", { name: /my profile/i })).toBeInTheDocument();
    expect(screen.getByRole("menuitem", { name: /account settings/i })).toBeInTheDocument();
    expect(screen.getByRole("menuitem", { name: /preferences/i })).toBeInTheDocument();
    expect(screen.getByRole("menuitem", { name: /sign out/i })).toBeInTheDocument();
  });

  it("opens the same account dropdown from avatar and chevron clicks", async () => {
    render(
      <MemoryRouter initialEntries={["/missing"]} future={routerFuture}>
        <AppRoutes />
      </MemoryRouter>
    );

    const accountButton = screen.getByRole("button", { name: /open account menu/i });

    await userEvent.click(within(accountButton).getByText("DU"));
    expect(screen.getByRole("menu", { name: /account menu/i })).toBeInTheDocument();

    await userEvent.click(accountButton);
    expect(screen.queryByRole("menu", { name: /account menu/i })).not.toBeInTheDocument();

    const chevron = accountButton.querySelector(".account-chevron");
    expect(chevron).not.toBeNull();
    await userEvent.click(chevron as Element);
    expect(screen.getByRole("menu", { name: /account menu/i })).toBeInTheDocument();
  });

  it("closes the account dropdown on outside click and Escape", async () => {
    render(
      <MemoryRouter initialEntries={["/missing"]} future={routerFuture}>
        <AppRoutes />
      </MemoryRouter>
    );

    const accountButton = screen.getByRole("button", { name: /open account menu/i });
    await userEvent.click(accountButton);
    expect(screen.getByRole("menu", { name: /account menu/i })).toBeInTheDocument();

    await userEvent.click(document.body);
    expect(screen.queryByRole("menu", { name: /account menu/i })).not.toBeInTheDocument();

    await userEvent.click(accountButton);
    await userEvent.keyboard("{Escape}");
    expect(screen.queryByRole("menu", { name: /account menu/i })).not.toBeInTheDocument();
  });

  it("supports keyboard activation for account settings and sign out cleanup", async () => {
    const signOut = vi.fn(async () => undefined);
    render(
      <MemoryRouter initialEntries={["/missing"]} future={routerFuture}>
        <AppRoutes />
      </MemoryRouter>,
      { signOut }
    );

    const accountButton = screen.getByRole("button", { name: /open account menu/i });
    accountButton.focus();
    await userEvent.keyboard("{Enter}");

    const settingsItem = screen.getByRole("menuitem", { name: /account settings/i });
    settingsItem.focus();
    await userEvent.keyboard(" ");
    expect(screen.getByRole("dialog", { name: /account settings/i })).toBeInTheDocument();

    await userEvent.click(screen.getByRole("button", { name: /close account dialog/i }));
    await userEvent.click(accountButton);
    await userEvent.click(screen.getByRole("menuitem", { name: /sign out/i }));

    expect(signOut).toHaveBeenCalledOnce();
  });

  it("limits navigation to what the user's roles allow", async () => {
    const validator = { ...testUser, roles: ["validator" as const], permissions: ["validation.decide"] };
    const { unmount } = render(
      <MemoryRouter initialEntries={["/"]} future={routerFuture}>
        <AppRoutes />
      </MemoryRouter>,
      { user: validator }
    );
    const sidebar = screen.getByLabelText(/main navigation/i);
    expect(within(sidebar).queryByRole("link", { name: /^assistant$/i })).not.toBeInTheDocument();
    expect(within(sidebar).queryByRole("link", { name: "Users" })).not.toBeInTheDocument();
    expect(within(sidebar).getByRole("link", { name: "Tender Registry" })).toHaveAttribute("aria-current", "page");
    unmount();

    render(
      <MemoryRouter initialEntries={["/admin/users"]} future={routerFuture}>
        <AppRoutes />
      </MemoryRouter>,
      { user: { ...testUser, roles: ["admin"], permissions: ["admin.access"] } }
    );
    expect(await screen.findByRole("heading", { name: "Users" })).toBeInTheDocument();
  });

  it("renders a not found page", () => {
    render(
      <MemoryRouter initialEntries={["/missing"]} future={routerFuture}>
        <AppRoutes />
      </MemoryRouter>
    );

    expect(screen.getByRole("heading", { name: /page not found/i })).toBeInTheDocument();
  });
});
