import { ApiError } from "../api/client";
import { texts } from "../texts";

export function formatDateTime(value: string | null | undefined): string {
  if (!value) {
    return "Not set";
  }
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) {
    return "Invalid date";
  }
  return new Intl.DateTimeFormat(undefined, {
    dateStyle: "medium",
    timeStyle: "short"
  }).format(date);
}

export function formatDuration(seconds: number | null | undefined): string {
  if (seconds === null || seconds === undefined) {
    return "Not available";
  }
  const absolute = Math.abs(seconds);
  const hours = Math.floor(absolute / 3600);
  const minutes = Math.floor((absolute % 3600) / 60);
  const prefix = seconds < 0 ? "Overdue by " : "";
  if (hours > 0) {
    return `${prefix}${hours}h ${minutes}m`;
  }
  return `${prefix}${minutes}m`;
}

export function formatEscalationLevel(level: number | null | undefined): string {
  if (!level) {
    return "Level 0";
  }
  return `Level ${level}`;
}

export function titleCase(value: string): string {
  return value
    .replaceAll("_", " ")
    .split(" ")
    .filter(Boolean)
    .map((part) => part.charAt(0).toUpperCase() + part.slice(1))
    .join(" ");
}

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

/** Say when an action is due, or that nothing is. */
export function dueText({ due_at, late }: { due_at: string | null; late: boolean }): string {
  if (!due_at) return texts.due.none;
  const when = formatDaysFromNow(due_at);
  return late ? texts.due.late(when) : when.charAt(0).toUpperCase() + when.slice(1);
}

/** What to tell the user about a failed request. */
export function errorText(error: unknown): string {
  if (error instanceof ApiError) return error.message;
  return error instanceof TypeError ? texts.common.offline : texts.common.unknownError;
}
