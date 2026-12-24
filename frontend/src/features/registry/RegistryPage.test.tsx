import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, useLocation } from "react-router-dom";
import { beforeEach, describe, expect, it, vi, type MockInstance } from "vitest";
import { ApiError, evaApi } from "../../api/client";
import { dossier, dossiersFixture } from "../../test/mockApi";
import { render, testUser } from "../../test/render";
import { RegistryPage } from "./RegistryPage";

function Address() {
  return <output data-testid="address">{useLocation().search}</output>;
}

function show(address = "/admin/tenders", user = testUser) {
  render(
    <MemoryRouter initialEntries={[address]} future={{ v7_startTransition: true, v7_relativeSplatPath: true }}>
      <RegistryPage />
      <Address />
    </MemoryRouter>,
    { user }
  );
}

let read: MockInstance<typeof evaApi.getDossiers>;
beforeEach(() => {
  vi.restoreAllMocks();
  localStorage.clear();
  read = vi.spyOn(evaApi, "getDossiers").mockResolvedValue(dossiersFixture);
});

describe("RegistryPage", () => {
  it("reads its filters from the address and sends them to the server", async () => {
    show("/admin/tenders?stage=evaluation&owner=me&due=late&search=postes&page=3");
    await screen.findByRole("button", { name: "Ordinateurs portables" });
    expect(read).toHaveBeenLastCalledWith(
      expect.objectContaining({ stage: "evaluation", owner: "me", due: "late", search: "postes", limit: 20, offset: 40 })
    );
    expect(screen.getByRole("searchbox")).toHaveValue("postes");
  });

  it("keeps each choice in the address and goes back to the first page", async () => {
    show("/admin/tenders?page=2");
    await userEvent.click(await screen.findByRole("button", { name: /offres attendues 2/i }));
    expect(screen.getByTestId("address")).toHaveTextContent("?stage=offers_expected");
    await userEvent.selectOptions(screen.getByLabelText("Échéance"), "late");
    expect(screen.getByTestId("address")).toHaveTextContent("?stage=offers_expected&due=late");
    await userEvent.type(screen.getByRole("searchbox"), "rabat");
    await waitFor(() => expect(screen.getByTestId("address")).toHaveTextContent("search=rabat"));
  });

  it("shows who, when and what next, without inventing a missing value", async () => {
    read.mockResolvedValue({
      ...dossiersFixture,
      dossiers: [
        dossier({ title: null, owner_name: null, needs_check: true, next_step: "investigate" }),
        dossier({ tender_reference: "AO-2", session_id: "S2", saved_as_tender: false, due_at: "2020-01-01T00:00:00Z", late: true })
      ]
    });
    show();
    expect(await screen.findByRole("button", { name: "Titre non enregistré" })).toBeInTheDocument();
    expect(screen.getByText("RFP-2026-DRAFT, Non enregistré")).toBeInTheDocument();
    expect(screen.getByText("Rédaction, À vérifier")).toBeInTheDocument();
    expect(screen.getByRole("cell", { name: "Sans échéance" })).toBeInTheDocument();
    expect(screen.getByText(/en retard, prévu il y a/i)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Ordinateurs portables" }));
    expect(await screen.findByRole("link", { name: "Reprendre avec VERA" })).toHaveAttribute("href", "/assistant?dossier=S2");
  });

  it("distinguishes no result, an empty registry and an outage", async () => {
    const nothing = { ...dossiersFixture, dossiers: [], pagination: { ...dossiersFixture.pagination, total: 0 } };
    read.mockResolvedValue(nothing);
    show("/admin/tenders?search=zzz");
    await userEvent.click(await screen.findByRole("button", { name: "Effacer les filtres" }));
    expect(await screen.findByText("Aucun appel d'offres pour le moment")).toBeInTheDocument();
    read.mockRejectedValue(new ApiError("Panne", 503));
    await userEvent.click(screen.getByRole("button", { name: /^validation/i }));
    expect(await screen.findByText(/la liste ne s'est pas affichée/i)).toBeInTheDocument();
    read.mockResolvedValue(dossiersFixture);
    await userEvent.click(screen.getByRole("button", { name: "Réessayer" }));
    expect(await screen.findByRole("button", { name: "Ordinateurs portables" })).toBeInTheDocument();
  });

  it("opens a sheet with the stage and the next step, then gives the focus back", async () => {
    read.mockResolvedValue({ ...dossiersFixture, dossiers: [dossier({ stage: "evaluation", offer_count: 3, next_step: "compare_offers" })] });
    show();
    const line = await screen.findByRole("button", { name: "Ordinateurs portables" });
    line.focus();
    await userEvent.keyboard("{Enter}");
    const sheet = within(await screen.findByRole("dialog", { name: "Ordinateurs portables" }));
    expect(sheet.getByText("Évaluation")).toHaveAttribute("aria-current", "step");
    expect(sheet.getByText("3 offres")).toBeInTheDocument();
    expect(sheet.getByRole("link", { name: "Ouvrir le dossier complet" })).toHaveAttribute("href", "/admin/tenders/RFP-2026-DRAFT");
    await userEvent.click(sheet.getAllByRole("button", { name: "Fermer" })[0]);
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(line).toHaveFocus();
  });

  it("offers an unfinished document only to those who may open it", async () => {
    read.mockResolvedValue({
      ...dossiersFixture,
      dossiers: [dossier({ owner_user_id: "user-2", session_id: "S2", saved_as_tender: false, next_role: "validator", next_step: "decide_document" })]
    });
    show("/admin/tenders", { ...testUser, roles: ["validator"], permissions: ["validation.decide"] });
    await userEvent.click(await screen.findByRole("button", { name: "Ordinateurs portables" }));
    const sheet = within(await screen.findByRole("dialog"));
    expect(sheet.getByRole("link", { name: "Donner ma décision" })).toHaveAttribute("href", "/approvals");
    expect(sheet.queryByRole("link", { name: /document|dossier/i })).not.toBeInTheDocument();
  });

  it("takes back the last view of the person, and forgets it once cleared", async () => {
    localStorage.setItem("eva.registry.view.user-1", "stage=validation&due=late");
    show();
    await screen.findByRole("button", { name: "Ordinateurs portables" });
    expect(read).toHaveBeenCalledTimes(1);
    expect(read).toHaveBeenLastCalledWith(expect.objectContaining({ stage: "validation", due: "late" }));
    await userEvent.click(screen.getByRole("button", { name: "Effacer les filtres" }));
    expect(screen.getByTestId("address")).toBeEmptyDOMElement();
    expect(localStorage.getItem("eva.registry.view.user-1")).toBe("");
    expect(screen.getByText("Vue enregistrée")).toBeInTheDocument();
  });

  it("exports with the filters of the list", async () => {
    const file = vi.spyOn(evaApi, "exportDossiers").mockResolvedValue(new Blob(["x"]));
    URL.createObjectURL = vi.fn(() => "blob:x");
    URL.revokeObjectURL = vi.fn();
    vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => undefined);
    show("/admin/tenders?owner=me");
    await screen.findByRole("button", { name: "Ordinateurs portables" });
    await userEvent.click(screen.getByRole("button", { name: "Exporter en CSV" }));
    expect(file).toHaveBeenCalledWith(expect.objectContaining({ owner: "me" }));
    expect(await screen.findByText(/1 dossier dans le fichier/i)).toBeInTheDocument();
  });
});
