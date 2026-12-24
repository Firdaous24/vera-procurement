import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, useLocation } from "react-router-dom";
import { beforeEach, describe, expect, it, vi, type MockInstance } from "vitest";
import { ApiError, evaApi } from "../../api/client";
import { dossier, dossiersFixture } from "../../test/mockApi";
import { render } from "../../test/render";
import { RegistryPage } from "./RegistryPage";

function Address() {
  return <output data-testid="address">{useLocation().search}</output>;
}

function show(address = "/admin/tenders") {
  render(
    <MemoryRouter initialEntries={[address]} future={{ v7_startTransition: true, v7_relativeSplatPath: true }}>
      <RegistryPage />
      <Address />
    </MemoryRouter>
  );
}

let read: MockInstance<typeof evaApi.getDossiers>;
beforeEach(() => {
  vi.restoreAllMocks();
  read = vi.spyOn(evaApi, "getDossiers").mockResolvedValue(dossiersFixture);
});

describe("RegistryPage", () => {
  it("reads its filters from the address and sends them to the server", async () => {
    show("/admin/tenders?stage=evaluation&owner=me&due=late&search=postes&page=3");
    await screen.findByRole("link", { name: "Ordinateurs portables" });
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
    expect(await screen.findByRole("link", { name: "Titre non enregistré" })).toBeInTheDocument();
    expect(screen.getByText("RFP-2026-DRAFT, Non enregistré")).toBeInTheDocument();
    expect(screen.getByText("Rédaction, À vérifier")).toBeInTheDocument();
    expect(screen.getByRole("cell", { name: "Sans échéance" })).toBeInTheDocument();
    expect(screen.getByText(/en retard, prévu il y a/i)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Ordinateurs portables" })).toHaveAttribute("href", "/assistant?dossier=S2");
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
    expect(await screen.findByRole("link", { name: "Ordinateurs portables" })).toBeInTheDocument();
  });

  it("exports with the filters of the list", async () => {
    const file = vi.spyOn(evaApi, "exportDossiers").mockResolvedValue(new Blob(["x"]));
    URL.createObjectURL = vi.fn(() => "blob:x");
    URL.revokeObjectURL = vi.fn();
    vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => undefined);
    show("/admin/tenders?owner=me");
    await screen.findByRole("link", { name: "Ordinateurs portables" });
    await userEvent.click(screen.getByRole("button", { name: "Exporter en CSV" }));
    expect(file).toHaveBeenCalledWith(expect.objectContaining({ owner: "me" }));
    expect(await screen.findByText(/1 dossier dans le fichier/i)).toBeInTheDocument();
  });
});
