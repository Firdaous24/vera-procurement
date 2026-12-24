import type { ProcurementDraft } from "../../types/api";
import { getQuestion } from "./interviewDiscovery";
import type { ProcurementSync, SyncSnapshot } from "./procurementSync";

/** Say truthfully whether the answers are on the server, and what to do if not. */
export function SaveStatus({
  status,
  reference,
  sync
}: {
  status: SyncSnapshot;
  reference: string;
  sync: ProcurementSync;
}) {
  if (status.phase === "error") {
    return (
      <div className="save-status notice warning" role="alert">
        <p>
          <strong>{Object.keys(status.pending).length ? "Not saved." : "Not up to date."}</strong> {status.message} Your
          answers are kept in this browser.
        </p>
        <div className="actions">
          <button type="button" className="secondary-button" onClick={() => void sync.retry()}>
            Retry
          </button>
        </div>
      </div>
    );
  }
  if (status.phase === "conflict") {
    return (
      <div className="save-status notice warning" role="alert">
        <p>
          <strong>Not saved.</strong> This interview was changed in another tab or browser. Nothing has been overwritten.
          Your unsaved answers:
        </p>
        <ul>
          {Object.entries(status.pending).map(([questionId, answer]) => (
            <li key={questionId}>
              <strong>{questionLabel(questionId)}:</strong> {answer.skipped ? "Skipped" : answer.value}
            </li>
          ))}
        </ul>
        <div className="actions">
          <button type="button" className="secondary-button" onClick={() => sync.loadServerVersion()}>
            Load the saved version and drop my unsaved answers
          </button>
          <button type="button" className="secondary-button" onClick={() => sync.keepLocalAnswers()}>
            Keep my answers
          </button>
        </div>
      </div>
    );
  }
  if (status.phase === "local") {
    return (
      <div className="save-status notice warning" role="alert">
        <p>
          <strong>Not saved.</strong> These answers exist only in this browser.
        </p>
        <div className="actions">
          <button type="button" className="secondary-button" onClick={() => sync.sendLocalDraft()}>
            Save them on the server
          </button>
        </div>
      </div>
    );
  }
  return (
    <p className="save-status" role="status">
      {status.phase === "saving" ? "Saving..." : null}
      {status.phase === "saved" ? `Saved - ${reference}` : null}
    </p>
  );
}

/** Offer the interviews this user started, possibly on another computer. */
export function ResumeDrafts({
  drafts,
  onResume,
  onDismiss
}: {
  drafts: ProcurementDraft[];
  onResume: (sessionId: string) => void;
  onDismiss: () => void;
}) {
  return (
    <section className="resume-drafts" aria-label="Interviews to resume">
      <p>You have interviews saved on the server.</p>
      <ul>
        {drafts.map((draft) => (
          <li key={draft.session_id}>
            <span>
              <strong>{draft.tender_reference}</strong> {draft.title}
            </span>
            <button
              type="button"
              className="secondary-button"
              aria-label={`Resume ${draft.tender_reference}`}
              onClick={() => onResume(draft.session_id)}
            >
              Resume
            </button>
          </li>
        ))}
      </ul>
      <div>
        <button type="button" className="link-button" onClick={onDismiss}>
          Start a new interview
        </button>
      </div>
    </section>
  );
}

function questionLabel(questionId: string): string {
  try {
    return getQuestion(questionId).label;
  } catch {
    return questionId;
  }
}
