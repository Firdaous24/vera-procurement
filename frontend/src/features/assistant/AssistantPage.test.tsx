import { act, fireEvent, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { aiGenerationJobFixture, specificationFixture, specificationRunFixture } from "../../test/mockApi";
import { render } from "../../test/render";
import type { ApprovedDossier, AIGenerationJob, AISpecificationRun, RequirementRemark } from "../../types/api";
import { AssistantPage } from "./AssistantPage";
import { clearProcurementState, saveProcurementState, type Answers } from "./procurementState";
import { questions } from "./questions";

/** A small server: it keeps one interview, its writing and its versions. */
type Server = {
  offline: boolean;
  drafts: unknown[];
  owner: string;
  revision: number;
  answers: Answers;
  conflict: boolean;
  refusal: string;
  job: AIGenerationJob | null;
  versions: AISpecificationRun[];
  staleRevision: boolean;
  validation: unknown;
  requests: string[];
  remarks: RequirementRemark[] | null;
  approved: ApprovedDossier[];
};
let server: Server;

const saved = { value: "Achat de 25 ordinateurs portables", skipped: false };
/** The first question, answered. */
const begun: Answers = { project_overview_primary: saved, current_situation_primary: { value: "", skipped: true } };
const complete: Answers = Object.fromEntries(
  questions.flatMap((question) => question.subjects).map((id) => [id, { value: `Réponse ${id}`, skipped: false }])
);
const running: AIGenerationJob = {
  ...aiGenerationJobFixture,
  status: "running",
  current_section: "scope",
  completed_sections: 1,
  total_sections: 2,
  completed_at: null,
  sections: [
    { section_type: "context", title: "Contexte" },
    { section_type: "scope", title: "Périmètre" }
  ]
};

function version(number: number, text: string, status = "generated", toReview = false): AISpecificationRun {
  const section = specificationFixture.sections[0];
  return {
    ...specificationRunFixture,
    generation_id: `GEN-${number}`,
    version_number: number,
    session_revision: 1,
    status,
    specification: {
      ...specificationFixture,
      sections: [
        { ...section, paragraphs: [{ ...section.paragraphs[0], text, origin: "answers", needs_review: toReview }] }
      ]
    }
  } as AISpecificationRun;
}

function session() {
  return {
    session_id: "SESSION-BACKEND",
    user_id: server.owner,
    tender_reference: "AO-2026-001",
    answered_questions: server.answers,
    skipped_questions: [],
    revision_number: server.revision
  };
}

beforeEach(() => {
  clearProcurementState();
  server = {
    offline: false,
    drafts: [],
    owner: "user-1",
    revision: 1,
    answers: {},
    conflict: false,
    refusal: "",
    job: null,
    versions: [],
    staleRevision: false,
    validation: { validation_id: "V-1", status: "pending", decision: null },
    requests: [],
    remarks: [],
    approved: []
  };
  globalThis.fetch = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const path = String(input).replace(/^.*\/procurement\//, "").replace(/^sessions\/SESSION-BACKEND\/ai\//, "");
    const method = init?.method ?? "GET";
    const body = init?.body ? JSON.parse(String(init.body)) : {};
    server.requests.push(`${method} ${path}`);
    if (server.offline) throw new TypeError("Failed to fetch");
    if (path === "drafts") return reply({ drafts: server.drafts });
    if (method === "PATCH") {
      if (server.conflict) return refuse(409, { code: "STALE_SESSION", message: "stale", session: session() });
      for (const { question_id, answer, skipped, data } of body.answers) {
        server.answers = { ...server.answers, [question_id]: { value: answer ?? "", skipped: Boolean(skipped), data } };
      }
      server.revision += 1;
      return reply({ session: session() });
    }
    if (path === "sessions") return reply({ session: session() });
    if (path === "sessions/SESSION-BACKEND/remarks")
      return server.remarks ? reply({ remarks: server.remarks }) : refuse(500, "down");
    if (path.startsWith("sessions/SESSION-BACKEND/approved-dossiers")) return reply({ dossiers: server.approved });
    if (path === "sessions/SESSION-BACKEND") return reply(session());
    if (path === "generations" && method === "POST") {
      if (server.refusal) return refuse(409, server.refusal);
      return reply((server.job = running));
    }
    if (path === "generations") return reply({ job: server.job });
    if (path.endsWith("/retry")) return reply((server.job = { ...running, status: "queued" }));
    if (path.endsWith("/cancel")) return reply((server.job = { ...running, status: "cancelled" }));
    if (path.startsWith("generations/")) return reply(server.job);
    if (path.startsWith("specifications?") || path === "specifications") return reply({ specifications: server.versions });
    if (path.endsWith("/submit")) {
      server.versions[0] = { ...server.versions[0], status: "submitted", validation_id: "V-1" };
      return reply(server.versions[0]);
    }
    if (path.endsWith("/validation/V-1")) return reply(server.validation);
    if (path.endsWith("/revisions")) {
      if (server.staleRevision) return refuse(409, "stale");
      server.versions = [version(2, body.changes[0].text ?? "Repris"), ...server.versions];
      return reply(server.versions[0]);
    }
    if (path.includes("/tenders/generated-specification")) return reply({ tender_reference: "AO-2026-001" });
    return reply(server.versions.find((item) => path === `specifications/${item.generation_id}`));
  }) as typeof fetch;
});

