import { texts } from "../../texts";
import type { OfferScoring, ScoreLine, ScoredOffer } from "../../types/api";
import { formatDay, formatMoney } from "../../utils/format";

const t = texts.scoring;

export const number = (value: number) => new Intl.NumberFormat("fr-FR", { maximumFractionDigits: 2 }).format(value);

/** A value with its unit, as a person would write it. */
export function measure(line: Pick<ScoreLine, "kind">, value: number, sheet: OfferScoring): string {
  if (line.kind === "price") return formatMoney(value, sheet.currency);
  if (line.kind === "delay") return t.days(number(value), value);
  if (line.kind === "warranty") return t.months(number(value));
  return t.outOf(number(value));
}

export function points(value: number | null): string {
  return value === null ? texts.common.notProvided : t.points(number(value), value);
}

export const weight = (value: number) => t.points(number(value), value);

/** The operation behind the points, so that anybody can redo it. */
export function operation(line: ScoreLine): string | null {
  if (line.points === null || line.value === null || !line.best) return null;
  const [above, below] =
    line.kind === "price" || line.kind === "delay" ? [line.best, Math.max(line.value, line.best)] : [line.value, line.best];
  return `${number(line.weight)} × ${number(above)} / ${number(below)} = ${number(line.points)}`;
}

/** What the value is compared with, and where it comes from. */
export function explanation(line: ScoreLine, sheet: OfferScoring): string[] {
  const result: string[] = [];
  if (line.reason) result.push(t.reasons[line.reason] ?? line.reason);
  if (line.kind !== "human" && line.points !== null && line.best) {
    result.push(t.best[line.kind](measure(line, line.best, sheet)));
  }
  if (line.source && line.value !== null) result.push(t.read(line.source));
  if (line.source && line.value === null) result.push(t.written(line.source));
  if (line.entry) result.push(t.entered(line.entry.by, formatDay(line.entry.at), line.entry.comment));
  return result;
}

/** What is missing, by the name of each criterion. */
export function missingNames(offer: ScoredOffer, sheet: OfferScoring): string {
  return offer.missing
    .map((id) => (id === "conditions" ? t.conditionsName : sheet.criteria.find((item) => item.id === id)?.name ?? id))
    .map((name) => name.charAt(0).toLowerCase() + name.slice(1))
    .join(", ");
}

/** What the reader must know before trusting the calculation. */
export function remarks(sheet: OfferScoring): string[] {
  const incomplete = sheet.offers.filter((offer) => offer.missing.length);
  return [
    ...incomplete.map((offer) => t.incomplete(offer.supplier_name ?? texts.tender.unnamed, missingNames(offer, sheet))),
    ...sheet.ignored.map((item) => t.ignored[item.reason](item.supplier_name ?? texts.tender.unnamed)),
    ...sheet.warnings.map((code) => t.warnings[code] ?? code)
  ];
}
