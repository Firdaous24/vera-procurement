import { useState } from "react";
import { evaApi } from "../../api/client";
import { Icon } from "../../design/Icon";
import { Button, Dialog } from "../../design/ui";
import { texts } from "../../texts";
import type { AIGenerationJob, AISpecificationParagraph, AISpecificationRun, PassageChange } from "../../types/api";
import { errorText } from "../../utils/format";
import { buildSpecificationDocument, downloadSpecificationDocx, downloadSpecificationPdf, type DocumentPassage } from "./document";
import { DocumentBlocks } from "./document/DocumentBlocks";

const t = texts.assistant.document;
const w = texts.assistant.writing;

/** The sections being written, in the order of the document. */
export function WritingList({ job }: { job: AIGenerationJob }) {
  return (
    <ol>
      {job.sections.map((section, index) => {
        const done = index < job.completed_sections;
        const here = !done && section.section_type === job.current_section;
        return (
          <li key={section.section_type} className={`row ${done ? "done" : here ? "here" : "later"}`}>
            <span className="number" aria-hidden="true">
              {done ? <Icon name="check" size={18} /> : index + 1}
            </span>
            <h3>{section.title}</h3>
            <span className="quiet">{done ? w.done : here ? w.steps[job.status] : w.waiting}</span>
          </li>
        );
      })}
    </ol>
  );
}

/** A stored version, exactly as the files contain it. */
export function SpecificationSheet({
  run,
  editable,
  busy,
  onChange
}: {
  run: AISpecificationRun;
  editable: boolean;
  busy: boolean;
  onChange: (change: PassageChange) => Promise<boolean>;
}) {
  const document = buildSpecificationDocument(run);
  const paragraphs = new Map(
    run.specification!.sections.flatMap((section) => section.paragraphs).map((item) => [item.paragraph_id, item])
  );
  const notes = run
    .specification!.sections.map((section) => ({
      title: section.title,
      items: [...(section.assumptions_used ?? []), ...(section.unresolved_questions ?? [])]
    }))
    .filter((section) => section.items.length);
  return (
    <>
      <article className="document" aria-label={t.title}>
        <h3 className="title">{document.title}</h3>
        <dl className="facts">
          {document.details.map((row) => (
            <div key={row.label}>
              <dt>{row.label}</dt>
              <dd>{row.value}</dd>
            </div>
          ))}
        </dl>
        {document.sections.map((section) => (
          <section key={section.id}>
            <h3 className="title">{section.title}</h3>
            {section.passages.map((passage) => (
              <Passage
                key={passage.id}
                passage={passage}
                paragraph={paragraphs.get(passage.id)!}
                editable={editable}
                busy={busy}
                onChange={onChange}
              />
            ))}
          </section>
        ))}
      </article>
      {notes.length ? (
        <details className="side-notes">
          <summary>{t.notes}</summary>
          {notes.map((section) => (
            <div key={section.title}>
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
  busy,
  onChange
}: {
  passage: DocumentPassage;
  paragraph: AISpecificationParagraph;
  editable: boolean;
  busy: boolean;
  onChange: (change: PassageChange) => Promise<boolean>;
}) {
  const [draft, setDraft] = useState<string | null>(null);
  const [removing, setRemoving] = useState(false);
  const id = passage.id;
  return (
    <div className={passage.note ? "passage to-review" : "passage"} data-review={passage.note ? "" : undefined}>
      {passage.note ? <p className="note">{passage.note}</p> : null}
      {draft === null ? (
        <DocumentBlocks blocks={passage.blocks} />
      ) : (
        <textarea
          autoFocus
          aria-label={t.correction}
          value={draft}
          rows={8}
          maxLength={20_000}
          onChange={(event) => setDraft(event.target.value)}
        />
      )}
      {!editable ? null : draft === null ? (
        <div className="passage-actions">
          {paragraph.needs_review ? (
            <button type="button" className="chip" disabled={busy} onClick={() => void onChange({ paragraph_id: id, action: "keep" })}>
              {t.keep}
            </button>
          ) : null}
          <button
            type="button"
            className={paragraph.needs_review ? "chip" : "link"}
            disabled={busy}
            onClick={() => setDraft(paragraph.origin === "missing" ? "" : paragraph.text)}
          >
            {t.correct}
          </button>
          <button
            type="button"
            className={paragraph.needs_review ? "chip" : "link"}
            disabled={busy}
            onClick={() => setRemoving(true)}
          >
            {t.remove}
          </button>
        </div>
      ) : (
        <div className="passage-actions">
          <Button
            small
            busy={busy}
            icon="check"
            disabled={!draft.trim()}
            onClick={() => void onChange({ paragraph_id: id, action: "correct", text: draft })}
          >
            {t.saveCorrection}
          </Button>
          <button type="button" className="link" onClick={() => setDraft(null)}>
            {texts.assistant.cancel}
          </button>
        </div>
      )}
      {removing ? (
        <Dialog title={t.removeTitle} onClose={() => setRemoving(false)}>
          <p>{t.removeDetail}</p>
          <div className="actions">
            <Button
              small
              icon={null}
              onClick={() => {
                setRemoving(false);
                void onChange({ paragraph_id: id, action: "remove" });
              }}
            >
              {t.remove}
            </Button>
            <button type="button" className="link" onClick={() => setRemoving(false)}>
              {texts.assistant.cancel}
            </button>
          </div>
        </Dialog>
      ) : null}
    </div>
  );
}

/** The files are made from the version read again in the database, never from the screen. */
export function Downloads({ run }: { run: AISpecificationRun }) {
  const [preparing, setPreparing] = useState<"docx" | "pdf" | null>(null);
  const [problem, setProblem] = useState("");

  async function download(format: "docx" | "pdf") {
    setPreparing(format);
    setProblem("");
    try {
      const stored = await evaApi.getSpecification(run.session_id, run.generation_id);
      await (format === "docx" ? downloadSpecificationDocx(stored) : downloadSpecificationPdf(stored));
    } catch (error) {
      setProblem(`${t.downloadFailed} ${errorText(error)}`);
    } finally {
      setPreparing(null);
    }
  }

  return (
    <>
      {(["docx", "pdf"] as const).map((format) => (
        <button
          key={format}
          type="button"
          className="chip"
          disabled={preparing !== null}
          onClick={() => void download(format)}
        >
          <Icon name="download" size={18} />
          <span className="sr">{t.download} </span>
          {preparing === format ? t.preparing : format === "docx" ? t.word : t.pdf}
        </button>
      ))}
      {problem ? (
        <p className="feedback wrong" role="alert">
          {problem}
        </p>
      ) : null}
    </>
  );
}
