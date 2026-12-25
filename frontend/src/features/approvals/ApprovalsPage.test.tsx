import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { specificationRunFixture } from "../../test/mockApi";
import { render } from "../../test/render";
import type { Approval, RequirementRemark } from "../../types/api";
import { ApprovalsPage } from "./ApprovalsPage";

const documentApproval: Approval = {
  validation_id: "V-DOC",
  kind: "specification",
  step: "decide",
  status: "pending",
  title: "Postes de travail",
  tender_reference: "AO-2026-001",
  requested_by_name: "Acheteur Test",
  requested_at: "2026-08-01T10:00:00+00:00",
  is_own_request: false,
  decision: null,
  award: null,
  document: { session_id: "SESSION-BACKEND", generation_id: "GEN-AI-001", version_number: 2 },
  workflow_id: null,
  pipeline_run_id: null,
  proposed_supplier: null,
  offers: [],
  warnings: []
};

const choiceApproval: Approval = {
  ...documentApproval,
  validation_id: "V-CHOICE",
  kind: "supplier_choice",
  title: "",
  document: null,
  workflow_id: "WF-1",
  proposed_supplier: "Atlas",
  offers: [
    {
      supplier_name: "Atlas",
      supplier_email: "atlas@example.test",
      total_price: 412000,
      currency: "MAD",
      delivery_days: 30,
      warranty_months: null,
      unmet_requirements: 0
    }
  ]
};

let approvals: Approval[];
let remarks: RequirementRemark[];
let failures: Record<string, { status: number; detail: string }>;
let sent: Array<{ path: string; body: Record<string, unknown> }>;

beforeEach(() => {
  approvals = [documentApproval];
  failures = {};
  remarks = [];
  sent = [];
  globalThis.fetch = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const path = new URL(String(input), "http://localhost").pathname;
    if (init?.method === "POST") sent.push({ path, body: JSON.parse(String(init.body)) as Record<string, unknown> });
    const failure = failures[path];
    if (failure) return { ok: false, status: failure.status, json: async () => ({ detail: failure.detail }) } as Response;
    const data = path === "/validations" ? page() : path.includes("/specifications/") ? specificationRunFixture : path.endsWith("/remarks") ? { remarks } : {};
    return { ok: true, status: 200, json: async () => ({ status: "ok", data }) } as Response;
  }) as typeof fetch;
});

function page() {
  return { approvals, pagination: { limit: 20, offset: 0, returned: approvals.length, total: approvals.length, has_more: false } };
}

function open(path = "/approvals") {
  render(
    <MemoryRouter initialEntries={[path]}>
      <ApprovalsPage />
    </MemoryRouter>
  );
}

