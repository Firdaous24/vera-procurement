import { describe, expect, it } from "vitest";
import interview from "./interview.json";
import example from "./interview.example.json";
import {
  bars,
  isDone,
  isOpen,
  keyFigures,
  nextQuestion,
  questions,
  sayings,
  skipped,
  toAnswers,
  toFields,
  type Fields,
  type QuestionId
} from "./questions";

const today = new Date(2026, 11, 24);
const find = (id: QuestionId) => questions.find((question) => question.id === id)!;
const write = <Id extends QuestionId>(id: Id, fields: Fields[Id]) => toAnswers(find(id), fields, today);
const plain = (text: string) => text.replace(/[\u00a0\u202f]/g, " ");

const scope: Fields["scope"] = {
  counted: true,
  unit: "ordinateurs portables",
  sites: [
    { name: "Casablanca", quantity: "15" },
    { name: "Rabat", quantity: "10" }
  ],
  note: ""
};
const budget: Fields["budget"] = { amount: "450 000 DH", tax: "HT", warranty: "3 ans", note: "", support: "" };

describe("the eight questions", () => {
  it("cover the eleven subjects of the server, once each", () => {
    const subjects = questions.flatMap((question) => question.subjects);
    expect(questions).toHaveLength(8);
    expect([...subjects].sort()).toEqual([...interview.subjects].sort());
  });

  // The server reads this same example in tests/test_interview_contract.py.
  it("write the example that the server reads", () => {
    const answers = Object.assign(
      {},
      ...questions.map((question) => write(question.id, example.fields[question.id] as never))
    );
    expect(answers).toEqual(example.answers);
  });

  it("write sentences, and keep the values behind them", () => {
    const answers = { ...write("scope", scope), ...write("budget", budget) };
    expect(answers.scope_primary.value).toBe(
      "Quantité demandée : 25 ordinateurs portables, dont 15 pour Casablanca et 10 pour Rabat."
    );
    expect(answers.scope_primary.data).toMatchObject({ quantity: 25, unit: "ordinateurs portables" });
    expect(plain(answers.commercial_primary.value)).toBe(
      "Budget maximal : 450 000 MAD hors taxes.\nGarantie demandée : 3 ans."
    );
    expect(answers.operations_primary).toEqual({ value: "", skipped: true, data: null });
    expect(write("deadline", { when: "avant fin mars", note: "" }).project_execution_primary.value).toBe(
      "Échéance : 31 mars 2027 au plus tard."
    );
    expect(
      write("security", { choices: ["Interventions tracées", "Données confidentielles protégées"], other: "badge" })
        .security_primary.value
    ).toBe("Protections demandées : interventions tracées et données confidentielles protégées.\nBadge.");
  });

  it("show a saved answer again as it was typed", () => {
    for (const [id, fields] of [
      ["scope", scope],
      ["budget", budget]
    ] as const) {
      expect(toFields(find(id), write(id, fields))).toEqual(fields);
    }
  });

  it("read the free texts of earlier interviews without losing a word", () => {
    const old = (id: QuestionId, value: string) =>
      toFields(find(id), { [find(id).subjects[0]]: { value, skipped: false } }) as Record<string, unknown>;
    expect(old("scope", "25 postes à Rabat")).toMatchObject({ counted: false, note: "25 postes à Rabat" });
    const money = old("budget", "Budget maximum de 450 000 MAD TTC, garantie de 36 mois.");
    expect(plain(String(money.amount))).toBe("450 000 MAD");
    expect(money).toMatchObject({ tax: "TTC", note: "Budget maximum de 450 000 MAD TTC, garantie de 36 mois." });
    expect(old("deadline", "Livraison sous 30 jours, réception par lot.")).toMatchObject({
      when: "sous 30 jours",
      note: "Livraison sous 30 jours, réception par lot."
    });
    expect(old("weights", "Technique 40 %, prix 30 %, délai 15 % et support 15 %. Deux références exigées.")).toEqual({
      criteria: [
        { name: "Technique", weight: 40 },
        { name: "Prix", weight: 30 },
        { name: "Délai", weight: 15 },
        { name: "Support", weight: 15 }
      ],
      note: "Deux références exigées."
    });
  });

  it.each([
    ["object", { object: "PC", reason: "" }, /un peu plus/],
    ["scope", { ...scope, sites: [{ name: "", quantity: "" }] }, /au moins une quantité/],
    ["scope", { ...scope, sites: [{ name: "", quantity: "2" }, { name: "Rabat", quantity: "1" }] }, /nom à chaque site/],
    ["budget", { ...budget, amount: "à voir" }, /montant/],
    ["deadline", { when: "bientôt", note: "" }, /pas compris/],
    ["deadline", { when: "15/01/2026", note: "" }, /déjà passée/],
    ["weights", { criteria: [{ name: "Prix", weight: 60 }], note: "" }, /Il reste 40 points/],
    ["weights", { criteria: [{ name: "Prix", weight: 101 }], note: "" }, /Retirez 1 point pour/],
    ["weights", { criteria: [{ name: "Prix", weight: 100 }], note: "remise de 5 %" }, /réglages/],
    ["risks", { choices: [], other: " " }, /au moins une réponse/]
  ] as Array<[QuestionId, never, RegExp]>)("say what is missing: %s %j", (id, fields, message) =>
    expect(find(id).problem(fields, today)).toMatch(message)
  );

  it("accept a service without any quantity, and give it no invented figure", () => {
    const service = { ...scope, counted: false, note: "Entretien des bureaux de Rabat" };
    expect(find("scope").problem(service, today)).toBe("");
    const answers = { ...write("scope", service), ...write("budget", budget) };
    expect(answers.scope_primary.value).toBe("Entretien des bureaux de Rabat.");
    expect(bars(find("scope"), answers)).toEqual([]);
    expect(keyFigures(answers, today)).toEqual([{ label: "MAD au maximum", value: 450_000 }]);
  });

  it("give up to three figures, each with a meaning", () => {
    const answers = {
      ...write("scope", scope),
      ...write("budget", budget),
      ...write("deadline", { when: "31/12/2026", note: "" })
    };
    expect(keyFigures(answers, today)).toEqual([
      { label: "ordinateurs portables", value: 25 },
      { label: "MAD par unité", value: 18_000 },
      { label: "jours restants", value: 7 }
    ]);
    expect(keyFigures({}, today)).toEqual([]);
    expect(keyFigures(write("deadline", { when: "sous 30 jours", note: "" }), today)).toEqual([]);
  });

  it("name what is left open, and come back to it", () => {
    const question = find("object");
    const answers = skipped(question);
    expect(isDone(question, answers)).toBe(true);
    expect(isOpen(question, answers)).toBe(true);
    expect(nextQuestion(answers)).toBe(1);
    expect(sayings(question, answers)).toEqual([
      { text: "À préciser : l'objet du marché.", open: true },
      { text: "À préciser : les raisons du changement.", open: true }
    ]);
  });
});
