import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ApiError, evaApi } from "../../api/client";
import { render } from "../../test/render";
import type { ConnectionState } from "../../types/api";
import { ConnectionsPage } from "./ConnectionsPage";

const gmail = (state: ConnectionState["state"]): ConnectionState => ({
  service: "gmail",
  state,
  account: null,
  last_activity_at: null,
  since: null,
  missing: []
});

function open(state: ConnectionState["state"], address = "/admin/connections") {
  vi.spyOn(evaApi, "getConnections").mockResolvedValue({
    connections: [gmail(state), { ...gmail("configured"), service: "writing" }]
  });
  render(
    <MemoryRouter initialEntries={[address]} future={{ v7_startTransition: true, v7_relativeSplatPath: true }}>
      <ConnectionsPage />
    </MemoryRouter>
  );
}

afterEach(() => vi.restoreAllMocks());

describe("ConnectionsPage", () => {
  it("offers to connect an account through Google", async () => {
    open("not_connected");
    expect(await screen.findByRole("link", { name: "Relier un compte Gmail" })).toHaveAttribute(
      "href",
      evaApi.gmailConsentAddress
    );
    expect(screen.getByText("Les réglages se font sur le serveur.")).toBeInTheDocument();
  });

  it("offers nothing that cannot work while the settings are missing", async () => {
    open("not_configured");
    expect(await screen.findAllByText("Les réglages se font sur le serveur.")).toHaveLength(2);
    expect(screen.queryByRole("link")).not.toBeInTheDocument();
  });

  it("turns the automatic reading on, and says when it did not work", async () => {
    const follow = vi.spyOn(evaApi, "followGmail").mockRejectedValueOnce(new ApiError("Google ne répond pas.", 502));
    open("connected_manual");
    const button = await screen.findByRole("button", { name: "Activer la lecture automatique" });
    await userEvent.click(button);
    expect(await screen.findByRole("alert")).toHaveTextContent("Google ne répond pas.");
    follow.mockResolvedValue({});
    await userEvent.click(button);
    expect(evaApi.getConnections).toHaveBeenCalledTimes(2);
  });

  it.each([
    ["connected", "Le compte Gmail est relié."],
    ["refused", "Google n'a pas donné son accord. Rien n'a changé."]
  ])("explains the return from Google: %s", async (result, sentence) => {
    open("not_connected", `/admin/connections?gmail=${result}`);
    expect(await screen.findByText(sentence)).toBeInTheDocument();
  });
});
