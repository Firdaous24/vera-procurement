import { Icon } from "../../design/Icon";
import { InHeader, SaveState } from "../../design/ui";
import { texts } from "../../texts";
import type { ProcurementSync, SyncSnapshot } from "./procurementSync";
import { questions } from "./questions";

const t = texts.assistant;

/** Say truthfully whether the answers are on the server, and what to do if not. */
export function SaveNotice({ status, sync }: { status: SyncSnapshot; sync: ProcurementSync }) {
  const failed = ["error", "conflict", "local"].includes(status.phase);
  const waiting = Object.entries(status.pending);
  return (
    <>
      {status.phase === "idle" ? null : (
        <InHeader>
          <SaveState
            phase={failed ? "failed" : status.phase === "saving" ? "saving" : "saved"}
            onRetry={status.phase === "error" ? () => void sync.retry() : undefined}
          />
        </InHeader>
      )}
      {failed ? (
        <div className="notice wrong" role="alert">
          <Icon name="alert" />
          <div>
            {status.phase === "error" ? (
              <p>
                {status.message} {t.kept}
              </p>
            ) : status.phase === "local" ? (
              <>
                <p>{t.local}</p>
                <button type="button" className="chip" onClick={() => sync.sendLocalDraft()}>
                  {t.sendLocal}
                </button>
              </>
            ) : (
              <>
                <p>{t.conflict.title}</p>
                <p>{t.conflict.yours}</p>
                <ul>
                  {waiting.map(([subject, answer]) => (
                    <li key={subject}>
                      <strong>{subjectTitle(subject)} : </strong>
                      {answer.skipped ? t.passed : answer.value}
                    </li>
                  ))}
                </ul>
                <div className="actions">
                  <button type="button" className="chip" onClick={() => sync.keepLocalAnswers()}>
                    {t.conflict.mine}
                  </button>
                  <button type="button" className="chip" onClick={() => sync.loadServerVersion()}>
                    {t.conflict.server}
                  </button>
                </div>
              </>
            )}
          </div>
        </div>
      ) : null}
    </>
  );
}

function subjectTitle(subject: string): string {
  const question = questions.find((item) => item.subjects.some((id) => subject.startsWith(id)));
  return question ? t.questions[question.id][0] : t.write.note;
}
