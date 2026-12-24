import { describe, expect, it } from "vitest";
import { daysUntil, parseDeadline, parseMoney } from "./parse";

const today = new Date(2026, 11, 24);

describe("parseMoney", () => {
  it.each([
    ["450 000 DH", 450_000, "MAD"],
    ["450\u202f000 dirhams hors taxes", 450_000, "MAD"],
    ["450.000,50 MAD", 450_000.5, "MAD"],
    ["450,000 MAD", 450_000, "MAD"],
    ["1 250,75", 1_250.75, "MAD"],
    ["450k", 450_000, "MAD"],
    ["1,2 million de dirhams", 1_200_000, "MAD"],
    ["2 MDH", 2_000_000, "MAD"],
    ["12 000 €", 12_000, "EUR"],
    ["entre 300 000 et 450 000 DH", 450_000, "MAD"],
    ["50 mètres à 10 $", 50, "USD"]
  ])("reads %s", (text, amount, currency) => expect(parseMoney(text)).toEqual({ amount, currency }));

  it.each(["", "pas encore connu", "0 DH"])("finds no amount in %j", (text) => expect(parseMoney(text)).toBeNull());
});

describe("parseDeadline", () => {
  it.each([
    ["avant fin mars", "2027-03-31"],
    ["fin février 2028", "2028-02-29"],
    ["avant mars", "2027-02-28"],
    ["avant janvier", "2026-12-31"],
    ["15 avril", "2027-04-15"],
    ["le 1er mars 2027", "2027-03-01"],
    ["mi-juin", "2027-06-15"],
    ["début mai", "2027-05-05"],
    ["août 2027", "2027-08-31"],
    ["28/12", "2026-12-28"],
    ["31/01/27", "2027-01-31"],
    ["2027-02-26", "2027-02-26"],
    ["dans 3 mois", "2027-03-24"],
    ["d'ici 2 semaines", "2027-01-07"],
    ["fin de l'année", "2026-12-31"],
    ["T2 2027", "2027-06-30"],
    ["premier trimestre", "2027-03-31"]
  ])("reads %s", (text, date) => expect(parseDeadline(text, today)).toEqual({ date }));

  it.each([
    ["sous 30 jours", "30 jours"],
    ["2 mois après la commande", "2 mois"],
    ["en 1 semaine", "1 semaine"]
  ])("keeps %s as a delay after the order", (text, delay) => expect(parseDeadline(text, today)).toEqual({ delay }));

  it.each(["", "au plus vite", "31/02/2027", "32 mars"])("does not guess %j", (text) =>
    expect(parseDeadline(text, today)).toBeNull()
  );

  it("counts whole days", () => expect(daysUntil("2027-01-01", today)).toBe(8));
});
