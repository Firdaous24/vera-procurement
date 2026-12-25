import type { Browser, Page } from "@playwright/test";
import { expect } from "@playwright/test";

const api = "http://localhost:8031";
const password = "Essai-navigateur-2026";

const answers: Record<string, string> = {
  project_overview_primary: "Renouvellement des ordinateurs portables\nPour la direction financière.",
  current_situation_primary: "Les postes actuels ont cinq ans et ne sont plus garantis.",
  scope_primary: "25 ordinateurs portables avec stations d'accueil, à Casablanca et Rabat.",
  functional_requirements_primary: "Bureautique, visioconférence et accès distant.",
  technical_requirements_primary: "Windows 11 Pro, 16 Go de mémoire, disque de 512 Go.",
  security_primary: "Chiffrement du disque et double authentification.",
  operations_primary: "Support en français, intervention le jour ouvré suivant.",
  commercial_primary: "Budget maximum de 450 000 MAD hors taxes, garantie de 36 mois.",
  project_execution_primary: "Livraison sous 30 jours, réception par lot.",
  supplier_evaluation_primary: "Technique 40 %, prix 30 %, délai 15 %, support 15 %.",
  risks_primary: "Rupture de stock et retard de livraison."
};

/** A signed-in person: their page, and direct calls to the server. */
export class Person {
  private constructor(
    readonly page: Page,
    private readonly csrf: string
  ) {}

  static async signIn(browser: Browser, login: string): Promise<Person> {
    const context = await browser.newContext({ locale: "fr-FR" });
    const reply = await context.request.post(`${api}/auth/login`, {
      data: { email: `${login}@exemple.test`, password }
    });
    expect(reply.status(), await reply.text()).toBe(200);
    const { data } = (await reply.json()) as { data: { csrf_token: string } };
    return new Person(await context.newPage(), data.csrf_token);
  }

  async call<T>(method: "GET" | "POST" | "PATCH", path: string, data?: unknown, status = 200): Promise<T> {
    const reply = await this.page.context().request.fetch(`${api}${path}`, {
      method,
      data,
      headers: { "X-CSRF-Token": this.csrf }
    });
    expect(reply.status(), `${method} ${path}: ${await reply.text()}`).toBe(status);
    return ((await reply.json()) as { data: T }).data;
  }

  /** Answer every question and write the document, without the screens. */
  async writeDocument(): Promise<{ sessionId: string; generationId: string; reference: string }> {
    const created = await this.call<{ session: Session }>("POST", "/procurement/sessions", {});
    const { session } = await this.call<{ session: Session }>(
      "PATCH",
      `/procurement/sessions/${created.session.session_id}/answers/batch`,
      {
        expected_revision: created.session.revision_number,
        answers: Object.entries(answers).map(([question_id, answer]) => ({ question_id, answer }))
      }
    );
    const base = `/procurement/sessions/${session.session_id}/ai`;
    await this.call("POST", `${base}/generations`);
    await expect
      .poll(async () => (await this.call<{ job: { status: string } }>("GET", `${base}/generations`)).job.status)
      .toBe("completed");
    const { specifications } = await this.call<{ specifications: Array<{ generation_id: string }> }>(
      "GET",
      `${base}/specifications`
    );
    return {
      sessionId: session.session_id,
      generationId: specifications[0].generation_id,
      reference: session.tender_reference
    };
  }

  async submitDocument(): Promise<{ sessionId: string; generationId: string; reference: string; validationId: string }> {
    const document = await this.writeDocument();
    const run = await this.call<{ validation_id: string }>(
      "POST",
      `/procurement/sessions/${document.sessionId}/ai/specifications/${document.generationId}/submit`
    );
    return { ...document, validationId: run.validation_id };
  }

  /** Save an approved document as a tender. The validator is someone else. */
  async saveTender(validator: Person): Promise<{ reference: string }> {
    const { sessionId, generationId, reference, validationId } = await this.submitDocument();
    await validator.call("POST", `/validation/${validationId}/decision`, { status: "approved", comments: "Texte complet." });
    await this.call("POST", "/tenders/generated-specification", { session_id: sessionId, generation_id: generationId });
    return { reference };
  }

  /** Store offers as if the mailbox had just been read. */
  async receiveOffers(reference: string, offers: Array<Record<string, unknown>>): Promise<void> {
    await this.call("POST", "/essai/offres", { reference, offers });
  }

  /** Receive one offer, compare it and ask for the choice to be validated. */
  async requestSupplierChoice(reference: string): Promise<{ validationId: string }> {
    const attachment = (kind: string) => ({
      filename: `Atlas_${kind}_Offer_${reference}.pdf`,
      content_type: "application/pdf",
      size_bytes: 2048
    });
    const result = await this.call<{ validation: { validation_id: string } }>("POST", "/supplier/pipeline", {
      require_validation: true,
      emails: [
        {
          message_id: `MSG-${reference}`,
          sender: "Atlas Informatique <ventes@atlas.test>",
          recipients: ["achats@exemple.test"],
          subject: `Technical and financial offer for ${reference}`,
          body: "Our total proposed price is 412,000 MAD. Delivery time is 30 days. Warranty period: 36 months.",
          attachments: [attachment("Technical"), attachment("Financial")]
        }
      ]
    });
    return { validationId: result.validation.validation_id };
  }
}

type Session = { session_id: string; revision_number: number; tender_reference: string };
