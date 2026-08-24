import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { evaApi } from "../api/client";
import { AuthProvider, usePermission } from "./AuthContext";
import { buildUser, defaultUser, setAuthSessionUser } from "./session";
import type { AuthenticatedUser } from "./session";

describe("AuthContext API identity", () => {
  beforeEach(() => {
    setAuthSessionUser(defaultUser);
    globalThis.fetch = vi.fn(async () => ({
      ok: true,
      status: 200,
      json: async () => ({
        status: "ok",
        data: { tenders: [], pagination: { total: 0, returned: 0, has_more: false } }
      })
    })) as unknown as typeof fetch;
  });

  it("sends reviewer role headers from the reviewer context", async () => {
    render(<IdentityProbe user={reviewerUser()} permission="validation.decide" />);

    await userEvent.click(screen.getByRole("button", { name: /load tenders/i }));

    expect(screen.getByText("allowed")).toBeInTheDocument();
    await expectHeader("X-EVA-Roles", "reviewer");
    await expectHeader("X-EVA-User-Email", "reviewer@example.test");
  });

  it("sends procurement_user role headers from the procurement user context", async () => {
    render(<IdentityProbe user={procurementUser()} permission="validation.decide" />);

    await userEvent.click(screen.getByRole("button", { name: /load tenders/i }));

    expect(screen.getByText("blocked")).toBeInTheDocument();
    await expectHeader("X-EVA-Roles", "procurement_user");
    await expectHeader("X-EVA-User-Id", "user-42");
  });

  it("sends custom user ID and email from AuthProvider through the API client", async () => {
    const custom = buildUser({
      user_id: "custom-user",
      email: "custom@example.test",
      username: "custom.username",
      display_name: "Custom Reviewer",
      roles: ["reviewer"]
    });

    render(<IdentityProbe user={custom} permission="validation.decide" />);

    await userEvent.click(screen.getByRole("button", { name: /load tenders/i }));

    await expectHeader("X-EVA-User-Id", "custom-user");
    await expectHeader("X-EVA-User-Email", "custom@example.test");
    await expectHeader("X-EVA-Username", "custom.username");
  });

  it("keeps the default development principal when explicitly used", async () => {
    render(<IdentityProbe user={defaultUser} permission="workflow.start" />);

    await userEvent.click(screen.getByRole("button", { name: /load tenders/i }));

    expect(screen.getByText("allowed")).toBeInTheDocument();
    await expectHeader("X-EVA-Roles", "procurement_manager");
    await expectHeader("X-EVA-User-Email", "development.user@eva.local");
  });

  it("keeps UI permissions and API request headers aligned for the current principal", async () => {
    render(<IdentityProbe user={procurementUser()} permission="validation.decide" />);

    await userEvent.click(screen.getByRole("button", { name: /load tenders/i }));

    expect(screen.getByText("blocked")).toBeInTheDocument();
    await expectHeader("X-EVA-Roles", "procurement_user");
    expect(lastHeaders()["X-EVA-Roles"]).not.toBe("procurement_manager");
  });
});

function IdentityProbe({
  user,
  permission
}: {
  user: AuthenticatedUser;
  permission: string;
}) {
  return (
    <AuthProvider user={user}>
      <Probe permission={permission} />
    </AuthProvider>
  );
}

function Probe({ permission }: { permission: string }) {
  const allowed = usePermission(permission);
  return (
    <>
      <span>{allowed ? "allowed" : "blocked"}</span>
      <button type="button" onClick={() => void evaApi.getTenders({})}>
        Load tenders
      </button>
    </>
  );
}

function reviewerUser(): AuthenticatedUser {
  return buildUser({
    user_id: "reviewer-42",
    email: "reviewer@example.test",
    username: "reviewer",
    display_name: "Review User",
    roles: ["reviewer"]
  });
}

function procurementUser(): AuthenticatedUser {
  return buildUser({
    user_id: "user-42",
    email: "user@example.test",
    username: "procurement.user",
    display_name: "Procurement User",
    roles: ["procurement_user"]
  });
}

async function expectHeader(name: string, value: string): Promise<void> {
  await waitFor(() => {
    expect(lastHeaders()[name]).toBe(value);
  });
}

function lastHeaders(): Record<string, string> {
  const calls = (fetch as unknown as { mock: { calls: Array<[string, RequestInit | undefined]> } }).mock.calls;
  const headers = calls[calls.length - 1]?.[1]?.headers;
  return headers as Record<string, string>;
}
