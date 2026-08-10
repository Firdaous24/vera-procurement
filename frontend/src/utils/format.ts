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
