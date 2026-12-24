import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { ApiError, evaApi } from "../../api/client";
import { dossier, homeFixture, homeTask } from "../../test/mockApi";
import type { SessionUser } from "../../auth/session";
import { render, testUser } from "../../test/render";
import type { Home } from "../../types/api";
import { HomePage } from "./HomePage";

const buyer: SessionUser = { ...testUser, roles: ["buyer"], permissions: ["assistant.use"] };
const validator: SessionUser = { ...testUser, roles: ["validator"], permissions: ["validation.decide"] };
const admin: SessionUser = { ...testUser, roles: ["admin"], permissions: ["admin.access"] };

function show(home: Partial<Home>, user = buyer) {
  const read = vi.spyOn(evaApi, "getHome").mockResolvedValue({ ...homeFixture, ...home });
  render(
    <MemoryRouter future={{ v7_startTransition: true, v7_relativeSplatPath: true }}>
      <HomePage />
    </MemoryRouter>,
    { user }
  );
  return read;
}

beforeEach(() => vi.restoreAllMocks());

describe("HomePage", () => {
  it("leads a buyer to the interview to finish, then to the other tasks", async () => {
    show({
      tasks: [
        homeTask(),
        homeTask({ id: "x", kind: "investigate", title: "Serveurs", tender_reference: "AO-2", session_id: null })
      ],
      task_total: 2,
      done_today: [{ kind: "requested", id: "v", at: "2026-07-24T08:00:00Z", title: "Mobilier", tender_reference: "AO-3" }]
    });
    expect(await screen.findByRole("link", { name: "Reprendre l'entretien" })).toHaveAttribute(
      "href",
      "/assistant?dossier=S1"
    );
    expect(screen.getByRole("link", { name: /vérifier un traitement en échec/i })).toHaveAttribute(
      "href",
      "/admin/tenders/AO-2"
    );
    expect(screen.getByText("1 terminée sur 3")).toBeInTheDocument();
    expect(screen.getByText(/validation demandée : mobilier/i)).toBeInTheDocument();
  });

  it("leads a validator to the decision itself", async () => {
    show(
      {
        tasks: [homeTask({ kind: "decide_supplier_choice", validation_id: "V1", due_at: "2020-01-01T00:00:00Z", late: true })],
        decisions: { count: 1, supplier_choices: 1, amount: { total: 412000, currency: "MAD" } }
      },
      validator
    );
    expect(await screen.findByRole("link", { name: "Voir les offres" })).toHaveAttribute("href", "/approvals?id=V1");
    expect(screen.getByText(/en retard/i)).toBeInTheDocument();
    expect(screen.getByText(/MAD à valider/)).toHaveTextContent(/412\s000/);
    expect(screen.queryByRole("button", { name: "Les miens" })).not.toBeInTheDocument();
  });

  it("shows the counts of the server, for oneself or for the team", async () => {
    show({ stages: { ...homeFixture.stages!, team: { ...homeFixture.stages!.team, evaluation: 7 } } });
    const chart = (await screen.findByRole("heading", { name: "Dossiers par étape" })).closest("section")!;
    expect(within(chart).getByRole("link", { name: /évaluation/i })).toHaveTextContent("0");
    await userEvent.click(within(chart).getByRole("button", { name: "Équipe" }));
    const link = within(chart).getByRole("link", { name: /évaluation/i });
    expect(link).toHaveTextContent("7");
    expect(link).toHaveAttribute("href", "/admin/tenders?stage=evaluation");
  });

  it("gives the administrator the state of each service", async () => {
    show(
      {
        tasks: [homeTask({ id: "reconnect:gmail", kind: "reconnect", title: null, tender_reference: null, session_id: null })],
        connections: [
          { service: "gmail", state: "interrupted", account: null, last_activity_at: null, since: null, missing: [] },
          { service: "writing", state: "simulated", account: null, last_activity_at: null, since: null, missing: [] }
        ]
      },
      admin
    );
    expect(await screen.findByText(/Gmail : Interrompue/)).toBeInTheDocument();
    expect(screen.getByText(/Simulé, sans IA/)).toBeInTheDocument();
  });

  it("says that a figure is unavailable instead of showing zero", async () => {
    show({ tasks: [], task_total: 0, stages: null, upcoming: null, unavailable: ["dossiers"] });
    expect(await screen.findByText(/n'a pas pu être lue/i)).toBeInTheDocument();
    expect(screen.getAllByText("Indisponible").length).toBeGreaterThan(2);
    expect(screen.queryByText("Tout est à jour")).not.toBeInTheDocument();
  });

  it("says that nothing is waiting, and lists the next due dates", async () => {
    show({
      tasks: [],
      task_total: 0,
      upcoming: { team: [], mine: [dossier({ due_at: "2020-01-01T00:00:00Z", late: true })] }
    });
    expect(await screen.findByText("Tout est à jour")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Ordinateurs portables" })).toBeInTheDocument();
  });

  it("offers to try again when the server does not answer", async () => {
    const read = vi.spyOn(evaApi, "getHome").mockRejectedValueOnce(new ApiError("Panne", 503));
    render(
      <MemoryRouter future={{ v7_startTransition: true, v7_relativeSplatPath: true }}>
        <HomePage />
      </MemoryRouter>,
      { user: buyer }
    );
    const retry = await screen.findByRole("button", { name: "Réessayer" });
    read.mockResolvedValue(homeFixture);
    await userEvent.click(retry);
    expect(await screen.findByRole("link", { name: "Reprendre l'entretien" })).toBeInTheDocument();
  });
});
