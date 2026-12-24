import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ApiError, evaApi } from "../../api/client";
import type { WorkspaceUser } from "../../api/client";
import { render, testUser } from "../../test/render";
import { UsersPage } from "./UsersPage";

const buyer: WorkspaceUser = {
  user_id: "user-2",
  email: "buyer@example.test",
  display_name: "Buyer",
  roles: ["buyer"],
  is_active: true,
  must_change_password: false,
  created_at: "2027-01-04T09:00:00+00:00",
  last_login_at: null
};
const own: WorkspaceUser = {
  ...buyer,
  user_id: testUser.user_id,
  display_name: "Admin Test",
  email: "admin@example.test",
  roles: ["admin"]
};

const openSheet = async (name: string) => {
  await userEvent.click(await screen.findByRole("button", { name }));
  return screen.getByRole("dialog", { name });
};

describe("UsersPage", () => {
  beforeEach(() => {
    vi.spyOn(evaApi, "getUsers").mockResolvedValue({ users: [own, buyer] });
  });
  afterEach(() => vi.restoreAllMocks());

  it("creates an account and shows its temporary password once", async () => {
    const create = vi
      .spyOn(evaApi, "createUser")
      .mockResolvedValue({ user: { ...buyer, email: "new@example.test" }, temporary_password: "temp-123" });
    render(<UsersPage />);
    await userEvent.click(screen.getByRole("button", { name: "Créer un compte" }));
    const dialog = screen.getByRole("dialog", { name: "Créer un compte" });
    await userEvent.type(within(dialog).getByLabelText("Nom"), "New User");
    await userEvent.type(within(dialog).getByLabelText("Adresse e-mail"), "new@example.test");
    await userEvent.click(within(dialog).getByRole("button", { name: "Créer un compte" }));

    expect(await screen.findByText("temp-123")).toBeInTheDocument();
    expect(create).toHaveBeenCalledWith({ email: "new@example.test", display_name: "New User", roles: ["buyer"] });
    await userEvent.click(screen.getByRole("button", { name: "Je l'ai transmis" }));
    expect(screen.queryByText("temp-123")).not.toBeInTheDocument();
  });

  it("saves roles only when asked, and reports a refusal", async () => {
    const update = vi.spyOn(evaApi, "updateUser").mockRejectedValue(new ApiError("Il faut un administrateur.", 409));
    render(<UsersPage />);
    const sheet = await openSheet("Buyer");
    const save = within(sheet).getByRole("button", { name: "Enregistrer les rôles" });
    expect(save).toBeDisabled();
    await userEvent.click(within(sheet).getByRole("checkbox", { name: "Validateur" }));
    expect(update).not.toHaveBeenCalled();
    await userEvent.click(save);
    expect(update).toHaveBeenCalledWith("user-2", { roles: ["buyer", "validator"] });
    expect(await within(sheet).findByRole("alert")).toHaveTextContent("Il faut un administrateur.");
  });

  it("refuses an account without any role", async () => {
    render(<UsersPage />);
    const sheet = await openSheet("Buyer");
    await userEvent.click(within(sheet).getByRole("checkbox", { name: "Acheteur" }));
    expect(within(sheet).getByRole("alert")).toHaveTextContent("Choisissez au moins un rôle.");
    expect(within(sheet).getByRole("button", { name: "Enregistrer les rôles" })).toBeDisabled();
  });

  it("resets a password after a confirmation", async () => {
    const reset = vi.spyOn(evaApi, "resetUserPassword").mockResolvedValue({ temporary_password: "temp-456" });
    render(<UsersPage />);
    await userEvent.click(within(await openSheet("Buyer")).getByRole("button", { name: "Réinitialiser le mot de passe" }));
    expect(reset).not.toHaveBeenCalled();
    const question = screen.getByRole("dialog", { name: "Réinitialiser le mot de passe ?" });
    await userEvent.click(within(question).getByRole("button", { name: "Réinitialiser le mot de passe" }));
    expect(await screen.findByText("temp-456")).toBeInTheDocument();
    expect(reset).toHaveBeenCalledWith("user-2");
  });

  it("deactivates after a confirmation", async () => {
    const update = vi.spyOn(evaApi, "updateUser").mockResolvedValue({ user: { ...buyer, is_active: false } });
    render(<UsersPage />);
    await userEvent.click(within(await openSheet("Buyer")).getByRole("button", { name: "Désactiver le compte" }));
    const question = screen.getByRole("dialog", { name: "Désactiver ce compte ?" });
    await userEvent.click(within(question).getByRole("button", { name: "Désactiver le compte" }));
    await waitFor(() => expect(update).toHaveBeenCalledWith("user-2", { is_active: false }));
  });

  it("leaves one's own account to another administrator", async () => {
    render(<UsersPage />);
    const sheet = await openSheet("Admin Test");
    expect(within(sheet).getByText(/C'est votre compte/)).toBeInTheDocument();
    expect(within(sheet).queryByRole("checkbox")).not.toBeInTheDocument();
    expect(within(sheet).getAllByRole("button")).toHaveLength(1);
  });

  it("offers a retry when the accounts cannot be read", async () => {
    vi.mocked(evaApi.getUsers).mockRejectedValueOnce(new ApiError("Service indisponible.", 503));
    render(<UsersPage />);
    expect(await screen.findByRole("alert")).toHaveTextContent("Service indisponible.");
    await userEvent.click(screen.getByRole("button", { name: "Réessayer" }));
    expect(await screen.findByRole("button", { name: "Buyer" })).toBeInTheDocument();
  });
});
