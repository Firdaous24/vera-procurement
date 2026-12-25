import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { AppRoutes } from "../../routes/AppRoutes";
import { dossier, dossiersFixture, mockFetch } from "../../test/mockApi";
import { render, testUser } from "../../test/render";
import type { OfferScoring, ScoreLine, ScoredOffer } from "../../types/api";
import { SentScoring } from "./ScoringViews";
import { explanation, operation } from "./scoring";

const line = (criterion_id: string, kind: ScoreLine["kind"], weight: number, more: Partial<ScoreLine>): ScoreLine => ({
  criterion_id,
  kind,
  weight,
  ratio: null,
  points: null,
  value: null,
  best: null,
  reason: null,
  source: null,
  entry: null,
  ...more
});

const offer = (id: string, name: string, more: Partial<ScoredOffer>): ScoredOffer => ({
  response_id: id,
  supplier_name: name,
  supplier_email: `offres@${id}.test`,
  lines: [],
  missing: [],
  excluded: null,
  accepted: null,
  total: null,
  rank: null,
  ...more
});

const entry = { value: 16, comment: "Répond à tout", by: "Amal", at: "2026-08-02T10:00:00+00:00" };

const sheet: OfferScoring = {
  tender_reference: "RFP-2026-DRAFT",
  state: "ready",
  criteria: [
    { id: "technique", name: "Technique", weight: 60, kind: "human" },
    { id: "prix", name: "Prix", weight: 40, kind: "price" }
  ],
  conditions: "",
  total_weight: 100,
  currency: "MAD",
  price_basis: "ht",
  offers: [
    offer("atlas", "Atlas", {
      lines: [
        line("technique", "human", 60, { value: 16, best: 20, points: 48, entry }),
        line("prix", "price", 40, { value: 100000, best: 80000, points: 32, source: "Total HT : 100 000 MAD" })
      ],
      total: 80,
      rank: 1
    }),
    offer("nador", "Nador", {
      lines: [
        line("technique", "human", 60, { reason: "to_judge", best: 20 }),
        line("prix", "price", 40, { value: 80000, best: 80000, points: 40 })
      ],
      missing: ["technique"]
    })
  ],
  ignored: [{ response_id: "x", supplier_name: "Tardif", reason: "unlinked" }],
  warnings: ["tax_unclear"],
  proposal: {
    status: "provisional",
    response_id: "atlas",
    supplier_name: "Atlas",
    supplier_email: "offres@atlas.test",
    total: 80,
    incomplete_count: 1
  },
  locked: null
};

let sent: Array<{ url: string; body: unknown }>;

function open(tab: string, current: OfferScoring = sheet, user = testUser) {
  sent = [];
  const usual = globalThis.fetch;
  globalThis.fetch = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input);
    const reply = (data: unknown) => ({ ok: true, status: 200, json: async () => ({ status: "ok", data }) }) as Response;
    if (url.includes("/offer-scoring")) {
      if (init?.method === "POST") sent.push({ url, body: init.body ? JSON.parse(String(init.body)) : null });
      return reply(current);
    }
    if (url.includes("/tenders/overview")) {
      return reply({ ...dossiersFixture, dossiers: [{ ...dossier, tender_reference: "RFP-2026-DRAFT", owner_user_id: testUser.user_id }] });
    }
    return usual(input, init);
  }) as typeof fetch;
  render(
    <MemoryRouter initialEntries={[`/admin/tenders/RFP-2026-DRAFT?onglet=${tab}`]}>
      <AppRoutes />
    </MemoryRouter>,
    { user }
  );
}

