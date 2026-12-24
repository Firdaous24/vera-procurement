import { act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { evaApi } from "../api/client";
import { testUser } from "../test/render";
import { AuthProvider, useAuthSession } from "./AuthContext";
import { setCsrfToken } from "./session";
import type { SessionUser } from "./session";

const draftKey = "eva.procurementAssistant.state.v1";
type Reply = { status: number; body: unknown };
let replies: Record<string, Reply>;
const requests: Array<{ url: string; init?: RequestInit }> = [];

function session(changes: Partial<SessionUser> = {}): Reply {
  return ok({ user: { ...testUser, ...changes }, csrf_token: "csrf-1" });
}

function ok(data: unknown): Reply {
  return { status: 200, body: { status: "ok", data } };
}

function refuse(status: number, detail: string): Reply {
  return { status, body: { detail } };
}

describe("AuthProvider", () => {
  beforeEach(() => {
    localStorage.clear();
    setCsrfToken(null);
    requests.length = 0;
    replies = { "/auth/me": refuse(401, "Authentication is required.") };
    globalThis.fetch = vi.fn(async (url: string, init?: RequestInit) => {
      requests.push({ url, init });
      const reply = replies[url.replace(/^https?:\/\/[^/]+/, "").split("?")[0]];
      if (!reply) throw new TypeError("Failed to fetch");
      return { ok: reply.status < 400, status: reply.status, json: async () => reply.body };
    }) as unknown as typeof fetch;
  });

  afterEach(() => vi.restoreAllMocks());

  it("hides the application until the user signs in", async () => {
    renderApp();
    await screen.findByRole("heading", { name: "Se connecter" });
    expect(screen.queryByText("Private content")).not.toBeInTheDocument();

    replies["/auth/login"] = session();
    replies["/auth/me"] = session();
    await userEvent.type(screen.getByLabelText("Adresse e-mail"), "buyer@example.test");
    await userEvent.type(screen.getByLabelText("Mot de passe"), "a long password");
    await userEvent.click(screen.getByRole("button", { name: "Se connecter" }));

    expect(await screen.findByText("Private content")).toBeInTheDocument();
  });

  it("shows the server message when credentials are refused", async () => {
    replies["/auth/login"] = refuse(401, "Incorrect email or password.");
    renderApp();
    await userEvent.type(await screen.findByLabelText("Adresse e-mail"), "buyer@example.test");
    await userEvent.type(screen.getByLabelText("Mot de passe"), "wrong");
    await userEvent.click(screen.getByRole("button", { name: "Se connecter" }));

    expect(await screen.findByRole("alert")).toHaveTextContent("L'adresse ou le mot de passe est incorrect.");
    expect(screen.getByLabelText("Mot de passe")).toHaveValue("");
  });

  it("explains a session cookie that the browser did not keep", async () => {
    replies["/auth/login"] = session();
    renderApp();
    await userEvent.type(await screen.findByLabelText("Adresse e-mail"), "buyer@example.test");
    await userEvent.type(screen.getByLabelText("Mot de passe"), "a long password");
    await userEvent.click(screen.getByRole("button", { name: "Se connecter" }));

    expect(await screen.findByRole("alert")).toHaveTextContent("même nom de serveur");
  });

  it("distinguishes an unreachable server from a missing session", async () => {
    delete replies["/auth/me"];
    renderApp();
    await screen.findByRole("heading", { name: "Serveur indisponible" });
    replies["/auth/me"] = session();
    await userEvent.click(screen.getByRole("button", { name: "Réessayer" }));
    expect(await screen.findByText("Private content")).toBeInTheDocument();
  });

  it("requires a temporary password to be replaced", async () => {
    replies["/auth/me"] = session({ must_change_password: true });
    replies["/auth/password"] = session();
    renderApp();
    await screen.findByRole("heading", { name: "Choisissez votre mot de passe" });
    expect(screen.queryByText("Private content")).not.toBeInTheDocument();

    await userEvent.type(screen.getByLabelText("Mot de passe actuel"), "temporary");
    await userEvent.type(screen.getByLabelText(/^Nouveau mot de passe/), "a long new password");
    await userEvent.type(screen.getByLabelText("Confirmer le nouveau mot de passe"), "something else");
    await userEvent.click(screen.getByRole("button", { name: "Changer le mot de passe" }));
    expect(screen.getByRole("alert")).toHaveTextContent("différents");

    await userEvent.clear(screen.getByLabelText("Confirmer le nouveau mot de passe"));
    await userEvent.type(screen.getByLabelText("Confirmer le nouveau mot de passe"), "a long new password");
    await userEvent.click(screen.getByRole("button", { name: "Changer le mot de passe" }));
    expect(await screen.findByText("Private content")).toBeInTheDocument();
  });

  it("sends the CSRF token and never an identity header", async () => {
    replies["/auth/me"] = session();
    replies["/procurement/sessions"] = ok({});
    renderApp();
    await screen.findByText("Private content");
    await evaApi.createProcurementSession();

    const headers = requests[requests.length - 1].init?.headers as Record<string, string>;
    expect(headers["X-CSRF-Token"]).toBe("csrf-1");
    for (const { init } of requests) {
      expect(JSON.stringify(init?.headers ?? {})).not.toMatch(/x-eva/i);
    }
  });

  it("returns to sign-in when the session expires and keeps the draft", async () => {
    replies["/auth/me"] = session();
    replies["/tenders"] = refuse(401, "Your session has expired.");
    localStorage.setItem(draftKey, "draft");
    renderApp();
    await screen.findByText("Private content");
    await act(async () => {
      await evaApi.getTenders({}).catch(() => undefined);
    });

    expect(await screen.findByRole("status")).toHaveTextContent("session a expiré");
    expect(localStorage.getItem(draftKey)).toBe("draft");
  });

  it("signs out on the server and clears the draft", async () => {
    replies["/auth/me"] = session();
    replies["/auth/logout"] = ok({});
    localStorage.setItem(draftKey, "draft");
    window.history.replaceState(null, "", "/admin/users");
    renderApp();
    await userEvent.click(await screen.findByRole("button", { name: "Leave" }));

    await screen.findByRole("heading", { name: "Se connecter" });
    expect(requests.some(({ url }) => url.endsWith("/auth/logout"))).toBe(true);
    expect(window.location.pathname).toBe("/");
    expect(localStorage.getItem(draftKey)).toBeNull();
  });

  it("does not show a draft to a different user", async () => {
    localStorage.setItem("workspace.lastUserId", "someone-else");
    localStorage.setItem(draftKey, "draft");
    replies["/auth/me"] = session();
    renderApp();
    await screen.findByText("Private content");
    await waitFor(() => expect(localStorage.getItem(draftKey)).toBeNull());
  });

  it("gives unsent answers back to the user who wrote them", async () => {
    const draft = JSON.stringify({
      sessionId: "LOCAL",
      answeredQuestions: { project_overview_primary: { value: "Never sent", skipped: false } }
    });
    localStorage.setItem("workspace.lastUserId", "someone-else");
    localStorage.setItem(draftKey, draft);
    replies["/auth/me"] = session();
    const first = renderApp();
    await screen.findByText("Private content");
    expect(localStorage.getItem(draftKey)).toBeNull();
    first.unmount();

    replies["/auth/me"] = session({ user_id: "someone-else" });
    renderApp();
    await screen.findByText("Private content");
    expect(localStorage.getItem(draftKey)).toBe(draft);
  });
});

function renderApp() {
  return render(
    <AuthProvider>
      <Content />
    </AuthProvider>
  );
}

function Content() {
  const { signOut } = useAuthSession();
  return (
    <>
      <p>Private content</p>
      <button type="button" onClick={() => void signOut()}>
        Leave
      </button>
    </>
  );
}
