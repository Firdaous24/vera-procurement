import { useEffect, useRef, useState, type ReactNode } from "react";
import { evaApi } from "../../api/client";
import { usePermission } from "../../auth/AuthContext";
import { celebrate } from "../../design/celebrate";
import { Icon } from "../../design/Icon";
import { Button, ButtonLink } from "../../design/ui";
import { texts } from "../../texts";
import { errorText } from "../../utils/format";
import type { Answers } from "./procurementState";
import { FINAL_NOTE, isOpen, MAX_TEXT, questions } from "./questions";
import type { SpecificationState } from "./useSpecification";

const t = texts.assistant;
const r = t.review;

/** After the last question: write, read again, ask for the approval, register. */
export function NextStep({
  specification,
  answers,
  isLatest,
  outdated,
  focus,
  doubts,
  onShowDoubts,
  onWrite,
  onReview
}: {
  specification: SpecificationState;
  answers: Answers;
  isLatest: boolean;
  /** The answers changed after this version was written. */
  outdated: boolean;
  focus: boolean;
  /** How many points could be misunderstood, or null when they could not be read. */
  doubts: number | null;
  onShowDoubts: () => void;
  onWrite: (note: string) => Promise<void>;
  onReview: () => void;
}) {
  const { job, run, active, busy, validation } = specification;
  const canSubmit = usePermission("validation.request");
  const [note, setNote] = useState(answers[FINAL_NOTE]?.value ?? "");
  const [starting, setStarting] = useState(false);
  const [saving, setSaving] = useState(false);
  const [saved, setSaved] = useState<string | null>(null);
  const [problem, setProblem] = useState("");

  async function write() {
    setStarting(true);
    try {
      await onWrite(note.trim());
    } finally {
      setStarting(false);
    }
  }

  async function save() {
    setSaving(true);
    setProblem("");
    try {
      const reply = await evaApi.saveGeneratedTender({ session_id: run!.session_id, generation_id: run!.generation_id });
      celebrate(document.querySelector(".says .vera"), 22, 110);
      setSaved(reply.tender_reference);
    } catch (error) {
      setProblem(errorText(error));
    } finally {
      setSaving(false);
    }
  }

  if (active && job)
    return (
      <Step title={t.writing.title} focus={focus}>
        <p className="lead" role="status">
          {specification.connectionLost ? t.writing.lost : t.writing.progress(job.completed_sections, job.total_sections)}
        </p>
        <span
          className="track"
          role="progressbar"
          aria-label={t.writing.title}
          aria-valuemin={0}
          aria-valuemax={job.total_sections}
          aria-valuenow={job.completed_sections}
        >
          <i style={{ "--part": job.completed_sections / job.total_sections } as React.CSSProperties} />
        </span>
        <button type="button" className="link" disabled={busy} onClick={() => void specification.cancel()}>
          {t.writing.cancel}
        </button>
      </Step>
    );

  // A stopped writing is history once a later version exists.
  if (job && t.writing.stopped[job.status] && !(run && run.created_at > job.updated_at))
    return (
      <Step title={t.writing.stopped[job.status]} focus={focus}>
        <p className="lead">{t.writing.kept(job.completed_sections, job.total_sections)}</p>
        <Button busy={busy} onClick={() => void specification.retry()}>
          {t.writing.resume}
        </Button>
      </Step>
    );

  const waiting = run?.status === "submitted";
  if (!run?.specification || (outdated && isLatest && !waiting && run.status !== "approved")) {
    const open = questions.filter((question) => isOpen(question, answers)).length;
    return (
      <Step title={t.write.title} focus={focus} next={t.write.next}>
        <p className="lead">{run ? t.write.again : t.write.ready}</p>
        {open ? <p className="notice">{t.write.open(open)}</p> : null}
        {doubts ? (
          <div className="notice">
            <div>
              <p>
                <strong>{t.doubts.count(doubts)}</strong> {t.doubts.detail}
              </p>
              <button type="button" className="chip" onClick={onShowDoubts}>
                {t.doubts.show}
              </button>
            </div>
          </div>
        ) : doubts === null ? (
          <p className="notice">{t.doubts.failed}</p>
        ) : null}
        <label className="field">
          {t.write.note}
          <textarea
            rows={2}
            maxLength={MAX_TEXT}
            placeholder={t.write.noteHint}
            value={note}
            onChange={(event) => setNote(event.target.value)}
          />
        </label>
        <Button busy={starting || busy} onClick={() => void write()}>
          {starting ? t.write.starting : run ? t.write.rewrite : t.write.start}
        </Button>
      </Step>
    );
  }

  if (waiting)
    return (
      <Step title={r.submitted} focus={focus}>
        <p className="lead">{r.submittedDetail}</p>
        <ButtonLink to="/">{r.home}</ButtonLink>
      </Step>
    );

  if (run.status === "approved")
    return saved ? (
      <Step title={r.saved} focus>
        <ButtonLink to={`/admin/tenders/${encodeURIComponent(saved)}`}>{r.open}</ButtonLink>
      </Step>
    ) : (
      <Step title={r.approved} focus={focus}>
        <p className="lead">{r.approvedBy(run.approved_by_name ?? texts.approvals.unknownRequester)}</p>
        {problem ? (
          <p className="feedback wrong" role="alert">
            <Icon name="alert" size={18} />
            {problem}
          </p>
        ) : null}
        <Button busy={saving} disabled={!isLatest} onClick={() => void save()}>
          {r.save}
        </Button>
      </Step>
    );

  const left = run.specification.sections.flatMap((section) => section.paragraphs).filter((item) => item.needs_review).length;
  const refused = validation?.decision && ["changes_requested", "rejected"].includes(run.status);
  if (refused)
    return (
      <Step title={run.status === "rejected" ? r.rejected : r.changes} focus={focus}>
        <p className="quiet">{r.by(validation.decision!.decided_by_name ?? validation.decision!.decided_by ?? texts.approvals.unknownRequester)}</p>
        <blockquote>{validation.decision!.comments}</blockquote>
        <p className="lead">{r.correct}</p>
      </Step>
    );

  return (
    <Step
      title={left ? r.left(left) : r.ready}
      focus={focus}
      next={left ? r.afterReview : r.afterSubmit}
    >
      <p className="lead">{left ? r.leftDetail : canSubmit ? r.readyDetail : r.cannotSubmit}</p>
      {left ? (
        <Button onClick={onReview} disabled={!isLatest}>
          {r.next}
        </Button>
      ) : canSubmit ? (
        <Button
          busy={busy}
          disabled={!isLatest}
          onClick={async () => {
            if (await specification.submit(run.generation_id)) celebrate(document.querySelector(".says .vera"), 22, 110);
          }}
        >
          {r.submit}
        </Button>
      ) : null}
    </Step>
  );
}

function Step({
  title,
  focus,
  next,
  children
}: {
  title: string;
  focus: boolean;
  next?: string;
  children: ReactNode;
}) {
  const heading = useRef<HTMLHeadingElement>(null);
  useEffect(() => {
    if (focus) heading.current?.focus({ preventScroll: window.innerWidth > 900 });
  }, [focus, title]);
  return (
    <div className="next-step cascade">
      <h1 className="big" ref={heading} tabIndex={-1}>
        {title}
      </h1>
      {children}
      {next ? (
        <span className="next">
          {t.after}
          <strong>{next}</strong>
        </span>
      ) : null}
    </div>
  );
}
