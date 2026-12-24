import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { SessionUser } from "../../auth/session";
import { AppRoutes } from "../../routes/AppRoutes";
import {
  dossier,
  dossiersFixture,
  mockFetch,
  specificationRunFixture,
  supplierComparisonFixture,
  tenderLifecycleFixture,
  tenderTraceFixture
} from "../../test/mockApi";
import { render, testUser } from "../../test/render";

const future = { v7_startTransition: true, v7_relativeSplatPath: true };

function open(tab = "", { user, reference = "RFP-2026-DRAFT" }: { user?: SessionUser; reference?: string } = {}) {
  render(
    <MemoryRouter initialEntries={[`/admin/tenders/${reference}${tab && `?onglet=${tab}`}`]} future={future}>
      <AppRoutes />
    </MemoryRouter>,
    { user }
  );
}

/** Answer some addresses differently; the others keep the usual data. */
function answer(changes: Record<string, unknown>) {
  const usual = globalThis.fetch;
  globalThis.fetch = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const part = Object.keys(changes).find((key) => String(input).includes(key));
    if (!part) return usual(input, init);
    const data = changes[part];
    const status = typeof data === "number" ? data : 200;
    return { ok: status < 300, status, json: async () => ({ status: "ok", data }) } as Response;
  }) as typeof fetch;
}

const nothing = {
  "/trace": {
    ...tenderTraceFixture,
    pipeline_runs: [],
    pipeline_events: [],
    ranking_snapshot: null,
    award_recommendation_snapshot: null,
    validation_record: null
  },
  "/lifecycle": { ...tenderLifecycleFixture, validation_id: null, warnings: [] },
  "/gmail/supplier-responses": { responses: [] },
  "/gmail/supplier-evaluations": { evaluations: [] },
  "/gmail/latest-comparison": 404,
  "/gmail/recommendation": 404,
  "/audit": 404
};

