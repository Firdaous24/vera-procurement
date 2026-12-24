import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ApiError, evaApi } from "../../api/client";
import { dossiersFixture } from "../../test/mockApi";
import { render } from "../../test/render";
import type { TenderActionAuditEvent } from "../../types/api";
import { JournalPage } from "./JournalPage";

const [dossier] = dossiersFixture.dossiers;
const reference = dossier.tender_reference;
const event = (sequence: number, event_type: string, performed_by: string): TenderActionAuditEvent => ({
  audit_event_id: `AUD-${sequence}`,
  action_id: `${reference}:review_validation`,
  tender_reference: reference,
  event_type: event_type as TenderActionAuditEvent["event_type"],
  performed_by,
  performed_role: null,
  created_at: `2026-07-24T1${sequence}:00:00+00:00`,
  sequence,
  payload: {}
});

function open(address = "/admin/audit") {
  render(
    <MemoryRouter initialEntries={[address]} future={{ v7_startTransition: true, v7_relativeSplatPath: true }}>
      <JournalPage />
    </MemoryRouter>
  );
}

beforeEach(() => {
  vi.spyOn(evaApi, "getDossiers").mockResolvedValue(dossiersFixture);
  vi.spyOn(evaApi, "getTenderAudit").mockResolvedValue({
    tender_reference: reference,
    timelines: [
      {
        action_id: `${reference}:review_validation`,
        tender_reference: reference,
        events: [event(1, "action_generated", "system"), event(3, "action_generated", "system"), event(2, "action_acknowledged", "Acheteur Test")]
      }
    ]
  });
});
afterEach(() => vi.restoreAllMocks());

describe("JournalPage", () => {
  it("finds a dossier by its title and tells its story, the latest first", async () => {
    open();
    expect(screen.getByRole("heading", { name: "Aucun dossier choisi" })).toBeInTheDocument();
    await userEvent.type(await screen.findByLabelText("Dossier"), dossier.title ?? "");
    await userEvent.click(screen.getByRole("button", { name: "Afficher" }));
    expect(await screen.findByText("2 faits enregistrés, le plus récent en premier.")).toBeInTheDocument();
    expect(evaApi.getTenderAudit).toHaveBeenCalledWith(reference);
    const lines = screen.getAllByRole("listitem");
    expect(lines[0]).toHaveTextContent("Acheteur Test");
    expect(lines[1]).toHaveTextContent(/automatique/i);
  });

  it("tells a dossier without events from an unknown one", async () => {
    vi.mocked(evaApi.getTenderAudit).mockRejectedValue(new ApiError("Tender audit not found", 404));
    open(`/admin/audit?dossier=${reference}`);
    expect(await screen.findByRole("heading", { name: "Rien d'enregistré pour ce dossier" })).toBeInTheDocument();
    await userEvent.clear(screen.getByLabelText("Dossier"));
    await userEvent.type(screen.getByLabelText("Dossier"), "AO-INCONNU");
    await userEvent.click(screen.getByRole("button", { name: "Afficher" }));
    expect(await screen.findByRole("heading", { name: "Dossier introuvable" })).toBeInTheDocument();
  });

  it("offers a retry after a failure", async () => {
    vi.mocked(evaApi.getTenderAudit).mockRejectedValueOnce(new ApiError("Service indisponible.", 503));
    open(`/admin/audit?dossier=${reference}`);
    expect(await screen.findByRole("alert")).toHaveTextContent("Service indisponible.");
    await userEvent.click(screen.getByRole("button", { name: "Réessayer" }));
    expect(await screen.findAllByRole("listitem")).toHaveLength(2);
  });
});