afterEach(() => {
  vi.useRealTimers();
  vi.restoreAllMocks();
});

function reply(data: unknown): Response {
  return { ok: true, status: 200, json: async () => ({ status: "ok", data }) } as Response;
}

function refuse(status: number, detail: unknown): Response {
  return { ok: false, status, json: async () => ({ detail }) } as Response;
}

const show = (openSessionId: string | null = null) =>
  render(
    <MemoryRouter>
      <AssistantPage openSessionId={openSessionId} />
    </MemoryRouter>
  );
/** An interview already on the server, opened by its address. */
const open = (answers: Answers = complete) => {
  server.answers = answers;
  return show("SESSION-BACKEND");
};
const button = (name: string | RegExp) => screen.getByRole("button", { name });
const heading = (name: string | RegExp) => screen.findByRole("heading", { level: 1, name });
const describeNeed = () => {
  fireEvent.change(screen.getByLabelText("Objet du marché"), { target: { value: saved.value } });
  fireEvent.click(button("Valider ma réponse"));
};

describe("the points a supplier could misunderstand", () => {
  const vague: RequirementRemark = {
    code: "vague_words",
    kind: "vague",
    question_id: "technical_requirements_primary",
    quote: "Des postes performants.",
    other_question_id: null,
    other_quote: "",
    terms: ["performants"]
  };

  it("shows them under the answer concerned, without preventing the writing", async () => {
    server.remarks = [vague];
    open();
    await heading("Vos réponses sont complètes");
    expect(await screen.findByText(/Un point peut être mal compris/)).toBeInTheDocument();
    fireEvent.click(button("Voir ces points"));
    const uses = document.querySelector<HTMLElement>('[data-section="uses"]')!;
    expect(uses).toHaveTextContent("Trop vague (performants)");
    expect(uses).toHaveTextContent("« Des postes performants. »");
    fireEvent.click(button("Rédiger le document"));
    await waitFor(() => expect(server.requests).toContain("POST generations"));
  });

  it("does not ask for them before the last question", async () => {
    server.remarks = [vague];
    open(begun);
    await heading("Combien, et pour quels sites ?");
    expect(server.requests.some((request) => request.endsWith("/remarks"))).toBe(false);
  });

  it("says when the answers could not be read again", async () => {
    server.remarks = null;
    open();
    expect(await screen.findByText(/Je n'ai pas pu relire vos réponses/)).toBeInTheDocument();
    expect(button("Rédiger le document")).toBeEnabled();
  });
});

describe("an answer taken from an approved dossier", () => {
  const until = (id: string): Answers => {
    const place = questions.findIndex((question) => question.id === id);
    return Object.fromEntries(questions.slice(0, place).flatMap((question) => question.subjects).map((key) => [key, complete[key]]));
  };
  const past: ApprovedDossier = {
    session_id: "OLD",
    tender_reference: "AO-2025-009",
    title: "Achat d'ordinateurs",
    approved_by_name: "Nadia",
    approved_at: "2026-05-01T10:00:00Z",
    shared_words: ["ordinateurs"],
    answers: { security_primary: { value: "Chiffrement des disques.", skipped: false, data: null } }
  };

  it("fills the question, is confirmed by the buyer, and says where it comes from", async () => {
    server.approved = [past];
    open(until("security"));
    await heading("Quelles protections faut-il exiger ?");
    fireEvent.click(button("Reprendre d'un dossier approuvé"));
    expect(await screen.findByText("Chiffrement des disques.")).toBeInTheDocument();
    expect(screen.getByText(/Approuvé par Nadia, le .*En commun : ordinateurs/)).toBeInTheDocument();
    fireEvent.click(button(/Reprendre cette réponse/));
    // Nothing is saved before the buyer confirms.
    expect(server.answers.security_primary).toBeUndefined();
    expect(screen.getByText("Repris du dossier AO-2025-009")).toBeInTheDocument();
    fireEvent.click(button("Valider ma réponse"));
    await waitFor(() => expect(server.answers.security_primary?.value).toBe("Chiffrement des disques."));
    expect(document.querySelector('[data-section="security"]')).toHaveTextContent("Repris du dossier AO-2025-009");
  });

  it("is no longer said to come from it once changed", async () => {
    server.approved = [past];
    open(until("security"));
    await heading("Quelles protections faut-il exiger ?");
    fireEvent.click(button("Reprendre d'un dossier approuvé"));
    fireEvent.click(await screen.findByRole("button", { name: /Reprendre cette réponse/ }));
    fireEvent.click(screen.getByLabelText("Données confidentielles protégées"));
    expect(screen.queryByText("Repris du dossier AO-2025-009")).not.toBeInTheDocument();
  });

  it("is never proposed for a budget", async () => {
    open(until("budget"));
    await heading("Quel est votre budget maximal ?");
    expect(screen.queryByRole("button", { name: "Reprendre d'un dossier approuvé" })).not.toBeInTheDocument();
  });
});

describe("the interview", () => {
  it("saves an answer, shows it with the reference given by the server, and asks the next question", async () => {
    show();
    describeNeed();

    expect(await heading("Combien, et pour quels sites ?")).toHaveFocus();
    expect(await screen.findByText("AO-2026-001")).toBeInTheDocument();
    expect(server.answers.project_overview_primary.value).toContain(saved.value);
    expect(screen.getByRole("region", { name: "Vos réponses" })).toHaveTextContent(saved.value);
    expect(screen.queryByRole("button", { name: /rédiger/i })).not.toBeInTheDocument();
  });

  it("says what is missing instead of going on", async () => {
    show();
    fireEvent.click(button("Valider ma réponse"));

    expect(await screen.findByText(/Dites-m'en un peu plus/)).toBeInTheDocument();
    expect(screen.getByLabelText("Objet du marché")).toHaveFocus();
    expect(server.requests.some((request) => request.startsWith("PATCH"))).toBe(false);
  });

  it("leaves a question open, then comes back to it", async () => {
    open(begun);
    await heading("Combien, et pour quels sites ?");
    fireEvent.click(button("Je ne sais pas encore"));
    await heading("À quoi servira cet achat au quotidien ?");
    await waitFor(() => expect(server.answers.scope_primary?.skipped).toBe(true));
    fireEvent.click(button(/^Modifier : Quantités et sites/));
    await heading("Combien, et pour quels sites ?");
    fireEvent.click(screen.getByLabelText("Prestation sans quantité"));
    fireEvent.change(screen.getByLabelText("Ce qui est attendu, et où"), { target: { value: "Entretien des bureaux de Rabat" } });
    fireEvent.click(button("Valider ma réponse"));

    await waitFor(() => expect(server.answers.scope_primary).toMatchObject({ skipped: false }));
    expect(server.answers.scope_primary.value).toContain("Entretien des bureaux de Rabat");
    await heading("À quoi servira cet achat au quotidien ?");
  });

  it("keeps what is typed when the page is closed", () => {
    const { unmount } = show();
    fireEvent.change(screen.getByLabelText("Objet du marché"), { target: { value: "Des chaises pour" } });
    unmount();
    show();

    expect(screen.getByLabelText("Objet du marché")).toHaveValue("Des chaises pour");
  });

  it("announces an outage, keeps the answer, and saves it on retry", async () => {
    server.offline = true;
    show();
    describeNeed();

    expect(await screen.findByRole("alert")).toHaveTextContent("Vos réponses sont gardées dans ce navigateur.");
    await heading("Combien, et pour quels sites ?");
    server.offline = false;
    await act(() => window.dispatchEvent(new Event("online")));
    if (screen.queryByRole("alert")) fireEvent.click(button(/réessayer/i));

    await waitFor(() => expect(server.answers.project_overview_primary?.value).toContain(saved.value));
    await waitFor(() => expect(screen.queryByRole("alert")).not.toBeInTheDocument());
  });

  it("resumes on a new browser an interview saved elsewhere", async () => {
    server.answers = begun;
    server.drafts = [{ session_id: "SESSION-BACKEND", tender_reference: "AO-2026-001", title: saved.value, answered_count: 1 }];
    show();
    fireEvent.click(await screen.findByRole("button", { name: "Reprendre un dossier" }));
    fireEvent.click(await screen.findByRole("button", { name: /AO-2026-001/ }));

    await heading("Combien, et pour quels sites ?");
    expect(screen.getByRole("region", { name: "Vos réponses" })).toHaveTextContent(saved.value);
  });

  it("asks before sending answers that only exist in this browser", async () => {
    saveProcurementState({ answeredQuestions: { project_overview_primary: saved } });
    show();
    const send = await screen.findByRole("button", { name: "Les enregistrer sur le serveur" });
    expect(server.requests.some((request) => /^(POST|PATCH)/.test(request))).toBe(false);
    fireEvent.click(send);

    await waitFor(() => expect(server.answers.project_overview_primary?.value).toBe(saved.value));
  });

  it("never overwrites answers changed elsewhere", async () => {
    open(begun);
    await heading("Combien, et pour quels sites ?");
    server.conflict = true;
    fireEvent.click(button("Je ne sais pas encore"));

    expect(await screen.findByRole("alert")).toHaveTextContent("Rien n'a été écrasé");
    server.conflict = false;
    fireEvent.click(button("Garder la version enregistrée"));
    await heading("Combien, et pour quels sites ?");
    expect(server.answers.scope_primary).toBeUndefined();
  });

  it("does not start another file without agreement while an answer is not saved", async () => {
    server.offline = true;
    show();
    describeNeed();
    await screen.findByRole("alert");
    const confirm = vi.spyOn(window, "confirm").mockReturnValue(false);
    fireEvent.click(button("Commencer un autre dossier"));

    expect(confirm).toHaveBeenCalled();
    expect(screen.getByRole("region", { name: "Vos réponses" })).toHaveTextContent(saved.value);
  });

  it("only shows the file of someone else", async () => {
    server.owner = "user-2";
    server.versions = [version(1, "Texte du collègue.", "generated", true)];
    open();

    expect(await screen.findByText("Texte du collègue.")).toBeInTheDocument();
    expect(screen.getByText(/suivi par une autre personne/)).toBeInTheDocument();
    for (const name of [/Garder/, /Corriger/, /Modifier/, /Valider/, /Demander/]) {
      expect(screen.queryByRole("button", { name })).not.toBeInTheDocument();
    }
  });
});

describe("the document", () => {
  it("sends the last instruction before writing", async () => {
    open();
    fireEvent.change(await screen.findByLabelText(/Une dernière consigne/), { target: { value: "Exclure le mobilier" } });
    fireEvent.click(button("Rédiger le document"));

    await heading("J'écris votre document");
    expect(server.answers.final_note.value).toBe("Exclure le mobilier");
    const sent = server.requests.findIndex((request) => request.startsWith("PATCH"));
    expect(sent).toBeGreaterThan(-1);
    expect(server.requests.indexOf("POST generations")).toBeGreaterThan(sent);
  });

  it("says why the writing is refused", async () => {
    server.refusal = "Une réponse manque.";
    open();
    await heading("Vos réponses sont complètes");
    fireEvent.click(button("Rédiger le document"));

    expect(await screen.findByRole("alert")).toHaveTextContent("Une réponse manque.");
    expect(server.requests.some((request) => request.includes("analyze-need"))).toBe(false);
  });

  it("follows the writing through a lost connection, then shows the text", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    server.job = running;
    open();
    expect((await screen.findAllByText("1 section écrite sur 2"))[0]).toBeInTheDocument();
    expect(screen.getByText("Périmètre").closest("li")).toHaveTextContent("J'écris");

    server.offline = true;
    await act(() => vi.advanceTimersByTimeAsync(2100));
    expect(await screen.findByText(/La connexion est coupée/)).toBeInTheDocument();

    server.offline = false;
    server.job = { ...running, status: "completed" };
    server.versions = [version(1, "Texte terminé.")];
    await act(() => vi.advanceTimersByTimeAsync(2100));
    expect(await screen.findByText("Texte terminé.")).toBeInTheDocument();
  });

  it("continues a writing stopped by the server, and can stop it", async () => {
    server.job = { ...running, status: "interrupted" };
    open();
    await heading("Le serveur s'est arrêté pendant la rédaction");
    fireEvent.click(button("Continuer la rédaction"));
    await heading("J'écris votre document");
    fireEvent.click(button("Arrêter la rédaction"));

    await heading("La rédaction est arrêtée");
  });

  it("creates a version when a passage is corrected, and keeps the previous one readable", async () => {
    server.versions = [version(1, "Réponse copiée", "generated", true)];
    open();
    await heading("Un passage à relire");
    expect(screen.queryByRole("button", { name: "Demander la validation" })).not.toBeInTheDocument();
    fireEvent.click(button("Corriger"));
    fireEvent.change(screen.getByLabelText("Passage corrigé"), { target: { value: "Texte corrigé" } });
    fireEvent.click(button("Enregistrer la correction"));

    const article = () => within(screen.getByRole("article"));
    await waitFor(() => expect(article().getByText("Texte corrigé")).toBeInTheDocument());
    await heading("Votre cahier des charges est prêt");
    fireEvent.change(screen.getByLabelText("Version"), { target: { value: "GEN-1" } });
    await waitFor(() => expect(article().getByText("Réponse copiée")).toBeInTheDocument());
    expect(screen.queryByRole("button", { name: "Corriger" })).not.toBeInTheDocument();
  });

  it("asks before removing a passage", async () => {
    server.versions = [version(1, "Texte")];
    open();
    fireEvent.click(await screen.findByRole("button", { name: "Retirer" }));
    const dialog = within(await screen.findByRole("dialog"));
    fireEvent.click(dialog.getByRole("button", { name: "Annuler" }));
    expect(server.requests.some((request) => request.includes("revisions"))).toBe(false);

    fireEvent.click(button("Retirer"));
    fireEvent.click(within(await screen.findByRole("dialog")).getByRole("button", { name: "Retirer" }));
    await waitFor(() => expect(server.requests.some((request) => request.includes("revisions"))).toBe(true));
  });

  it("keeps a typed correction when the document changed elsewhere", async () => {
    server.versions = [version(1, "Texte")];
    server.staleRevision = true;
    open();
    fireEvent.click(await screen.findByRole("button", { name: "Corriger" }));
    fireEvent.change(screen.getByLabelText("Passage corrigé"), { target: { value: "Ma correction" } });
    fireEvent.click(button("Enregistrer la correction"));

    expect(await screen.findByRole("alert")).toHaveTextContent("modifié dans un autre onglet");
    expect(screen.getByLabelText("Passage corrigé")).toHaveValue("Ma correction");
  });

  it("offers to write again when the answers changed", async () => {
    server.versions = [version(1, "Texte")];
    server.revision = 5;
    open();
    await heading("Vos réponses sont complètes");
    expect(button("Récrire le document")).toBeEnabled();
  });

  it("asks for the approval of a version, then freezes it", async () => {
    server.versions = [version(2, "Texte relu.")];
    open();
    fireEvent.click(await screen.findByRole("button", { name: "Demander la validation" }));

    await heading("Le document est chez les validateurs");
    expect(server.requests).toContain("POST specifications/GEN-2/submit");
    expect(screen.queryByRole("button", { name: "Corriger" })).not.toBeInTheDocument();
    expect(button(/Word/)).toBeEnabled();
  });

  it("shows why changes are requested and lets the text be corrected", async () => {
    server.versions = [{ ...version(2, "Texte soumis.", "changes_requested"), validation_id: "V-1" }];
    server.validation = {
      validation_id: "V-1",
      status: "changes_requested",
      decision: { status: "changes_requested", decided_by_name: "Nadia", comments: "Précisez la garantie." }
    };
    open();
    await heading("Des modifications sont demandées");
    expect(screen.getByText("Précisez la garantie.")).toBeInTheDocument();
    expect(screen.getByText("Motif donné par Nadia :")).toBeInTheDocument();
    expect(button("Corriger")).toBeEnabled();
  });

  it("registers an approved document as a tender", async () => {
    server.versions = [{ ...version(2, "Texte."), status: "approved", approved_by_name: "Nadia" }];
    open();
    await heading("Le document est approuvé");
    expect(screen.getByText(/Approuvé par Nadia/)).toBeInTheDocument();
    fireEvent.click(button("Enregistrer l'appel d'offres"));

    expect(await screen.findByRole("link", { name: "Ouvrir le dossier" })).toHaveAttribute("href", "/admin/tenders/AO-2026-001");
  });
});
