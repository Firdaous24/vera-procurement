import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { EVARole, SessionUser } from "../auth/session";
import { mockFetch } from "../test/mockApi";
import { render, testUser } from "../test/render";
import { AppRoutes } from "./AppRoutes";

const rights: Record<EVARole, string[]> = {
  buyer: ["assistant.use", "action.manage"],
  validator: ["validation.decide"],
  admin: ["admin.access"]
};
const person = (...roles: EVARole[]): SessionUser => ({
  ...testUser,
  roles,
  permissions: roles.flatMap((role) => rights[role])
});

function show(address: string, options: Parameters<typeof render>[1] = {}) {
  return render(
    <MemoryRouter initialEntries={[address]} future={{ v7_startTransition: true, v7_relativeSplatPath: true }}>
      <AppRoutes />
    </MemoryRouter>,
    options
  );
}

const menu = () => screen.getByRole("navigation", { name: "Menu principal" });
const entries = () => within(menu()).getAllByRole("link").map((link) => link.textContent);
const account = () => screen.getByRole("button", { name: /Development User/ });

describe("AppRoutes", () => {
  beforeEach(() => {
    localStorage.clear();
    document.documentElement.removeAttribute("data-theme");
    mockFetch();
  });

  it.each([
    [["buyer"], ["Accueil", "Appels d'offres", "Assistant", "Mes actions"]],
    [["validator"], ["Accueil", "À valider", "Appels d'offres", "Journal"]],
    [["admin"], ["Accueil", "Utilisateurs", "Connexions", "Appels d'offres", "Journal"]]
  ] as Array<[EVARole[], string[]]>)("gives %s a menu of its own", (roles, expected) => {
    show("/missing", { user: person(...roles) });
    expect(entries()).toEqual(expected);
    expect(within(menu()).queryByRole("button", { name: "Plus" })).not.toBeInTheDocument();
  });

  it("joins the menus of several roles without duplicates, and folds the rest", async () => {
    show("/missing", { user: person("buyer", "validator", "admin") });
    expect(entries()).toEqual([
      "Accueil",
      "À valider",
      "Appels d'offres",
      "Assistant",
      "Mes actions",
      "Utilisateurs",
      "Connexions",
      "Journal"
    ]);
    const more = within(menu()).getByRole("button", { name: "Plus" });
    expect(more).toHaveAttribute("aria-expanded", "false");
    await userEvent.click(more);
    expect(more).toHaveAttribute("aria-expanded", "true");
    await userEvent.click(within(menu()).getByRole("link", { name: "Connexions" }));
    expect(await screen.findByRole("heading", { name: "Connexions" })).toBeInTheDocument();
    expect(more).toHaveAttribute("aria-expanded", "false");
  });

  it.each(["/", "/dashboard", "/admin/dashboard"])("opens the home page at %s", async (address) => {
    show(address);
    expect(await screen.findByRole("heading", { name: "Accueil" })).toBeInTheDocument();
    expect(within(menu()).getByRole("link", { name: "Accueil" })).toHaveAttribute("aria-current", "page");
  });

  it("opens the assistant for a buyer, and the home page for the others", async () => {
    const { unmount } = show("/assistant");
    expect(await screen.findByRole("heading", { name: "Que voulez-vous acheter, et pour qui ?" })).toBeInTheDocument();
    unmount();
    show("/assistant", { user: person("validator") });
    expect(await screen.findByRole("heading", { name: "Accueil" })).toBeInTheDocument();
  });

  it("moves the focus to the new page", async () => {
    show("/missing");
    await userEvent.click(within(menu()).getByRole("link", { name: "Mes actions" }));
    expect(await screen.findByRole("heading", { name: "Mes actions" })).toBeInTheDocument();
    expect(screen.getByRole("main")).toHaveFocus();
  });

  it("opens the detail of an action", async () => {
    show("/admin/actions");
    await userEvent.click(await screen.findByRole("link", { name: "Donner une décision" }));
    expect(await screen.findByRole("heading", { level: 1, name: "Donner une décision" })).toBeInTheDocument();
    expect(await screen.findByRole("link", { name: "Donner ma décision" })).toBeInTheDocument();
  });

  it.each(["/sla", "/admin/sla"])("leads from %s to the due dates", async (address) => {
    show(address);
    expect(await screen.findByRole("button", { name: "Échéances" })).toHaveAttribute("aria-pressed", "true");
  });

  it("opens a tender from the registry", async () => {
    show("/admin/tenders");
    await userEvent.click(await screen.findByRole("button", { name: "Ordinateurs portables" }));
    await userEvent.click(await screen.findByRole("link", { name: "Ouvrir le dossier complet" }));
    expect(await screen.findByRole("link", { name: /^Offres reçues/ })).toBeInTheDocument();
    expect(screen.getByRole("heading", { level: 1, name: "Ordinateurs portables" })).toBeInTheDocument();
  });

  it("keeps the former address of a tender", async () => {
    show("/tenders/RFP-2026-DRAFT");
    expect(await screen.findByRole("heading", { name: "RFP-2026-DRAFT" })).toBeInTheDocument();
  });

  it("unfolds the menu of a phone and folds it once a page is chosen", async () => {
    show("/missing");
    const button = screen.getByRole("button", { name: "Menu" });
    expect(button).toHaveAttribute("aria-expanded", "false");
    await userEvent.click(button);
    expect(button).toHaveAttribute("aria-expanded", "true");
    expect(menu()).toHaveClass("open");
    await userEvent.click(within(menu()).getByRole("link", { name: "Accueil" }));
    await waitFor(() => expect(menu()).not.toHaveClass("open"));
  });

  it("remembers the chosen theme", async () => {
    const { unmount } = show("/missing");
    await userEvent.click(screen.getByRole("button", { name: "Passer au thème sombre" }));
    expect(document.documentElement.dataset.theme).toBe("dark");
    expect(localStorage.getItem("eva.theme")).toBe("dark");
    unmount();
    show("/missing");
    expect(screen.getByRole("button", { name: "Passer au thème clair" })).toBeInTheDocument();
  });

  it("folds the account list on Escape and on a click elsewhere", async () => {
    show("/missing");
    account().focus();
    await userEvent.keyboard("{Enter}");
    expect(account()).toHaveAttribute("aria-expanded", "true");
    await userEvent.keyboard("{Escape}");
    expect(account()).toHaveAttribute("aria-expanded", "false");
    expect(account()).toHaveFocus();
    await userEvent.click(account());
    await userEvent.click(document.body);
    expect(account()).toHaveAttribute("aria-expanded", "false");
  });

  it("leads to the account page and signs out", async () => {
    const signOut = vi.fn(async () => undefined);
    show("/missing", { signOut });
    await userEvent.click(account());
    await userEvent.click(screen.getByRole("link", { name: "Mon compte" }));
    expect(await screen.findByRole("heading", { name: "Mon compte" })).toBeInTheDocument();
    expect(screen.getByText("Acheteur, Validateur", { selector: "dd" })).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Se déconnecter" }));
    expect(signOut).toHaveBeenCalledOnce();
  });

  it("says that signing out failed", async () => {
    show("/missing", {
      signOut: async () => {
        throw new TypeError("Failed to fetch");
      }
    });
    await userEvent.click(screen.getByRole("button", { name: "Se déconnecter" }));
    expect(await screen.findByText(/toujours connecté/)).toBeInTheDocument();
  });

  it.each(["/admin/users", "/admin/connections", "/approvals", "/missing"])(
    "does not open %s without the right to it",
    (address) => {
      show(address, { user: person("buyer") });
      expect(screen.getByRole("heading", { name: "Page introuvable" })).toBeInTheDocument();
      expect(screen.getByRole("link", { name: "Retour à l'accueil" })).toHaveAttribute("href", "/");
    }
  );

  it("opens the users page for an administrator", async () => {
    show("/admin/users", { user: person("admin") });
    expect(await screen.findByRole("heading", { name: "Utilisateurs" })).toBeInTheDocument();
  });
});
