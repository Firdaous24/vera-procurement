import { ApiError } from "../api/client";
import { texts } from "../texts";

export function formatDay(value: string): string {
  return new Intl.DateTimeFormat("fr-FR", { dateStyle: "long" }).format(new Date(value));
}

/** A day written as 2027-03-31, without any time zone. */
export function formatCalendarDay(value: string): string {
  return new Intl.DateTimeFormat("fr-FR", { dateStyle: "long", timeZone: "UTC" }).format(new Date(`${value}T00:00:00Z`));
}

/** A date with its time, for something that happened. */
export function formatMoment(value: string): string {
  return new Intl.DateTimeFormat("fr-FR", { dateStyle: "long", timeStyle: "short" }).format(new Date(value));
}

export function formatMoney(amount: number, currency: string | null): string {
  const number = new Intl.NumberFormat("fr-FR", { maximumFractionDigits: 2 }).format(amount);
  return currency ? `${number} ${currency}` : number;
}

const relativeDays = new Intl.RelativeTimeFormat("fr-FR", { numeric: "auto" });

/** Say how far a date is, in calendar days of the reader. */
export function formatDaysFromNow(value: string, now = new Date()): string {
  const midnight = (date: Date) => new Date(date.getFullYear(), date.getMonth(), date.getDate()).getTime();
  return relativeDays.format(Math.round((midnight(new Date(value)) - midnight(now)) / 86_400_000), "day");
}

/** What to tell the user about a failed request. */
export function errorText(error: unknown): string {
  if (error instanceof ApiError) return error.message;
  return error instanceof TypeError ? texts.common.offline : texts.common.unknownError;
}
