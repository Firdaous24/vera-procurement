import { useEffect, useState, type FormEvent } from "react";
import { evaApi } from "../../api/client";
import { Button, Dialog } from "../../design/ui";
import { texts } from "../../texts";
import type { ApprovedDossier } from "../../types/api";
import { formatDay } from "../../utils/format";
import type { Question } from "./questions";

const t = texts.assistant.reuse;

/** The answers given to this question in approved dossiers. The buyer picks one, then confirms it. */
export function ReuseDialog({
  sessionId,
  question,
  onTake,
  onClose
}: {
  sessionId: string;
  question: Question;
  onTake: (dossier: ApprovedDossier) => void;
  onClose: () => void;
}) {
  const [search, setSearch] = useState("");
  const [asked, setAsked] = useState("");
  const [found, setFound] = useState<ApprovedDossier[] | null>(null);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    let current = true;
    setFound(null);
    setFailed(false);
    evaApi
      .getApprovedDossiers(sessionId, asked || undefined)
      .then((reply) => current && setFound(reply.dossiers))
      .catch(() => current && setFailed(true));
    return () => {
      current = false;
    };
  }, [sessionId, asked]);

  function submit(event: FormEvent) {
    event.preventDefault();
    setAsked(search.trim());
  }

  return (
    <Dialog title={t.title} onClose={onClose}>
      <p className="quiet">{t.detail}</p>
      <form className="approved-search" onSubmit={submit}>
        <label className="field">
          {t.search}
          <input type="search" maxLength={200} placeholder={t.searchHint} value={search} onChange={(event) => setSearch(event.target.value)} />
        </label>
        <Button type="submit" small icon={null}>
          {t.find}
        </Button>
      </form>
      <p role="status">{failed ? t.failed : !found ? t.searching : found.length ? "" : asked ? t.noMatch : t.none}</p>
      <ul className="approved">
        {(found ?? []).map((dossier) => {
          const lines = question.subjects.map((subject) => dossier.answers[subject]?.value.trim()).filter(Boolean);
          return (
            <li key={dossier.session_id}>
              <strong>
                {dossier.title || texts.assistant.untitled} <span className="quiet">{dossier.tender_reference}</span>
              </strong>
              <span className="quiet">
                {t.approved(dossier.approved_by_name, dossier.approved_at && formatDay(dossier.approved_at))}{" "}
                {dossier.shared_words.length ? t.shared(dossier.shared_words.join(", ")) : null}
              </span>
              {lines.length ? (
                <>
                  <blockquote>{lines.join("\n")}</blockquote>
                  <button type="button" className="chip" onClick={() => onTake(dossier)}>
                    {t.take}{" "}
                    <span className="sr">: {dossier.tender_reference}</span>
                  </button>
                </>
              ) : (
                <span className="quiet">{t.noAnswer}</span>
              )}
            </li>
          );
        })}
      </ul>
    </Dialog>
  );
}
