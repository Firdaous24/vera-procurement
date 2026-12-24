import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ApiError, evaApi } from "../../api/client";
import { actionItem, actionList } from "../../test/mockApi";
import { render, testUser } from "../../test/render";
import type { ActionItem, ManagedAction } from "../../types/api";
import { ActionPage } from "./ActionPage";
import { ActionsPage } from "./ActionsPage";

const warning: ActionItem = {
  ...actionItem,
  action_id: "RFP-2026-IT:review_warning",
  action_type: "review_warning",
  assigned_role: null,
  late: false
};
const reader = { ...testUser, permissions: ["validation.decide"] };

function open(address = "/admin/actions", user = testUser) {
  return render(
    <MemoryRouter initialEntries={[address]} future={{ v7_startTransition: true, v7_relativeSplatPath: true }}>
      <Routes>
        <Route path="/admin/actions" element={<ActionsPage />} />
        <Route path="/admin/actions/:actionId" element={<ActionPage />} />
      </Routes>
    </MemoryRouter>,
    { user }
  );
}

const address = (action: ActionItem) => `/admin/actions/${encodeURIComponent(action.action_id)}`;
const read = () => vi.mocked(evaApi.getActions);

function serve(...actions: ActionItem[]) {
  vi.spyOn(evaApi, "getActions").mockImplementation(async () => actionList(actions));
}

beforeEach(() => {
  serve(actionItem, warning);
  vi.spyOn(evaApi, "getActionAudit").mockResolvedValue({
    action_id: actionItem.action_id,
    tender_reference: actionItem.tender_reference,
    events: []
  });
});
afterEach(() => vi.restoreAllMocks());

describe("ActionsPage", () => {
  it("shows what waits for the person, with the dossier and the lateness", async () => {
    open();
    expect(await screen.findByText("2 actions à faire, dont 1 en retard.")).toBeInTheDocument();
    const row = screen.getByRole("row", { name: /Donner une décision/ });
    expect(row).toHaveTextContent("Ordinateurs portables, RFP-2026-IT");
    expect(row).toHaveTextContent("Tous : validateurs");
    expect(row).toHaveTextContent("Haute");
    expect(read()).toHaveBeenCalledWith(expect.objectContaining({ scope: "mine", view: "todo", offset: 0 }));
  });

  it("filters on the server, from the first page again", async () => {
    const user = userEvent.setup();
    open("/admin/actions?page=3");
    await user.click(await screen.findByRole("button", { name: "Équipe" }));
    await user.selectOptions(screen.getByLabelText("État"), "Terminées");
    await user.type(screen.getByLabelText("Rechercher"), "poste");
    await waitFor(() =>
      expect(read()).toHaveBeenLastCalledWith(
        expect.objectContaining({ scope: "team", view: "done", search: "poste", offset: 0 })
      )
    );
  });

  it("shows the same actions as due dates", async () => {
    open("/admin/actions?vue=echeances");
    const row = await screen.findByRole("row", { name: /Donner une décision/ });
    expect(screen.getByRole("columnheader", { name: "Rappels de retard" })).toBeInTheDocument();
    expect(within(row).getAllByRole("cell")[3]).toHaveTextContent("2");
  });

  it("tells an empty list from a failure", async () => {
    serve();
    const { unmount } = open();
    expect(await screen.findByRole("heading", { name: "Aucune action à faire" })).toBeInTheDocument();
    unmount();
    read().mockRejectedValueOnce(new ApiError("Service indisponible.", 503));
    open();
    expect(await screen.findByRole("alert")).toHaveTextContent("Service indisponible.");
    await userEvent.click(screen.getByRole("button", { name: "Réessayer" }));
    expect(await screen.findByRole("heading", { name: "Aucune action à faire" })).toBeInTheDocument();
  });
});

describe("ActionPage", () => {
  it("leads a validator to the exact decision", async () => {
    open(address(actionItem));
    expect(await screen.findByRole("link", { name: "Donner ma décision" })).toHaveAttribute("href", "/approvals?id=VAL-001");
  });

  it("only shows what the person may do", async () => {
    serve(warning);
    open(address(warning), reader);
    expect(await screen.findByRole("link", { name: "Ouvrir le dossier" })).toBeInTheDocument();
    expect(screen.getByText(/Un acheteur peut la modifier/)).toBeInTheDocument();
    for (const name of ["Je m'en occupe", "Attribuer", "Écarter", "Terminer sans attendre"])
      expect(screen.queryByRole("button", { name })).not.toBeInTheDocument();
  });

  it("takes the action in one's own name, then shows the new step", async () => {
    const take = vi.spyOn(evaApi, "acknowledgeManagedAction").mockImplementation(async () => {
      serve({ ...warning, state: "acknowledged" });
      return {} as ManagedAction;
    });
    serve(warning);
    open(address(warning));
    await userEvent.click(await screen.findByRole("button", { name: "Je m'en occupe" }));
    expect(take).toHaveBeenCalledOnce();
    expect(await screen.findByRole("button", { name: "Commencer" })).toBeInTheDocument();
    expect(screen.getByRole("listitem", { current: "step" })).toHaveTextContent("Prise en compte");
  });

  it("gives the action to a person and takes the team away", async () => {
    const assign = vi.spyOn(evaApi, "assignManagedAction").mockResolvedValue({} as ManagedAction);
    open(address(actionItem));
    await userEvent.click(await screen.findByRole("button", { name: "Attribuer" }));
    await userEvent.selectOptions(screen.getByLabelText("Responsable"), "Collègue Test");
    await userEvent.click(screen.getByRole("button", { name: "Enregistrer le responsable" }));
    expect(assign).toHaveBeenCalledWith(actionItem.action_id, { assigned_to: "user-2", assigned_role: "" });
  });

  it("asks for a reason before it dismisses, and keeps it after a refusal", async () => {
    const dismiss = vi.spyOn(evaApi, "dismissManagedAction").mockRejectedValue(new ApiError("Action déjà terminée.", 409));
    serve(warning);
    open(address(warning));
    await userEvent.click(await screen.findByRole("button", { name: "Écarter" }));
    const confirm = screen.getByRole("button", { name: "Écarter l'action" });
    expect(confirm).toBeDisabled();
    await userEvent.type(screen.getByLabelText("Motif (obligatoire)"), "Alerte sans objet");
    await userEvent.click(confirm);
    expect(await screen.findByRole("alert")).toHaveTextContent("Action déjà terminée.");
    expect(screen.getByLabelText("Motif (obligatoire)")).toHaveValue("Alerte sans objet");
    expect(dismiss).toHaveBeenCalledWith(warning.action_id, { resolution_note: "Alerte sans objet" });
  });

  it("says that an action does not exist", async () => {
    serve();
    open("/admin/actions/missing");
    expect(await screen.findByRole("heading", { level: 1, name: "Action introuvable" })).toBeInTheDocument();
  });
});
