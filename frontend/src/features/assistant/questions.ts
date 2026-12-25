import interview from "./interview.json";
import { texts } from "../../texts";
import { formatCalendarDay } from "../../utils/format";
import { daysUntil, isoDay, parseDeadline, parseMoney } from "./parse";
import type { Answer, Answers } from "./procurementState";

/**
 * The eight questions of the interview. Each one feeds one or two of the eleven
 * subjects the server writes from, as a sentence and as the values behind it.
 * What both sides must agree on is in interview.json; the tests of the server
 * compare it with their own rules, and read the answers of interview.example.json.
 */
export type QuestionId = "object" | "scope" | "uses" | "security" | "budget" | "deadline" | "weights" | "risks";

export type Site = { name: string; quantity: string };
export type Criterion = { name: string; weight: number };
export type Fields = {
  object: { object: string; reason: string };
  scope: { counted: boolean; unit: string; sites: Site[]; note: string };
  uses: { choices: string[]; other: string; constraints: string };
  security: { choices: string[]; other: string };
  budget: { amount: string; tax: "HT" | "TTC"; warranty: string; note: string; support: string };
  deadline: { when: string; note: string };
  weights: { criteria: Criterion[]; note: string };
  risks: { choices: string[]; other: string };
};
type AnyFields = Fields[QuestionId];

export type Question<Id extends QuestionId = QuestionId> = {
  id: Id;
  /** Place among the four steps. */
  step: number;
  subjects: string[];
  empty: () => Fields[Id];
  /** What still prevents the answer from being saved, or nothing. */
  problem: (fields: Fields[Id], today: Date) => string;
  /** The answer of each subject, in the order of `subjects`. */
  write: (fields: Fields[Id], today: Date) => Array<{ value: string; data?: Record<string, unknown> }>;
  /** Fill the fields from a text saved without its values. */
  read: (values: string[]) => Fields[Id];
};

const t = texts.assistant;
const clean = (text: string) => text.trim();
const sentence = (text: string) => {
  const value = clean(text);
  return value ? `${value.charAt(0).toUpperCase()}${value.slice(1)}${/[.!?…:]$/.test(value) ? "" : "."}` : "";
};
const join = (parts: string[]) => parts.map(clean).filter(Boolean).join("\n");
const list = (items: string[]) =>
  items.length < 2 ? (items[0] ?? "") : `${items.slice(0, -1).join(", ")} et ${items[items.length - 1]}`;
const lower = (text: string) => text.charAt(0).toLowerCase() + text.slice(1);
const integer = (text: string) => Math.max(0, Math.floor(Number(text.replace(/\s/g, "")) || 0));
export const formatNumber = (value: number) => new Intl.NumberFormat("fr-FR", { maximumFractionDigits: 2 }).format(value);
export const quantityOf = (fields: Fields["scope"]) =>
  fields.counted ? fields.sites.reduce((sum, site) => sum + integer(site.quantity), 0) : 0;
export const weightTotal = (criteria: Criterion[]) => criteria.reduce((sum, item) => sum + item.weight, 0);

const chosen = (intro: string, choices: string[], other: string) =>
  join([choices.length ? `${intro} : ${list(choices.map(lower))}.` : "", sentence(other)]);

function define<Id extends QuestionId>(question: Question<Id>): Question {
  return question as unknown as Question;
}

