import { useCallback, useEffect, useRef, useState } from "react";
import { evaApi } from "../../api/client";
import { useAuth } from "../../auth/AuthContext";
import { celebrate } from "../../design/celebrate";
import { usePageTitle } from "../../design/headerSlot";
import { Icon } from "../../design/Icon";
import { Dialog } from "../../design/ui";
import { VeraSays, type Mood } from "../../design/Vera";
import { texts } from "../../texts";
import type { ProcurementDraft } from "../../types/api";
import { AnswersSheet, Figures } from "./AnswersSheet";
import { clearProcurementState, loadProcurementState, saveProcurementState, type Answers } from "./procurementState";
import { hasUnsavedAnswers, sameAnswers, UnsentAnswersError } from "./procurementSync";
import { QuestionForm } from "./QuestionForm";
import {
  FINAL_NOTE,
  isDone,
  keyFigures,
  nextQuestion,
  questions,
  skipped,
  toAnswers,
  type Fields,
  type QuestionId
} from "./questions";
import { SaveNotice } from "./SaveNotice";
import { Downloads, SpecificationSheet, WritingList } from "./SpecificationSheet";
import { NextStep } from "./NextStep";
import { useProcurementSync } from "./useProcurementSync";
import { useRequirementRemarks } from "./useRequirementRemarks";
import { useSpecification } from "./useSpecification";
import "./assistant.css";

const t = texts.assistant;
const ALL = questions.length;

