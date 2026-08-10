type SummaryCardProps = {
  label: string;
  value: string | number;
  supportingText?: string;
};

export function SummaryCard({ label, value, supportingText }: SummaryCardProps) {
  return (
    <section className="summary-card" aria-label={label}>
      <span>{label}</span>
      <strong>{value}</strong>
      {supportingText ? <small>{supportingText}</small> : null}
    </section>
  );
}