export const questions: Question[] = [
  define<"object">({
    id: "object",
    step: 0,
    subjects: ["project_overview_primary", "current_situation_primary"],
    empty: () => ({ object: "", reason: "" }),
    problem: ({ object }) => (clean(object).length < 8 ? t.problems.object : ""),
    write: ({ object, reason }) => [{ value: clean(object) }, { value: sentence(reason) }],
    read: ([object, reason]) => ({ object, reason })
  }),
  define<"scope">({
    id: "scope",
    step: 0,
    subjects: ["scope_primary"],
    empty: () => ({ counted: true, unit: "", sites: [{ name: "", quantity: "" }], note: "" }),
    problem: (fields) => {
      if (!fields.counted) return clean(fields.note).length < 8 ? t.problems.service : "";
      if (!quantityOf(fields)) return t.problems.quantity;
      const used = fields.sites.filter((site) => integer(site.quantity));
      return used.length > 1 && used.some((site) => !clean(site.name)) ? t.problems.site : "";
    },
    write: (fields) => {
      if (!fields.counted) return [{ value: sentence(fields.note) }];
      const quantity = quantityOf(fields);
      const unit = clean(fields.unit) || t.unit;
      const used = fields.sites.filter((site) => integer(site.quantity));
      const named = used.map((site) => `${formatNumber(integer(site.quantity))} pour ${clean(site.name)}`);
      const where = used.length > 1 ? `, dont ${list(named)}` : clean(used[0].name) ? `, pour ${clean(used[0].name)}` : "";
      return [
        {
          value: join([`Quantité demandée : ${formatNumber(quantity)} ${unit}${where}.`, sentence(fields.note)]),
          data: { quantity, unit }
        }
      ];
    },
    read: ([note]) => ({ counted: false, unit: "", sites: [{ name: "", quantity: "" }], note })
  }),
  define<"uses">({
    id: "uses",
    step: 1,
    subjects: ["functional_requirements_primary", "technical_requirements_primary"],
    empty: () => ({ choices: [], other: "", constraints: "" }),
    problem: ({ choices, other }) => (choices.length || clean(other) ? "" : t.problems.choice),
    write: ({ choices, other, constraints }) => [
      { value: chosen("Usages attendus", choices, other) },
      { value: sentence(constraints) }
    ],
    read: ([other, constraints]) => ({ choices: [], other, constraints })
  }),
  define<"security">({
    id: "security",
    step: 1,
    subjects: ["security_primary"],
    empty: () => ({ choices: [], other: "" }),
    problem: ({ choices, other }) => (choices.length || clean(other) ? "" : t.problems.choice),
    write: ({ choices, other }) => [{ value: chosen("Protections demandées", choices, other) }],
    read: ([other]) => ({ choices: [], other })
  }),
  define<"budget">({
    id: "budget",
    step: 2,
    subjects: ["commercial_primary", "operations_primary"],
    empty: () => ({ amount: "", tax: "HT", warranty: "", note: "", support: "" }),
    problem: ({ amount }) => (parseMoney(amount) ? "" : t.problems.amount),
    write: ({ amount, tax, warranty, note, support }) => {
      const money = parseMoney(amount)!;
      return [
        {
          value: join([
            `Budget maximal : ${formatNumber(money.amount)} ${money.currency} ${tax === "HT" ? "hors taxes" : "toutes taxes comprises"}.`,
            clean(warranty) ? `Garantie demandée : ${lower(clean(warranty)).replace(/\.$/, "")}.` : "",
            sentence(note)
          ]),
          data: money
        },
        { value: sentence(support) }
      ];
    },
    read: ([text, support]) => {
      const money = parseMoney(text);
      return {
        amount: money ? `${formatNumber(money.amount)} ${money.currency}` : "",
        tax: /ttc|toutes taxes/i.test(text) ? "TTC" : "HT",
        warranty: "",
        note: text,
        support
      };
    }
  }),
  define<"deadline">({
    id: "deadline",
    step: 2,
    subjects: ["project_execution_primary"],
    empty: () => ({ when: "", note: "" }),
    problem: ({ when }, today) => {
      const deadline = parseDeadline(when, today);
      if (!deadline) return t.problems.deadline;
      return "date" in deadline && deadline.date < isoDay(today) ? t.problems.past : "";
    },
    write: ({ when, note }, today) => {
      const deadline = parseDeadline(when, today)!;
      const text =
        "date" in deadline
          ? `Échéance : ${formatCalendarDay(deadline.date)} au plus tard.`
          : `Échéance : ${deadline.delay} au plus après la commande.`;
      return [{ value: join([text, sentence(note)]), data: { ...deadline } }];
    },
    read: ([text]) => {
      const deadline = parseDeadline(text);
      if (!deadline) return { when: "", note: text };
      return { when: "date" in deadline ? formatCalendarDay(deadline.date) : `sous ${deadline.delay}`, note: text };
    }
  }),
  define<"weights">({
    id: "weights",
    step: 3,
    subjects: ["supplier_evaluation_primary"],
    empty: () => ({ criteria: t.criteria.map((name) => ({ name, weight: 0 })), note: "" }),
    problem: ({ criteria, note }) => {
      const total = weightTotal(criteria);
      if (criteria.some((item) => item.weight && !clean(item.name))) return t.problems.criterion;
      // The server adds up every percentage of the text.
      if (note.includes("%")) return t.problems.noteWeight;
      const expected = interview.weightTotal;
      if (total < expected) return t.problems.missingPoints(expected - total);
      return total > expected ? t.problems.extraPoints(total - expected) : "";
    },
    write: ({ criteria, note }) => {
      const used = criteria.filter((item) => item.weight);
      return [
        {
          value: join([
            `Les offres sont notées sur 100 points : ${list(used.map((item) => `${lower(clean(item.name))} ${item.weight} %`))}.`,
            sentence(note)
          ]),
          data: { criteria: used }
        }
      ];
    },
    read: ([text]) => {
      const pattern = /([\p{L}][\p{L}' -]*?)\s*:?\s*(\d{1,3})\s*%[ ,;.]*/gu;
      const note = clean(text.replace(pattern, "").replaceAll("%", ""));
      const criteria = [...text.matchAll(pattern)].map(([, name, weight]) => ({
        name: name.replace(/^et /, "").replace(/^./, (letter) => letter.toUpperCase()),
        weight: Number(weight)
      }));
      return { criteria: criteria.length ? criteria : t.criteria.map((name) => ({ name, weight: 0 })), note };
    }
  }),
  define<"risks">({
    id: "risks",
    step: 3,
    subjects: ["risks_primary"],
    empty: () => ({ choices: [], other: "" }),
    problem: ({ choices, other }) => (choices.length || clean(other) ? "" : t.problems.choice),
    write: ({ choices, other }) => [{ value: chosen("Risques à prévenir par le fournisseur", choices, other) }],
    read: ([other]) => ({ choices: [], other })
  })
];

/** Questions whose answer stays valid from one purchase to the next: never a quantity, a budget or a date. */
export const canReuse = (question: Question) => question.subjects.every((subject) => interview.reusable.includes(subject));

/** The approved dossier an answer was taken from, as long as nobody changed it since. */
export function reusedFrom(fields: unknown): string | null {
  const reference = (fields as { reusedFrom?: unknown } | null | undefined)?.reusedFrom;
  return typeof reference === "string" ? reference : null;
}

export const FINAL_NOTE = interview.finalNote;
export const MAX_TEXT = interview.maxText;

/** Answered, or deliberately left for later. */
export function isDone(question: Question, answers: Answers): boolean {
  return question.subjects.every((subject) => Boolean(answers[subject]));
}

/** The main subject was left for later. */
export function isOpen(question: Question, answers: Answers): boolean {
  return isDone(question, answers) && !answers[question.subjects[0]].value.trim();
}

export function nextQuestion(answers: Answers): number {
  const index = questions.findIndex((question) => !isDone(question, answers));
  return index < 0 ? questions.length : index;
}

export function toAnswers(question: Question, fields: AnyFields, today = new Date()): Answers {
  const written = question.write(fields, today);
  return Object.fromEntries(
    question.subjects.map((subject, index): [string, Answer] => {
      const { value, data } = written[index];
      if (!value) return [subject, { value: "", skipped: true, data: null }];
      // The fields travel with the first subject, to be shown again as they were.
      return [subject, { value, skipped: false, data: index ? null : { ...data, form: fields } }];
    })
  );
}

export function skipped(question: Question): Answers {
  return Object.fromEntries(question.subjects.map((subject) => [subject, { value: "", skipped: true, data: null }]));
}

/** The fields of a question, from its saved answer when there is one. */
export function toFields(question: Question, answers: Answers): AnyFields {
  const values = question.subjects.map((subject) => answers[subject]?.value ?? "");
  const form = answers[question.subjects[0]]?.data?.form;
  if (form && typeof form === "object") return { ...question.empty(), ...form };
  return values.some(Boolean) ? question.read(values) : question.empty();
}

/** What the document says for a question: its sentences, and the gaps. */
export function sayings(question: Question, answers: Answers): Array<{ text: string; open: boolean }> {
  return question.subjects.flatMap((subject) => {
    const main = answers[subject]?.value.trim();
    // Older interviews kept follow-up answers beside the main one.
    const others = Object.entries(answers)
      .filter(([id, answer]) => id.startsWith(`${subject}_`) && answer.value.trim())
      .map(([, answer]) => ({ text: answer.value.trim(), open: false }));
    const gap = t.gaps[subject as keyof typeof t.gaps];
    return [main ? { text: main, open: false } : { text: `À préciser : ${gap}.`, open: true }, ...others];
  });
}

export type Figure = { label: string; value: number };

/** Up to three figures. Each one is shown only when the answers give it a meaning. */
export function keyFigures(answers: Answers, today = new Date()): Figure[] {
  const figures: Figure[] = [];
  const scope = answers.scope_primary?.data as { quantity?: number; unit?: string } | null | undefined;
  const money = answers.commercial_primary?.data as { amount?: number; currency?: string } | null | undefined;
  const deadline = answers.project_execution_primary?.data as { date?: string } | null | undefined;
  if (scope?.quantity) figures.push({ label: scope.unit || t.unit, value: scope.quantity });
  if (money?.amount) {
    figures.push(
      scope?.quantity
        ? { label: t.perUnit(money.currency ?? ""), value: Math.round(money.amount / scope.quantity) }
        : { label: t.maximum(money.currency ?? ""), value: money.amount }
    );
  }
  if (deadline?.date) {
    const days = daysUntil(deadline.date, today);
    if (days >= 0) figures.push({ label: t.daysLeft, value: days });
  }
  return figures;
}

/** Bars by site or by criterion, when there is something to compare. */
export function bars(question: Question, answers: Answers): Figure[] {
  const data = answers[question.subjects[0]]?.data;
  if (question.id === "scope") {
    const form = data?.form as Fields["scope"] | undefined;
    const sites = form?.counted ? form.sites.filter((site) => integer(site.quantity)) : [];
    return sites.length > 1 ? sites.map((site) => ({ label: clean(site.name), value: integer(site.quantity) })) : [];
  }
  if (question.id === "weights") {
    return ((data?.criteria as Criterion[] | undefined) ?? []).map((item) => ({ label: item.name, value: item.weight }));
  }
  return [];
}

/** An immediate word under the field, before the answer is confirmed. */
export function remark(question: Question, fields: AnyFields, answers: Answers, today = new Date()): string {
  if (question.id === "scope") {
    const scope = fields as Fields["scope"];
    const quantity = quantityOf(scope);
    return quantity ? t.remarks.total(formatNumber(quantity), clean(scope.unit) || t.unit) : "";
  }
  if (question.id === "budget") {
    const money = parseMoney((fields as Fields["budget"]).amount);
    if (!money) return "";
    const scope = answers.scope_primary?.data as { quantity?: number; unit?: string } | null | undefined;
    const total = `${formatNumber(money.amount)} ${money.currency}`;
    return scope?.quantity
      ? t.remarks.moneyPerUnit(total, `${formatNumber(Math.round(money.amount / scope.quantity))} ${money.currency}`)
      : t.remarks.money(total);
  }
  if (question.id === "deadline") {
    const deadline = parseDeadline((fields as Fields["deadline"]).when, today);
    if (!deadline || question.problem(fields, today)) return "";
    return "date" in deadline
      ? t.remarks.date(formatCalendarDay(deadline.date), daysUntil(deadline.date, today))
      : t.remarks.delay(deadline.delay);
  }
  if (question.id === "weights") return question.problem(fields, today) ? "" : t.remarks.weights;
  if ("choices" in fields && fields.choices.length) return t.remarks.choices(fields.choices.length);
  return "";
}
