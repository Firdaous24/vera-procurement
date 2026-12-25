import { Icon } from "../../design/Icon";
import { texts } from "../../texts";
import type { RequirementRemark } from "../../types/api";
import { questions } from "./questions";
import { useRequirementRemarks } from "./useRequirementRemarks";

const t = texts.assistant.doubts;

function adviceOf(remark: RequirementRemark): string {
  if (remark.code === "vague_words") return t.vague(remark.terms.join(", "));
  return t.advice[remark.code] ?? t.unknown;
}

function sectionOf(remark: RequirementRemark): string {
  const question = questions.find((item) => item.subjects.includes(remark.question_id));
  return question ? texts.assistant.questions[question.id][0] : "";
}

/** The remarks of one section, with the words that caused them. */
export function Doubts({ remarks, named = false }: { remarks: RequirementRemark[]; named?: boolean }) {
  if (!remarks.length) return null;
  return (
    <ul className="doubts" tabIndex={-1}>
      {remarks.map((remark, index) => (
        <li key={index}>
          <Icon name="alert" size={18} />
          <span>
            {named ? <strong>{sectionOf(remark)}. </strong> : null}
            {adviceOf(remark)}
            {remark.quote && (named || remark.kind !== "missing") ? (
              <q className="quiet">{t.quoted(remark.quote, remark.other_quote)}</q>
            ) : null}
          </span>
        </li>
      ))}
    </ul>
  );
}

/** What the validator should look at before deciding on the document. */
export function DoubtList({ sessionId }: { sessionId: string }) {
  // The document itself is on the screen: these hints are only a help, a failure stays silent.
  const remarks = useRequirementRemarks({ session_id: sessionId, revision_number: 0 }) ?? [];
  if (!remarks.length) return null;
  return (
    <section className="doubt-list" aria-label={t.title}>
      <h3 className="title">{t.title}</h3>
      <p className="quiet">{t.titleDetail}</p>
      <Doubts remarks={remarks} named />
    </section>
  );
}
