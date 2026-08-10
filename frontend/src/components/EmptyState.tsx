export function EmptyState({ title, message }: { title: string; message: string }) {
  return (
    <div className="state-panel">
      <strong>{title}</strong>
      <span>{message}</span>
    </div>
  );
}
