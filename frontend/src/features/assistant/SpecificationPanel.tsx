import { Download, Save, Send } from "lucide-react";
import { useState } from "react";
import { evaApi } from "../../api/client";
import { usePermission } from "../../auth/AuthContext";
import type { AIGenerationJob, AISpecificationParagraph, GeneratedTenderSaveResponse, PassageChange } from "../../types/api";
import {
  buildSpecificationDocument,
  downloadSpecificationDocx,
  downloadSpecificationPdf,
  type DocumentPassage
} from "./document";
import { DocumentBlocks } from "./document/DocumentBlocks";
import type { SpecificationState } from "./useSpecification";

/** Writing progress, then the stored document exactly as the files contain it. */
export function SpecificationPanel({
  specification,
  sessionRevision
}: {
  specification: SpecificationState;
  sessionRevision: number | null;
}) {
  const { job, run, active, busy, error } = specification;
  const stopped = job && ["failed", "cancelled", "interrupted"].includes(job.status);
  // A stopped job is history once a later version exists.
  const showStopped = stopped && !(run && run.created_at > job.updated_at);
  if (!active && !run && !showStopped && !error) return null;

  return (
    <section className="specification-panel" aria-label="Specification">
      {error ? (
        <div className="save-status notice warning" role="alert">
          <p>{error}</p>
          <div className="actions">
            <button type="button" className="secondary-button" disabled={busy} onClick={() => void specification.reload()}>
              Load the latest version
            </button>
          </div>
        </div>
      ) : null}
      {active && job ? <WritingProgress job={job} specification={specification} /> : null}
      {showStopped && job ? (
        <div className="save-status notice warning" role="alert">
          <p>
            <strong>{stoppedLabels[job.status]}</strong> {job.completed_sections} of {job.total_sections} sections were
            finished and are kept.
          </p>
          <div className="actions">
            <button type="button" className="secondary-button" disabled={busy} onClick={() => void specification.retry()}>
              Continue writing
            </button>
          </div>
        </div>
      ) : null}
      {run?.specification ? (
        <Document
          key={run.generation_id}
          specification={specification}
          outdated={sessionRevision !== null && run.session_revision < sessionRevision}
        />
      ) : null}
    </section>
  );
}

const stoppedLabels: Partial<Record<AIGenerationJob["status"], string>> = {
  failed: "The writing failed.",
  cancelled: "The writing was cancelled.",
  interrupted: "The writing was interrupted because the server stopped."
};

const stepLabels: Partial<Record<AIGenerationJob["status"], string>> = {
  queued: "Waiting to start",
  running: "Writing",
  reviewing: "Reviewing",
  rewriting: "Improving"
};

function WritingProgress({ job, specification }: { job: AIGenerationJob; specification: SpecificationState }) {
  return (
    <div className="specification-progress">
      <h2>Writing the specification</h2>
      <p role="status">
        {specification.connectionLost
          ? "Connection lost. The server goes on writing; progress will come back by itself."
          : `${job.completed_sections} of ${job.total_sections} sections written.`}
      </p>
      <progress aria-label="Sections written" max={job.total_sections} value={job.completed_sections} />
      <ol>
        {job.sections.map((section, index) => {
          const done = index < job.completed_sections;
          const current = !done && section.section_type === job.current_section;
          return (
            <li key={section.section_type} className={done ? "done" : current ? "current" : ""}>
              <span lang="fr">{section.title}</span>
              <span>{done ? "Written" : current ? stepLabels[job.status] : "Waiting"}</span>
            </li>
          );
        })}
      </ol>
      <p>You can leave this page: the writing continues on the server.</p>
      <button type="button" className="secondary-button" disabled={specification.busy} onClick={() => void specification.cancel()}>
        Cancel
      </button>
    </div>
  );
}