export function AssistantPage({ openSessionId = null }: { openSessionId?: string | null }) {
  const user = useAuth();
  const [stored] = useState(loadProcurementState);
  const [answers, setAnswers] = useState<Answers>(stored?.answeredQuestions ?? {});
  const [typing, setTyping] = useState(stored?.typing ?? null);
  const [editing, setEditing] = useState<number | null>(null);
  const [fresh, setFresh] = useState<QuestionId | null>(null);
  const [saying, setSaying] = useState<string>(() => {
    const name = user.display_name.split(" ")[0];
    return Object.keys(stored?.answeredQuestions ?? {}).length ? t.back(name) : t.hello(name);
  });
  const [mood, setMood] = useState<Mood>("rest");
  const [drafts, setDrafts] = useState<ProcurementDraft[]>([]);
  const [choosing, setChoosing] = useState(false);
  const [error, setError] = useState("");
  const [view, setView] = useState<"document" | "answers">("document");
  // Changes when the form must start again from the saved answers.
  const [round, setRound] = useState(0);
  const [moved, setMoved] = useState(false);
  const known = useRef(answers);
  const awaited = useRef<QuestionId | null>(null);
  const sheet = useRef<HTMLElement>(null);

  const { sync, status } = useProcurementSync(
    () => known.current,
    (saved) => {
      if (sameAnswers(saved, known.current)) return;
      known.current = saved;
      setAnswers(saved);
      setEditing(null);
      setRound((value) => value + 1);
    }
  );
  const session = status.session;
  const specification = useSpecification(session?.session_id ?? null);
  const { run, job, active, versions } = specification;
  const readOnly = Boolean(session && session.user_id !== user.user_id);
  const reached = nextQuestion(answers);
  const current = readOnly ? ALL : (editing ?? reached);
  const asking = current < ALL && !active;
  // Only once every question was seen: before that, a gap is not an oversight.
  const remarks = useRequirementRemarks(reached >= ALL ? session : null);
  const started = Object.keys(answers).length > 0;
  const title = answers.project_overview_primary?.value.split("\n")[0].slice(0, 120) || t.untitled;
  usePageTitle(t.title);

  useEffect(() => {
    if (started || typing) saveProcurementState({ answeredQuestions: answers, typing });
  }, [answers, started, typing]);

  const loadDrafts = useCallback(async () => {
    try {
      const { drafts: saved } = await evaApi.getProcurementDrafts();
      if (!Object.keys(known.current).length) setDrafts(saved);
    } catch {
      // Resuming is optional: a new interview can always be started.
    }
  }, []);

  const open = useCallback(
    async (sessionId: string) => {
      setError("");
      try {
        await sync.open(sessionId);
        setTyping(null);
      } catch (reason) {
        setError(reason instanceof UnsentAnswersError ? t.unsentFirst : t.openFailed);
      }
    },
    [sync]
  );

  useEffect(() => {
    if (openSessionId) void open(openSessionId);
    else if (!Object.keys(known.current).length && !sync.reference) void loadDrafts();
  }, [loadDrafts, open, openSessionId, sync]);

  // VERA thinks while the server works, and only smiles once it has confirmed.
  useEffect(() => {
    if (status.phase === "saving") setMood("think");
    if (status.phase === "error") {
      setMood("rest");
      setSaying(t.offline);
    }
    if (status.phase !== "saved") return;
    if (!awaited.current) {
      setMood("rest");
      return;
    }
    celebrate(sheet.current?.querySelector(`[data-section="${awaited.current}"] .number`), 10, 34);
    awaited.current = null;
    setMood("smile");
    const timer = window.setTimeout(() => setMood("rest"), 1800);
    return () => window.clearTimeout(timer);
  }, [status.phase, status.session?.revision_number]);

  function record(changes: Answers, question: QuestionId, sentence: string) {
    const next = { ...known.current, ...changes };
    known.current = next;
    awaited.current = question;
    setAnswers(next);
    setDrafts([]);
    setFresh(question);
    setTyping(null);
    setEditing(null);
    setMoved(true);
    setSaying(sentence);
    sync.save(changes);
  }

  function answer(fields: Fields[QuestionId]) {
    const question = questions[current];
    record(toAnswers(question, fields), question.id, editing === null ? t.replies[question.id] : t.revised);
  }

  function edit(index: number) {
    setTyping(null);
    setEditing(index);
    setMoved(true);
    setSaying(t.revise);
    setView("answers");
  }

  async function write(note: string) {
    setError("");
    if (note !== (answers[FINAL_NOTE]?.value ?? "")) {
      const change = { [FINAL_NOTE]: { value: note, skipped: !note, data: null } };
      known.current = { ...known.current, ...change };
      setAnswers(known.current);
      sync.save(change);
    }
    if (!(await sync.settled())) {
      setError(t.write.unsaved);
      return;
    }
    if (await specification.start()) setView("document");
  }

  function startAgain() {
    if (hasUnsavedAnswers() && !window.confirm(t.leave)) return;
    clearProcurementState();
    known.current = {};
    setAnswers({});
    setTyping(null);
    setEditing(null);
    setFresh(null);
    setError("");
    setRound((value) => value + 1);
    setSaying(t.hello(user.display_name.split(" ")[0]));
    sync.reset();
    void loadDrafts();
  }

  function showNextPassage() {
    setView("document");
    window.requestAnimationFrame(() => {
      const passage = sheet.current?.querySelector<HTMLElement>("[data-review]");
      passage?.scrollIntoView?.({ block: "center" });
      passage?.querySelector<HTMLElement>("button")?.focus({ preventScroll: true });
    });
  }

  function showDoubts() {
    setView("answers");
    window.requestAnimationFrame(() => {
      const first = sheet.current?.querySelector<HTMLElement>(".doubts");
      first?.scrollIntoView?.({ block: "center" });
      first?.focus({ preventScroll: true });
    });
  }

  const showDocument = Boolean(run?.specification) && (view === "document" || !asking) && !(view === "answers");
  const isLatest = Boolean(run) && versions[0]?.generation_id === run?.generation_id;
  const editable = !readOnly && isLatest && !active && run?.status !== "submitted";
  const done = questions.filter((question) => isDone(question, answers)).length;
  const question = questions[current];

  return (
    <div className="v assistant">
      <header className="dossier">
        <p>
          <strong>{title}</strong> {sync.reference ? <span className="quiet">{sync.reference}</span> : null}
        </p>
        {started && !active ? (
          <button type="button" className="link" onClick={startAgain}>
            {t.newDossier}
          </button>
        ) : drafts.length && !started ? (
          <button type="button" className="link" onClick={() => setChoosing(true)}>
            {t.resume}
          </button>
        ) : null}
      </header>
      {choosing ? (
        <Dialog title={t.resume} onClose={() => setChoosing(false)}>
          <ul className="drafts">
            {drafts.map((draft) => (
              <li key={draft.session_id}>
                <button
                  type="button"
                  className="chip"
                  onClick={() => {
                    setChoosing(false);
                    void open(draft.session_id);
                  }}
                >
                  {draft.title || t.untitled} <span className="quiet">{draft.tender_reference}</span>
                </button>
              </li>
            ))}
          </ul>
        </Dialog>
      ) : null}
      <Steps answers={answers} current={current} />
      <div className="v split">
        <section className="talk" aria-label={t.questionLabel}>
          <VeraSays
            mood={active ? "think" : mood}
            dots={questions.map((item) => isDone(item, answers))}
          >
            {readOnly ? t.readOnly : active ? t.writing.leave : (!asking && run && t.says[run.status]) || saying}
          </VeraSays>
          <SaveNotice status={status} sync={sync} />
          {error || specification.error ? (
            <div className="notice wrong" role="alert">
              <Icon name="alert" />
              <div>
                <p>{error || specification.error}</p>
                {specification.error ? (
                  <button type="button" className="chip" disabled={specification.busy} onClick={() => void specification.reload()}>
                    {t.document.reload}
                  </button>
                ) : null}
              </div>
            </div>
          ) : null}
          {asking ? (
            <QuestionForm
              key={`${question.id}-${round}-${editing === null}`}
              question={question}
              answers={answers}
              sessionId={session?.session_id ?? null}
              typed={typing?.question === question.id ? typing.fields : null}
              next={
                editing === null && current + 1 < ALL
                  ? t.questions[questions[current + 1].id][0]
                  : editing !== null && reached < ALL
                    ? t.questions[questions[reached].id][0]
                    : t.writingStep
              }
              editing={editing !== null}
              focus={moved}
              onType={(fields) => {
                setTyping({ question: question.id, fields });
                if (mood === "rest") setMood("listen");
              }}
              onAnswer={answer}
              onSkip={() => record(skipped(question), question.id, t.later)}
              onBack={current > 0 ? () => edit(current - 1) : null}
              onCancel={() => {
                setEditing(null);
                setTyping(null);
              }}
            />
          ) : readOnly ? null : (
            <NextStep
              key={`${run?.generation_id}-${job?.job_id}-${answers[FINAL_NOTE]?.value}`}
              specification={specification}
              answers={answers}
              isLatest={isLatest}
              outdated={Boolean(run && session && run.session_revision < session.revision_number)}
              onWrite={write}
              onReview={showNextPassage}
              focus={moved}
              doubts={remarks && remarks.length}
              onShowDoubts={showDoubts}
            />
          )}
        </section>

        <section className="sheet" ref={sheet} tabIndex={0} aria-label={showDocument ? t.document.title : t.answersTitle}>
          <header className="sheet-head">
            <div>
              <h2>{t.document.title}</h2>
              <span>
                {active && job ? t.writing.progress(job.completed_sections, job.total_sections) : showDocument ? null : t.count(done)}
              </span>
            </div>
            {run?.specification && !active ? (
              <div className="tools">
                <div className="switch" role="group" aria-label={t.document.show}>
                  {(["document", "answers"] as const).map((name) => (
                    <button key={name} type="button" aria-pressed={(name === "document") === showDocument} onClick={() => setView(name)}>
                      {name === "document" ? t.document.text : t.document.answers}
                    </button>
                  ))}
                </div>
                {showDocument ? (
                  <>
                    {versions.length > 1 ? (
                      <label className="version">
                        {t.document.version}
                        <select
                          value={run.generation_id}
                          disabled={specification.busy}
                          onChange={(event) => void specification.select(event.target.value)}
                        >
                          {versions.map((item, index) => (
                            <option key={item.generation_id} value={item.generation_id}>
                              {index ? item.version_number : t.document.latest(item.version_number)}
                            </option>
                          ))}
                        </select>
                      </label>
                    ) : null}
                    <Downloads run={run} />
                  </>
                ) : null}
              </div>
            ) : null}
            {active || showDocument ? null : <Figures figures={keyFigures(answers)} />}
          </header>
          {active && job ? (
            <WritingList job={job} />
          ) : showDocument && run ? (
            <>
              {isLatest ? null : <p className="notice">{t.document.older}</p>}
              <SpecificationSheet
                key={run.generation_id}
                run={run}
                editable={editable}
                busy={specification.busy}
                onChange={async (change) => {
                  const changed = await specification.revise(run.generation_id, [change]);
                  return changed;
                }}
              />
            </>
          ) : (
            <AnswersSheet
              answers={answers}
              current={asking ? current : -1}
              fresh={fresh}
              remarks={remarks ?? []}
              onEdit={readOnly || run?.status === "submitted" ? null : edit}
            />
          )}
        </section>
      </div>
    </div>
  );
}

/** The four steps, filled by the questions answered. */
function Steps({ answers, current }: { answers: Answers; current: number }) {
  return (
    <ol className="steps" aria-label={t.stepsLabel}>
      {t.steps.map((name, step) => {
        const inStep = questions.filter((question) => question.step === step);
        const done = inStep.filter((question) => isDone(question, answers)).length;
        const complete = done === inStep.length;
        const here = questions[current]?.step === step;
        return (
          <li key={name} className={here ? "here" : complete ? "done" : ""} aria-current={here ? "step" : undefined}>
            <span>
              {complete ? <Icon name="check" size={18} /> : null}
              {name}
              <small>{complete ? t.stepDone : t.stepCount(done, inStep.length)}</small>
            </span>
            <span className="track">
              <i style={{ "--part": done / inStep.length } as React.CSSProperties} />
            </span>
          </li>
        );
      })}
    </ol>
  );
}
