import { screen, within } from "@testing-library/react";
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
const own: WorkspaceUser = { ...buyer, user_id: testUser.user_id, email: "admin@example.test", roles: ["admin"] };

describe("UsersPage", () => {
  beforeEach(() => {
    vi.spyOn(evaApi, "getUsers").mockResolvedValue({ users: [own, buyer] });
    vi.spyOn(window, "confirm").mockReturnValue(true);
  });

  afterEach(() => vi.restoreAllMocks());

  it("creates an account and shows its temporary password once", async () => {
    const create = vi
      .spyOn(evaApi, "createUser")
      .mockResolvedValue({ user: { ...buyer, email: "new@example.test" }, temporary_password: "temp-123" });
    render(<UsersPage />);
    await userEvent.type(screen.getByLabelText("Name"), "New User");
    await userEvent.type(screen.getByLabelText("Email"), "new@example.test");
    await userEvent.click(screen.getByRole("button", { name: "Create user" }));

    expect(await screen.findByText("temp-123")).toBeInTheDocument();
    expect(create).toHaveBeenCalledWith({
      email: "new@example.test",
      display_name: "New User",
      roles: ["buyer"]
    });
    await userEvent.click(screen.getByRole("button", { name: "Hide" }));
    expect(screen.queryByText("temp-123")).not.toBeInTheDocument();
  });

  it("changes roles and reports a refusal", async () => {
    const update = vi
      .spyOn(evaApi, "updateUser")
      .mockRejectedValue(new ApiError("At least one active administrator is required.", 409));
    render(<UsersPage />);
    const roles = await screen.findByRole("group", { name: "Roles of buyer@example.test" });
    await userEvent.click(within(roles).getByLabelText("Validateur"));

    expect(update).toHaveBeenCalledWith("user-2", { roles: ["buyer", "validator"] });
    expect(await screen.findByRole("alert")).toHaveTextContent("At least one active administrator");
  });

  it("resets a password, but not the administrator's own", async () => {
    vi.spyOn(evaApi, "resetUserPassword").mockResolvedValue({ temporary_password: "temp-456" });
    render(<UsersPage />);
    expect(await screen.findByText("Your account")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Reset password" }));
    expect(await screen.findByText("temp-456")).toBeInTheDocument();
  });
});