describe("TenderPage", () => {
  beforeEach(() => mockFetch());

  it("shows the stage, the next step and the points to check", async () => {
    open();
    expect(await screen.findByRole("heading", { level: 1, name: "Ordinateurs portables" })).toBeInTheDocument();
    expect(screen.getByText("Prochaine étape : terminer la réception des offres.")).toBeInTheDocument();
    expect(screen.getByText("RFP-2026-DRAFT")).toBeInTheDocument();
    expect(screen.getByText("Une offre doit être rattachée à un appel d'offres.")).toBeInTheDocument();
    expect(within(screen.getByRole("list", { name: "Étapes du dossier" })).getAllByRole("listitem")).toHaveLength(5);
  });

  it("keeps the eight parts, each with its own address", async () => {
    open();
    const parts = await screen.findByRole("navigation", { name: "Parties du dossier" });
    expect(within(parts).getAllByRole("link")).toHaveLength(8);
    await userEvent.click(within(parts).getByRole("link", { name: "Comparaison" }));
    expect(within(parts).getByRole("link", { name: "Comparaison" })).toHaveAttribute("aria-current", "page");
    expect(screen.getByRole("table", { name: "Comparaison" })).toBeInTheDocument();
  });

  it("never shows a score, a rank or a confidence", async () => {
    open();
    const parts = await screen.findByRole("navigation", { name: "Parties du dossier" });
    for (const link of within(parts).getAllByRole("link")) {
      await userEvent.click(link);
      const page = screen.getByRole("main").textContent ?? "";
      expect(page).not.toMatch(/\d ?%|score|classement|\b(86|62|33)\b|hidden-from-ui/i);
    }
  });

  it("shows the approved text and who approved it", async () => {
    const saved = {
      ...tenderTraceFixture,
      pipeline_events: [
        {
          event_id: "E1",
          event_type: "generated_tender_saved",
          created_at: "2026-07-24T10:00:00+00:00",
          payload: { session_id: "SESSION-BACKEND", generation_id: "GEN-AI-001" }
        }
      ]
    };
    const run = { ...specificationRunFixture, status: "approved", approved_by_name: "Nadia Ben", approved_at: "2026-07-24T09:00:00+00:00" };
    answer({ "/trace": saved, "/ai/specifications/GEN-AI-001": run });
    open("document");
    expect((await screen.findAllByText(/Nadia Ben, le 24 juillet 2026/)).length).toBeGreaterThan(0);
    expect(screen.getByRole("article")).toHaveTextContent(run.specification!.sections[0].title);
    expect(screen.queryByRole("button", { name: /Corriger|Retirer/ })).not.toBeInTheDocument();
  });

  it("says when the approved text cannot be read, and keeps the rest", async () => {
    const saved = {
      ...tenderTraceFixture,
      pipeline_events: [
        { event_type: "generated_tender_saved", created_at: "2026-07-24", payload: { session_id: "S", generation_id: "G-X" } }
      ]
    };
    answer({ "/trace": saved, "/ai/specifications/G-X": 500 });
    open("document");
    expect(await screen.findByRole("alert")).toHaveTextContent("Le texte approuvé n'a pas pu être lu.");
    await userEvent.click(screen.getByRole("link", { name: "Comparaison" }));
    expect(screen.getByRole("table")).toBeInTheDocument();
  });

  it("shows the latest copy of an old tender, without claiming an approval", async () => {
    const event = (day: string, text: string) => ({
      event_id: day,
      event_type: "generated_specification_snapshot",
      created_at: `2026-07-${day}T10:00:00+00:00`,
      payload: { specification: { title: "Portables", sections: [{ title: "Contexte", text, needs_review: true }] } }
    });
    answer({
      "/trace": {
        ...tenderTraceFixture,
        pipeline_runs: [],
        pipeline_events: [event("24", "Premier texte"), event("25", "Texte corrigé")]
      }
    });
    open("document");
    expect(await screen.findByText("Texte corrigé")).toBeInTheDocument();
    expect(screen.queryByText("Premier texte")).not.toBeInTheDocument();
    expect(screen.getByText(/À vérifier : ce passage/)).toBeInTheDocument();
    expect(screen.getByText(/Son approbation n'est pas enregistrée/)).toBeInTheDocument();
  });

  it("shows the offers in French and links one after a choice", async () => {
    open("offres");
    expect(await screen.findByRole("heading", { name: "Alpha Supplies" })).toBeInTheDocument();
    expect(screen.getByText("10 jours")).toBeInTheDocument();
    expect(screen.getByText("36 mois")).toBeInTheDocument();
    expect(screen.getByText("Une personne doit choisir l'appel d'offres.")).toBeInTheDocument();
    expect(screen.getByText(/Absent de l'offre : .*délai de livraison, garantie/)).toBeInTheDocument();

    await userEvent.click(screen.getByRole("button", { name: "Rattacher à un dossier" }));
    expect(screen.queryByLabelText(/attribué par/i)).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Rattacher l'offre" }));
    await waitFor(() =>
      expect(fetch).toHaveBeenCalledWith(
        expect.stringContaining("/supplier-responses/GSR-BETA/assign-tender"),
        expect.objectContaining({ method: "POST" })
      )
    );
  });

  it("does not offer to link an offer without the permission", async () => {
    open("offres", { user: { ...testUser, roles: ["validator"], permissions: ["validation.decide"] } });
    expect(await screen.findByText("Un acheteur doit choisir le bon appel d'offres.")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Rattacher à un dossier" })).not.toBeInTheDocument();
  });

  it("shows which criteria are met", async () => {
    open("evaluation");
    const beta = await screen.findByRole("table", { name: "Beta Group" });
    const row = within(beta).getByRole("row", { name: /Délai de livraison/ });
    expect(row).toHaveTextContent("Non rempli");
    expect(row).toHaveTextContent("Obligatoire");
    expect(row).toHaveTextContent("Information obligatoire absente de l'offre.");
    expect(screen.getByText("Une exigence obligatoire non remplie")).toBeInTheDocument();
  });

  it("sorts the offers by price, those without a price last", async () => {
    const [first, second] = supplierComparisonFixture.ranked_suppliers;
    const offer = (name: string, total_price: number | null) => ({ ...second, evaluation_id: name, supplier_name: name, total_price });
    answer({
      "/gmail/latest-comparison": {
        ...supplierComparisonFixture,
        ranked_suppliers: [{ ...first, total_price: 1000 }, offer("Sans prix", null), offer("Moins cher", 900)]
      }
    });
    open("comparaison");
    const rows = within(await screen.findByRole("table")).getAllByRole("row").slice(1);
    expect(rows.map((row) => row.querySelector("strong")?.textContent)).toEqual(["Moins cher", "Alpha Supplies", "Sans prix"]);
    expect(rows[2]).toHaveTextContent("Non précisé");
  });

  it("presents the proposal as something to check", async () => {
    open("proposition");
    expect(await screen.findByText("Proposition automatique à vérifier")).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Alpha Supplies" })).toBeInTheDocument();
    expect(screen.getByText(/ne remplace pas la décision d'un validateur/)).toBeInTheDocument();
  });

  it("sends a validator to the place where decisions are taken, unless the request is their own", async () => {
    const waiting = (own: boolean) => ({
      "/tenders/overview": {
        ...dossiersFixture,
        dossiers: [dossier({ stage: "validation", next_step: "decide_supplier", next_role: "validator" })]
      },
      "/trace": {
        ...tenderTraceFixture,
        validation_record: {
          ...tenderTraceFixture.validation_record!,
          request: { ...tenderTraceFixture.validation_record!.request, metadata: { requested_by_user_id: own ? "user-1" : "x" } }
        }
      }
    });
    answer(waiting(false));
    open("validation");
    expect(await screen.findByRole("link", { name: "Donner ma décision" })).toHaveAttribute("href", "/approvals?id=VAL-001");
    document.body.innerHTML = "";
    answer(waiting(true));
    open("validation");
    expect(await screen.findByText("Un validateur doit donner sa décision.")).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Donner ma décision" })).not.toBeInTheDocument();
  });

  it("tells the history in French", async () => {
    open("activite");
    expect(await screen.findByText("Évaluation des offres : terminée")).toBeInTheDocument();
    expect(screen.getByText("Appel d'offres enregistré")).toBeInTheDocument();
    expect(screen.getByText("Action créée")).toBeInTheDocument();
  });

  it("explains each empty part", async () => {
    answer(nothing);
    open();
    const parts = await screen.findByRole("navigation", { name: "Parties du dossier" });
    const expected: Array<[string, string]> = [
      ["Cahier des charges", "Aucun cahier des charges enregistré"],
      ["Offres reçues", "Aucune offre pour le moment"],
      ["Évaluation", "Aucune offre évaluée"],
      ["Comparaison", "Pas encore de comparaison"],
      ["Proposition", "Aucune proposition"],
      ["Validation", "Aucune décision n'a encore été demandée."],
      ["Activité", "Aucune activité enregistrée"]
    ];
    for (const [part, message] of expected) {
      await userEvent.click(within(parts).getByRole("link", { name: part }));
      expect(screen.getByText(message)).toBeInTheDocument();
    }
  });

  it("distinguishes a missing dossier, one not saved yet, and an outage", async () => {
    open("", { reference: "RFP-MISSING" });
    expect(await screen.findByRole("alert")).toHaveTextContent("Dossier introuvable");
    document.body.innerHTML = "";

    answer({ "/lifecycle": 404, "/tenders/overview": { ...dossiersFixture, dossiers: [dossier({ session_id: "S1", saved_as_tender: false })] } });
    open();
    expect(await screen.findByRole("link", { name: "Lire le document en cours" })).toHaveAttribute("href", "/assistant?dossier=S1");
    document.body.innerHTML = "";

    answer({ "/lifecycle": 500 });
    open();
    expect(await screen.findByRole("alert")).toHaveTextContent("Le dossier ne s'est pas ouvert");
    mockFetch();
    await userEvent.click(screen.getByRole("button", { name: "Réessayer" }));
    expect(await screen.findByRole("heading", { level: 1, name: "Ordinateurs portables" })).toBeInTheDocument();
  });
});
