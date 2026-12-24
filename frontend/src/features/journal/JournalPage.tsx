import { useCallback, useEffect, useState, type FormEvent } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { ApiError, evaApi } from "../../api/client";
import { Blank, Button, Failure, Skeleton } from "../../design/ui";
import { PageHead } from "../../design/Vera";
import { texts } from "../../texts";
import type { Dossier } from "../../types/api";
import { errorText } from "../../utils/format";
import { actionHistory, type HistoryItem } from "./history";
import { Timeline } from "./Timeline";

const t = texts.journal;

/** What happened to a dossier. The address keeps the choice. */
export function JournalPage() {
  const [address, setAddress] = useSearchParams();
  const reference = address.get("dossier") ?? "";
  const [typed, setTyped] = useState(reference);
  const [dossiers, setDossiers] = useState<Dossier[]>([]);
  const [items, setItems] = useState<HistoryItem[] | null>(null);
  const [error, setError] = useState<unknown>(null);

  useEffect(() => {
    // Only suggestions: the reference can still be typed without them.
    evaApi
      .getDossiers({ sort: "updated", descending: true, limit: 100 })
      .then((list) => setDossiers(list.dossiers))
      .catch(() => undefined);
  }, []);

  const load = useCallback(async () => {
    setItems(null);
    setError(null);
    if (!reference) return;
    try {
      const { timelines } = await evaApi.getTenderAudit(reference);
      setItems(actionHistory(timelines.flatMap((timeline) => timeline.events)));
    } catch (reason) {
      // Without any action the server knows no journal: the dossier may still exist.
      if (reason instanceof ApiError && reason.status === 404 && (await exists(reference))) setItems([]);
      else setError(reason);
    }
  }, [reference]);
  useEffect(() => {
    setTyped(reference);
    void load();
  }, [load, reference]);

  function show(event: FormEvent) {
    event.preventDefault();
    const text = typed.trim();
    const known = dossiers.find((item) => item.title?.toLowerCase() === text.toLowerCase());
    setAddress(text ? { dossier: known?.tender_reference ?? text } : {});
  }

  const missing = error instanceof ApiError && error.status === 404;
  const sentence = error
    ? `${missing ? t.missing : t.failed}.`
    : !reference
      ? t.sentence
      : !items
        ? t.reading
        : items.length
          ? t.count(items.length)
          : `${t.empty}.`;
  return (
    <div className="v page">
      <PageHead title={t.title} mood={reference && !items && !error ? "think" : "rest"} sentence={sentence} />
      <section className="sheet" tabIndex={0} aria-label={t.title}>
        <form className="actions journal-choice" role="search" onSubmit={show}>
          <label className="field">
            {t.dossier}
            <input list="journal-dossiers" value={typed} placeholder={t.hint} onChange={(event) => setTyped(event.target.value)} />
          </label>
          <datalist id="journal-dossiers">
            {dossiers.map((item) => (
              <option key={item.tender_reference} value={item.tender_reference}>
                {item.title ?? texts.registry.untitled}
              </option>
            ))}
          </datalist>
          <Button small type="submit">
            {t.show}
          </Button>
          {items ? <Link to={`/admin/tenders/${encodeURIComponent(reference)}`}>{t.openDossier}</Link> : null}
        </form>
        {missing ? (
          <Blank alert drawing={false} title={t.missing}>
            {t.missingDetail}
          </Blank>
        ) : error ? (
          <Failure title={t.failed} message={errorText(error)} onRetry={() => void load()} />
        ) : !reference ? (
          <Blank title={t.start}>{t.startDetail}</Blank>
        ) : !items ? (
          <Skeleton />
        ) : items.length ? (
          <Timeline items={items} />
        ) : (
          <Blank title={t.empty}>{t.emptyDetail}</Blank>
        )}
      </section>
    </div>
  );
}

async function exists(reference: string): Promise<boolean> {
  try {
    const { dossiers } = await evaApi.getDossiers({ search: reference, limit: 20 });
    return dossiers.some((item) => item.tender_reference === reference);
  } catch {
    return false;
  }
}
