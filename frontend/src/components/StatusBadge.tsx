type StatusBadgeProps = {
  value: string | null | undefined;
};

export function StatusBadge({ value }: StatusBadgeProps) {
  const normalized = value ?? "unknown";
  return <span className={`badge status-${normalized}`}>{label(normalized)}</span>;
}

function label(value: string): string {
  return value.replaceAll("_", " ");
}
