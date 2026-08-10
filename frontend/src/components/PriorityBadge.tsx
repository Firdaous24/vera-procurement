type PriorityBadgeProps = {
  value: string | null | undefined;
};

export function PriorityBadge({ value }: PriorityBadgeProps) {
  const normalized = value ?? "unknown";
  return <span className={`badge priority-${normalized}`}>{normalized}</span>;
}
