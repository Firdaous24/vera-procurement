/** Read amounts and dates the way people write them in French. */

export type Money = { amount: number; currency: string };

const currencies: Array<[RegExp, string]> = [
  [/€|\beur(os?)?\b/, "EUR"],
  [/\$|\busd\b|\bdollars?\b/, "USD"],
  [/£|\bgbp\b/, "GBP"]
];

/** "450 000 DH", "450k MAD", "1,2 million". The largest amount is the ceiling. */
export function parseMoney(text: string): Money | null {
  const value = text.toLowerCase().replace(/[\u00a0\u202f]/g, " ");
  const amounts = [...value.matchAll(/(\d+(?:[ .,]\d+)*)\s*(millions?|mille|mdh|kdh|k|m)?(?![a-zà-ÿ])/g)].map(
    ([, digits, unit = ""]) => number(digits) * (/^(k|mille)/.test(unit) ? 1_000 : /^m/.test(unit) ? 1_000_000 : 1)
  );
  const amount = Math.max(0, ...amounts);
  if (!amount) return null;
  return { amount, currency: currencies.find(([pattern]) => pattern.test(value))?.[1] ?? "MAD" };
}

function number(digits: string): number {
  const compact = digits.replaceAll(" ", "");
  const last = Math.max(compact.lastIndexOf("."), compact.lastIndexOf(","));
  if (last < 0) return Number(compact);
  const decimals = compact.slice(last + 1);
  // One separator before three digits, or the same one twice, marks thousands.
  const separators = compact.replace(/\d/g, "");
  const thousands = decimals.length === 3 && new Set(separators).size === 1;
  if (thousands) return Number(compact.replace(/[.,]/g, ""));
  return Number(`${compact.slice(0, last).replace(/[.,]/g, "")}.${decimals}`);
}

/** A day of the calendar, or a delay that starts with the order. */
export type Deadline = { date: string } | { delay: string };

const months = ["janvier", "fevrier", "mars", "avril", "mai", "juin", "juillet", "aout", "septembre", "octobre", "novembre", "decembre"];
const monthPattern = months.map((name) => (name.length > 4 ? `${name}|${name.slice(0, 4)}` : name)).join("|");

export function parseDeadline(text: string, today = new Date()): Deadline | null {
  const value = text
    .toLowerCase()
    .normalize("NFD")
    .replace(/[\u0300-\u036f]/g, "")
    .replace(/[\u00a0\u202f]/g, " ")
    .replace(/\b1er\b/g, "1");
  const iso = /\b(\d{4})-(\d{2})-(\d{2})\b/.exec(value);
  if (iso) return day(+iso[1], +iso[2], +iso[3]);
  const figures = /\b(\d{1,2})[/.-](\d{1,2})(?:[/.-](\d{4}|\d{2}))?\b/.exec(value);
  if (figures) return dated(+figures[2], +figures[1], figures[3], today);
  const named = new RegExp(`(?:(\\d{1,2})|(fin|mi|debut|courant|avant))?[ -]*(?:de |du |d')?\\b(${monthPattern})\\b\\.? *(\\d{4})?`).exec(value);
  if (named) {
    const month = months.findIndex((name) => name.startsWith(named[3])) + 1;
    if (named[1]) return dated(month, +named[1], named[4], today);
    if (named[2] === "mi") return dated(month, 15, named[4], today);
    if (named[2] === "debut") return dated(month, 5, named[4], today);
    // "Avant mars" stops the day before the month begins.
    if (named[2] === "avant") return dated(month - 1, 0, named[4], today);
    return dated(month, 0, named[4], today);
  }
  const quarter = /\b(?:t([1-4])|([1-4])(?:e|er|eme)? trimestre|(premier|deuxieme|troisieme|quatrieme|dernier) trimestre)\b\D*(\d{4})?/.exec(value);
  if (quarter) {
    const words: Record<string, number> = { premier: 1, deuxieme: 2, troisieme: 3, quatrieme: 4, dernier: 4 };
    return dated(3 * (Number(quarter[1] ?? quarter[2]) || words[quarter[3]]), 0, quarter[4], today);
  }
  const delay = /(dans|d'ici|sous|en|apres)?\s*(\d{1,3})\s*(jour|semaine|mois|an)(?:nee)?s?\b/.exec(value);
  if (delay && +delay[2] > 0) {
    if (/dans|d'ici/.test(delay[1] ?? "")) return after(today, +delay[2], delay[3]);
    const plural = +delay[2] > 1 && delay[3] !== "mois" ? "s" : "";
    return { delay: `${+delay[2]} ${delay[3]}${plural}` };
  }
  const year = /\bfin (?:de l'annee|d'annee|(\d{4}))/.exec(value);
  if (year) return dated(12, 0, year[1], today);
  return null;
}

/** Day 0 means the last day of the month. Without a year, the next such day. */
function dated(month: number, dayOfMonth: number, year: string | undefined, today: Date): Deadline | null {
  const build = (fullYear: number): Deadline | null => {
    // Month 0 is the December before.
    const [y, m] = month === 0 ? [fullYear - 1, 12] : [fullYear, month];
    return day(y, m, dayOfMonth || new Date(y, m, 0).getDate());
  };
  if (year) return build(year.length === 2 ? 2000 + +year : +year);
  const candidate = build(today.getFullYear());
  return candidate && "date" in candidate && candidate.date < isoDay(today) ? build(today.getFullYear() + 1) : candidate;
}

function day(year: number, month: number, dayOfMonth: number): Deadline | null {
  const date = new Date(year, month - 1, dayOfMonth);
  if (date.getMonth() !== month - 1 || date.getDate() !== dayOfMonth) return null;
  return { date: isoDay(date) };
}

function after(today: Date, count: number, unit: string): Deadline {
  const date = new Date(today);
  if (unit === "mois") date.setMonth(date.getMonth() + count);
  else if (unit === "an") date.setFullYear(date.getFullYear() + count);
  else date.setDate(date.getDate() + count * (unit === "semaine" ? 7 : 1));
  return { date: isoDay(date) };
}

export function isoDay(date: Date): string {
  const two = (value: number) => String(value).padStart(2, "0");
  return `${date.getFullYear()}-${two(date.getMonth() + 1)}-${two(date.getDate())}`;
}

/** Whole days between today and a day written as 2027-03-31. */
export function daysUntil(date: string, today = new Date()): number {
  const [year, month, dayOfMonth] = date.split("-").map(Number);
  const start = Date.UTC(today.getFullYear(), today.getMonth(), today.getDate());
  return Math.round((Date.UTC(year, month - 1, dayOfMonth) - start) / 86_400_000);
}