function Document({ specification, outdated }: { specification: SpecificationState; outdated: boolean }) {
  const { versions, busy, active } = specification;
  const run = specification.run!;
  const [exporting, setExporting] = useState<"docx" | "pdf" | null>(null);
  const [saving, setSaving] = useState(false);
  const [saved, setSaved] = useState<GeneratedTenderSaveResponse | null>(null);
  const [problem, setProblem] = useState("");
  const document = buildSpecificationDocument(run);
  const isLatest = versions[0]?.generation_id === run.generation_id;
  const waiting = run.status === "submitted";
  const canChange = isLatest && !active && !busy && !waiting;
  const canSubmit = usePermission("validation.request");
  const validation = specification.validation;
  const paragraphs = new Map(
    run.specification!.sections.flatMap((section) => section.paragraphs).map((item) => [item.paragraph_id, item])
  );
  const toReview = [...paragraphs.values()].filter((item) => item.needs_review).length;
  const reviewNotes = run
    .specification!.sections.map((section) => ({
      title: section.title,
      items: [...(section.assumptions_used ?? []), ...(section.unresolved_questions ?? [])]
    }))
    .filter((section) => section.items.length);

  async function download(format: "docx" | "pdf") {
    setExporting(format);
    setProblem("");
    try {
      // Read the version again: the file always comes from the database.
      const stored = await evaApi.getSpecification(run.session_id, run.generation_id);
      await (format === "docx" ? downloadSpecificationDocx(stored) : downloadSpecificationPdf(stored));
    } catch (error) {
      setProblem(error instanceof Error && error.name !== "TypeError" ? error.message : "The file could not be created. Try again.");
    } finally {
      setExporting(null);
    }
  }

  async function saveAsTender() {
    setSaving(true);
    setProblem("");
    try {
      setSaved(
        await evaApi.saveGeneratedTender({ session_id: run.session_id, generation_id: run.generation_id })
      );
    } catch (error) {
      setProblem(error instanceof Error ? error.message : "Unable to save the tender.");
    } finally {
      setSaving(false);
    }
  }

  return (
    <>
      <div className="specification-toolbar">
        <label htmlFor="specification-version">
          Version
          <select
            id="specification-version"
            value={run.generation_id}
            disabled={busy}
            onChange={(event) => void specification.select(event.target.value)}
          >
            {versions.map((item, index) => (
              <option key={item.generation_id} value={item.generation_id}>
                {item.version_number}
                {index === 0 ? " (latest)" : ""}
              </option>
            ))}
          </select>
        </label>
        <button type="button" onClick={() => void download("docx")} disabled={exporting !== null}>
          <Download size={16} aria-hidden="true" />
          {exporting === "docx" ? "Preparing..." : "DOCX"}
        </button>
        <button type="button" onClick={() => void download("pdf")} disabled={exporting !== null}>
          <Download size={16} aria-hidden="true" />
          {exporting === "pdf" ? "Preparing..." : "PDF"}
        </button>
        <button type="button" onClick={() => void saveAsTender()} disabled={saving || !canChange}>
          <Save size={16} aria-hidden="true" />
          {saving ? "Saving..." : "Save as Tender"}
        </button>
        {canSubmit && run.status === "generated" ? (
          <button
            type="button"
            disabled={!canChange || toReview > 0}
            onClick={() => void specification.submit(run.generation_id)}
          >
            <Send size={16} aria-hidden="true" />
            Request approval
          </button>
        ) : null}
      </div>
      {problem ? (
        <p className="form-error" role="alert">
          {problem}
        </p>
      ) : null}
      {outdated && isLatest ? (
        <p className="specification-hint">
          Your answers changed after this version was written. Generate the specification again to include them.
        </p>
      ) : null}
      {waiting ? (
        <p className="specification-hint" role="status">
          This version is waiting for a validator. It cannot change until a decision is recorded.
        </p>
      ) : null}
      {validation?.decision && validation.status !== "approved" ? (
        <div className="save-status notice warning">
          <p>
            <strong>{validation.status === "rejected" ? "Rejected" : "Changes requested"}</strong> by{" "}
            {validation.decision.decided_by_name ?? validation.decision.decided_by}: {validation.decision.comments}
          </p>
          {isLatest ? <p>Correct the document, then request approval of the new version.</p> : null}
        </div>
      ) : null}
      {!isLatest ? (
        <p className="specification-hint">This is an older version. It can be read and downloaded, not changed.</p>
      ) : null}
      {toReview ? (
        <p className="specification-hint">
          {toReview === 1 ? "1 passage needs" : `${toReview} passages need`} your review. Keep, correct or remove each
          one. Every change creates a new version.
        </p>
      ) : null}
      {saved ? (
        <div className="assistant-evidence success" role="status">
          <span>Saved tender</span>
          <strong>
            {saved.tender_reference}, version {run.version_number}
          </strong>
          <a className="workspace-open-link" href={`/admin/tenders/${encodeURIComponent(saved.tender_reference)}`}>
            Open Tender Workspace
          </a>
        </div>
      ) : null}

      <article className="specification-document" lang="fr" aria-label="Cahier des charges">
        <h2>{document.title}</h2>
        <dl>
          {document.details.map((row) => (
            <div key={row.label}>
              <dt>{row.label}</dt>
              <dd>{row.value}</dd>
            </div>
          ))}
        </dl>
        {document.sections.map((section) => (
          <section key={section.id}>
            <h3>{section.title}</h3>
            {section.passages.map((passage) => (
              <Passage
                key={passage.id}
                passage={passage}
                paragraph={paragraphs.get(passage.id)!}
                editable={isLatest && !active && !waiting}
                disabled={!canChange}
                onChange={(change) => specification.revise(run.generation_id, [change])}
              />
            ))}
          </section>
        ))}
      </article>

      {reviewNotes.length ? (
        <details className="specification-notes">
          <summary>Assumptions and open questions (not part of the document)</summary>
          {reviewNotes.map((section) => (
            <div key={section.title} lang="fr">
              <strong>{section.title}</strong>
              <ul>
                {section.items.map((item) => (
                  <li key={item}>{item}</li>
                ))}
              </ul>
            </div>
          ))}
        </details>
      ) : null}
    </>
  );
}