describe("scoring of the offers", () => {
  beforeEach(() => mockFetch());

  it("writes the operation, so that anybody can redo it", () => {
    const [atlas] = sheet.offers;
    expect(operation(atlas.lines[0])).toBe("60 × 16 / 20 = 48");
    expect(operation(atlas.lines[1])?.replace(/\s/g, " ")).toBe("40 × 80 000 / 100 000 = 32");
    expect(explanation(atlas.lines[1], sheet).join(" ").replace(/\s/g, " ")).toBe(
      "Prix le plus bas : 80 000 MAD. Lu dans l'offre : « Total HT : 100 000 MAD »"
    );
    expect(explanation(atlas.lines[0], sheet)).toEqual(["Saisi par Amal, le 2 août 2026 : Répond à tout"]);
  });

  it("compares the offers and says why one has no total", async () => {
    open("comparaison");
    const table = await screen.findByRole("table", { name: "Notation des offres" });
    const [, atlas, nador] = within(table).getAllByRole("row");
    expect(within(atlas).getAllByRole("cell").slice(-1)[0]).toHaveTextContent(/^80$/);
    expect(nador).toHaveTextContent("Pas de total");
    expect(nador).toHaveTextContent("Il manque : technique");
    expect(screen.getByText("Nador n'est pas classé. Il manque : technique.")).toBeInTheDocument();
    expect(screen.getByText(/L'offre de Tardif n'est pas notée/)).toBeInTheDocument();
    expect(screen.getByText(/ne dit pas s'il est hors taxes/)).toBeInTheDocument();
  });

  it("lets the buyer judge a criterion, with a reason", async () => {
    open("evaluation");
    await userEvent.click(await screen.findByRole("button", { name: "Noter : Technique, Nador" }));
    const save = screen.getByRole("button", { name: "Enregistrer" });
    await userEvent.type(screen.getByLabelText("Technique : note de 0 à 20"), "12,5");
    expect(save).toBeDisabled();
    await userEvent.type(screen.getByLabelText("Pourquoi cette note"), "Écran trop petit");
    await userEvent.click(save);
    await waitFor(() => expect(sent).toHaveLength(1));
    expect(sent[0].body).toEqual({ response_id: "nador", key: "note:technique", value: 12.5, comment: "Écran trop petit" });
  });

  it("corrects a price that was badly read, and takes an entry back", async () => {
    open("evaluation");
    await userEvent.click(await screen.findByRole("button", { name: "Corriger : Prix, Atlas" }));
    const price = screen.getByLabelText("Prix total HT, en MAD");
    await userEvent.clear(price);
    await userEvent.type(price, "95 000");
    await userEvent.type(screen.getByLabelText("D'où vient cette valeur"), "Page 2");
    await userEvent.click(screen.getByRole("button", { name: "Enregistrer" }));
    await waitFor(() => expect(sent[0]?.body).toMatchObject({ key: "price", value: 95000 }));
    await userEvent.click(await screen.findByRole("button", { name: "Modifier : Technique, Atlas" }));
    await userEvent.click(screen.getByRole("button", { name: "Retirer ma saisie" }));
    await waitFor(() => expect(sent[1]?.body).toMatchObject({ key: "note:technique", value: null }));
  });

  it("asks a validator to decide, and never decides", async () => {
    open("proposition");
    expect(await screen.findByRole("heading", { name: "Atlas" })).toBeInTheDocument();
    expect(screen.getByText("Offre la mieux notée pour l'instant")).toBeInTheDocument();
    expect(screen.getByText(/la décision revient à un validateur/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Demander la décision" }));
    await waitFor(() => expect(sent[0]?.url).toContain("/offer-scoring/request-decision"));
  });

  it("stays readable, and nothing more, while a decision is expected or for somebody else", async () => {
    open("evaluation", { ...sheet, locked: "pending" });
    expect(await screen.findByText(/Un validateur doit décider/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Noter|Corriger|Modifier/ })).not.toBeInTheDocument();
  });

  it("offers no change to another buyer", async () => {
    open("evaluation", sheet, { ...testUser, user_id: "somebody-else" });
    expect(await screen.findByRole("list", { name: "Calcul de Atlas" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Noter|Corriger|Modifier/ })).not.toBeInTheDocument();
  });

  it("checks the conditions of the document", async () => {
    open("evaluation", { ...sheet, conditions: "Deux références exigées" });
    await userEvent.click(await screen.findByRole("button", { name: "Vérifier : Conditions du cahier des charges, Nador" }));
    await userEvent.click(screen.getByRole("radio", { name: "Conditions non respectées" }));
    expect(screen.getByText(/Cette offre sera écartée/)).toBeInTheDocument();
    await userEvent.type(screen.getByLabelText("Ce qui le montre"), "Une seule référence");
    await userEvent.click(screen.getByRole("button", { name: "Enregistrer" }));
    await waitFor(() => expect(sent[0]?.body).toMatchObject({ key: "conditions", value: false }));
  });

  it("says when the document gives no points", async () => {
    open("comparaison", { ...sheet, state: "no_criteria", criteria: [], offers: [], proposal: null });
    // The former comparison is still shown.
    expect(await screen.findByRole("table", { name: "Comparaison" })).toBeInTheDocument();
  });

  it("shows the validator the same calculation, without any form", () => {
    render(<SentScoring sheet={sheet} />, { user: testUser });
    expect(screen.getByRole("table", { name: "Notation des offres" })).toBeInTheDocument();
    expect(screen.getByRole("list", { name: "Calcul de Nador" })).toBeInTheDocument();
    expect(screen.queryByRole("button")).not.toBeInTheDocument();
  });
});