describe("ApprovalsPage", () => {
  it("shows the validator what the answers leave unclear", async () => {
    remarks = [
      {
        code: "different_warranties",
        kind: "conflict",
        question_id: "commercial_primary",
        quote: "Garantie demandée : 36 mois.",
        other_question_id: "operations_primary",
        other_quote: "Garantie de 24 mois.",
        terms: []
      }
    ];
    open();
    const doubts = await screen.findByRole("region", { name: "Points à surveiller dans les réponses de l'acheteur" });
    expect(doubts).toHaveTextContent("Budget et garantie. Deux durées de garantie différentes");
    expect(doubts).toHaveTextContent("« Garantie demandée : 36 mois. » et « Garantie de 24 mois. »");
  });

  it("shows the submitted text and chooses nothing in advance", async () => {
    open();
    expect(await screen.findByRole("article", { name: "Texte soumis" })).toBeInTheDocument();
    for (const choice of screen.getAllByRole("radio")) expect(choice).not.toBeChecked();
    expect(screen.getByRole("button", { name: "Enregistrer la décision" })).toBeDisabled();
  });

  it("requires a reason to refuse, then records the decision without an identity", async () => {
    const user = userEvent.setup();
    open();
    await user.click(await screen.findByRole("radio", { name: "Refuser" }));
    const submit = screen.getByRole("button", { name: "Enregistrer la décision" });
    expect(submit).toBeDisabled();
    await user.type(screen.getByLabelText("Motif (obligatoire)"), "Budget absent");
    approvals = [];
    await user.click(submit);
    expect(await screen.findByText("Décision enregistrée.")).toBeInTheDocument();
    expect(sent).toEqual([
      { path: "/validation/V-DOC/decision", body: { status: "rejected", comments: "Budget absent" } }
    ]);
    expect(await screen.findByText("Aucune décision n'est attendue.")).toBeInTheDocument();
  });

  it("does not allow a decision on a text that could not be read", async () => {
    failures["/procurement/sessions/SESSION-BACKEND/ai/specifications/GEN-AI-001"] = { status: 500, detail: "x" };
    open();
    expect(await screen.findByText(/n'a pas pu être lu/)).toBeInTheDocument();
    expect(screen.queryByRole("radio")).not.toBeInTheDocument();
  });

  it("leaves one's own request to somebody else", async () => {
    approvals = [{ ...documentApproval, is_own_request: true }];
    open();
    expect(await screen.findByText(/À traiter par une autre personne/)).toBeInTheDocument();
    expect(screen.queryByRole("radio")).not.toBeInTheDocument();
  });

  it("shows the offers, resumes the workflow, then records the award", async () => {
    const user = userEvent.setup();
    approvals = [choiceApproval];
    open();
    expect(await screen.findByText(/Proposition automatique à vérifier : Atlas/)).toBeInTheDocument();
    expect(screen.getByText(/412.000 MAD/)).toBeInTheDocument();
    expect(screen.getByRole("row", { name: /Atlas/ })).toHaveTextContent("Non précisé");
    await user.click(screen.getByRole("radio", { name: "Approuver" }));
    approvals = [{ ...choiceApproval, step: "award", status: "approved" }];
    await user.click(screen.getByRole("button", { name: "Enregistrer la décision" }));

    await user.click(await screen.findByRole("radio", { name: "Marché attribué" }));
    const award = screen.getByRole("button", { name: "Enregistrer l'attribution" });
    expect(award).toBeDisabled();
    await user.selectOptions(screen.getByLabelText("Fournisseur retenu"), "Atlas");
    await user.click(award);
    await waitFor(() => expect(sent).toHaveLength(3));
    expect(sent.map((item) => item.path)).toEqual([
      "/validation/V-CHOICE/decision",
      "/eva/workflows/WF-1/resume",
      "/supplier/award-decision"
    ]);
    expect(sent[2].body).toMatchObject({ decision_status: "awarded", selected_supplier_email: "atlas@example.test" });
  });

  it("says that a decision is kept when the workflow does not resume", async () => {
    const user = userEvent.setup();
    approvals = [choiceApproval];
    failures["/eva/workflows/WF-1/resume"] = { status: 500, detail: "x" };
    open();
    await user.click(await screen.findByRole("radio", { name: "Approuver" }));
    await user.click(screen.getByRole("button", { name: "Enregistrer la décision" }));
    expect(await screen.findByText(/La décision est enregistrée, mais la suite/)).toBeInTheDocument();
    failures = {};
    await user.click(screen.getByRole("button", { name: "Relancer la suite" }));
    await waitFor(() => expect(screen.queryByRole("button", { name: "Relancer la suite" })).not.toBeInTheDocument());
  });

  it("reports that somebody else decided first", async () => {
    const user = userEvent.setup();
    failures["/validation/V-DOC/decision"] = { status: 409, detail: "Une décision est déjà enregistrée." };
    open();
    await user.click(await screen.findByRole("radio", { name: "Approuver" }));
    await user.click(screen.getByRole("button", { name: "Enregistrer la décision" }));
    expect(await screen.findByText("Une décision est déjà enregistrée.")).toBeInTheDocument();
  });

  it("offers a retry when the list cannot be read", async () => {
    const user = userEvent.setup();
    failures["/validations"] = { status: 503, detail: "Service indisponible." };
    open();
    expect(await screen.findByText("Service indisponible.")).toBeInTheDocument();
    failures = {};
    await user.click(screen.getByRole("button", { name: "Réessayer" }));
    expect(await screen.findByRole("heading", { name: "Postes de travail" })).toBeInTheDocument();
  });
});