function Passage({
  passage,
  paragraph,
  editable,
  disabled,
  onChange
}: {
  passage: DocumentPassage;
  paragraph: AISpecificationParagraph;
  editable: boolean;
  disabled: boolean;
  onChange: (change: PassageChange) => Promise<boolean>;
}) {
  const [draft, setDraft] = useState<string | null>(null);
  const id = passage.id;

  return (
    <div className={`specification-passage ${passage.note ? "to-review" : ""}`}>
      {passage.note ? <p className="passage-note">{passage.note}</p> : null}
      {draft === null ? (
        <DocumentBlocks blocks={passage.blocks} />
      ) : (
        <textarea
          aria-label="Corrected passage"
          value={draft}
          rows={8}
          maxLength={20000}
          onChange={(event) => setDraft(event.target.value)}
        />
      )}
      {editable ? (
        <div className="passage-actions" lang="en">
          {draft === null ? (
            <>
              {paragraph.needs_review ? (
                <button type="button" disabled={disabled} onClick={() => void onChange({ paragraph_id: id, action: "keep" })}>
                  Keep
                </button>
              ) : null}
              <button type="button" disabled={disabled} onClick={() => setDraft(paragraph.text)}>
                Correct
              </button>
              <button
                type="button"
                disabled={disabled}
                onClick={() => {
                  if (window.confirm("Remove this passage? The previous version keeps it.")) {
                    void onChange({ paragraph_id: id, action: "remove" });
                  }
                }}
              >
                Remove
              </button>
            </>
          ) : (
            <>
              <button
                type="button"
                disabled={disabled || !draft.trim()}
                onClick={() => void onChange({ paragraph_id: id, action: "correct", text: draft })}
              >
                Save as new version
              </button>
              <button type="button" onClick={() => setDraft(null)}>
                Discard
              </button>
            </>
          )}
        </div>
      ) : null}
    </div>
  );
}
