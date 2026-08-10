import { Link } from "react-router-dom";
import { PageHeader } from "../components/PageHeader";

export function NotFoundPage() {
  return (
    <>
      <PageHeader title="Page not found" />
      <div className="state-panel">
        <strong>The requested EVA page does not exist.</strong>
        <Link to="/dashboard">Return to dashboard</Link>
      </div>
    </>
  );
}
