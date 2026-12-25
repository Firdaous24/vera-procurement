import { useEffect, useRef } from "react";
import { reducedMotion } from "../../design/celebrate";
import { Icon } from "../../design/Icon";
import { texts } from "../../texts";
import type { RequirementRemark } from "../../types/api";
import { Doubts } from "./Doubts";
import { formatNumber, bars, isDone, isOpen, questions, reusedFrom, sayings, type Figure, type QuestionId } from "./questions";
import type { Answers } from "./procurementState";

const t = texts.assistant;

/** The answers beside the question, as sentences and in the order of the document. */
export function AnswersSheet({
  answers,
  current,
  fresh,
  remarks = [],
  onEdit
}: {
  answers: Answers;
  current: number;
  /** The section just confirmed: it is brought into view and written word by word. */
  fresh: QuestionId | null;
  /** What a supplier could misunderstand, shown under the answer concerned. */
  remarks?: RequirementRemark[];
  onEdit: ((index: number) => void) | null;
}) {
  const list = useRef<HTMLDivElement>(null);
  const started = questions.some((question) => isDone(question, answers));

  useEffect(() => {
    const sheet = list.current?.closest<HTMLElement>(".sheet");
    const section = fresh && list.current?.querySelector<HTMLElement>(`[data-section="${fresh}"]`);
    if (!sheet || !section || window.innerWidth <= 900 || sheet.scrollHeight <= sheet.clientHeight) return;
    sheet.scrollTo?.({ top: Math.max(0, section.offsetTop - 170), behavior: reducedMotion() ? "auto" : "smooth" });
  }, [fresh]);

  return (
    <>
      {started ? null : (
        <div className="empty-sheet">
          <SheetDrawing />
          <div>
            <h3 className="title">{t.emptyTitle}</h3>
            <p className="quiet">{t.emptyDetail}</p>
          </div>
        </div>
      )}
      <div ref={list}>
        {questions.map((question, index) => {
          const done = isDone(question, answers);
          const open = isOpen(question, answers);
          const here = index === current;
          const [title] = t.questions[question.id];
          const source = reusedFrom(answers[question.subjects[0]]?.data?.form);
          const status = here ? t.status.here : !done ? t.status.later : open ? t.status.open : null;
          return (
            <section
              key={question.id}
              data-section={question.id}
              className={`row ${open ? "check" : done ? "done" : here ? "" : "later"} ${here ? "here" : ""}`}
            >
              <span className="number" aria-hidden="true">
                {done && !open ? <Icon name="check" size={18} /> : index + 1}
              </span>
              <h3>{title}</h3>
              <span className="actions">
                {status ? <span className="quiet">{status}</span> : <span className="sr">{t.status.done}</span>}
                {done && onEdit && !here ? (
                  <button type="button" className="link" onClick={() => onEdit(index)}>
                    {t.edit}{" "}
                    <span className="sr">: {title}</span>
                  </button>
                ) : null}
              </span>
              {done ? (
                <div className="body">
                  {sayings(question, answers).map((saying, place) =>
                    saying.open ? (
                      <p key={place}>
                        <mark>{saying.text}</mark>
                      </p>
                    ) : (
                      <p key={place} className="said">
                        {fresh === question.id ? <Words text={saying.text} /> : saying.text}
                      </p>
                    )
                  )}
                  <Bars figures={bars(question, answers)} />
                  {source ? <p className="quiet">{t.reuse.from(source)}.</p> : null}
                  <Doubts remarks={remarks.filter((remark) => question.subjects.includes(remark.question_id))} />
                </div>
              ) : null}
            </section>
          );
        })}
      </div>
    </>
  );
}

function Words({ text }: { text: string }) {
  const words = text.split(/(?<=\s)/);
  const pause = Math.min(40, 600 / words.length);
  return (
    <>
      {words.map((word, index) => (
        <span key={index} className="word" style={{ animationDelay: `${Math.round(index * pause)}ms` }}>
          {word}
        </span>
      ))}
    </>
  );
}

function Bars({ figures }: { figures: Figure[] }) {
  if (!figures.length) return null;
  const most = Math.max(...figures.map((figure) => figure.value));
  return (
    <dl className="bars">
      {figures.map((figure, index) => (
        <div key={index}>
          <dt>{figure.label}</dt>
          <dd>
            <i aria-hidden="true">
              <b style={{ width: `${(figure.value / most) * 100}%`, animationDelay: `${index * 60}ms` }} />
            </i>
            {formatNumber(figure.value)}
          </dd>
        </div>
      ))}
    </dl>
  );
}

export function Figures({ figures }: { figures: Figure[] }) {
  if (!figures.length) return null;
  return (
    <dl className="figures">
      {figures.map((figure) => (
        <div key={figure.label}>
          <dt>{figure.label}</dt>
          <dd>{formatNumber(figure.value)}</dd>
        </div>
      ))}
    </dl>
  );
}

function SheetDrawing() {
  return (
    <svg viewBox="0 0 150 130" aria-hidden="true">
      <path
        d="M8 104a67 67 0 01134 0"
        fill="none"
        stroke="var(--track)"
        strokeWidth="2.5"
        strokeDasharray="1 9"
        strokeLinecap="round"
      />
      <rect x="42" y="30" width="66" height="86" rx="9" fill="var(--hollow)" stroke="var(--edge)" strokeWidth="2" />
      <path d="M54 50h42M54 64h42M54 78h26" stroke="var(--track)" strokeWidth="6" strokeLinecap="round" />
      <g transform="rotate(40 100 84)">
        <rect x="95" y="44" width="11" height="44" rx="3" fill="var(--main)" />
        <path d="M95 88h11l-5.5 12z" fill="var(--sky)" />
      </g>
      <circle cx="24" cy="60" r="7" fill="var(--orbit)" />
      <circle cx="126" cy="60" r="4" fill="var(--sky)" />
    </svg>
  );
}
