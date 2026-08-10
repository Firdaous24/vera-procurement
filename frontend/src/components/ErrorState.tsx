export function ErrorState({ message }: { message: string }) {
  return (
    <div className="state-panel error" role="alert">
      <strong>Unable to load data</strong>
      <span>{message}</span>
    </div>
  );
}
