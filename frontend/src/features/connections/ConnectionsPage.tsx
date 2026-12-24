import { useCallback, useEffect, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { evaApi } from "../../api/client";
import { showMessage } from "../../design/toastStore";
import { Button, Failure, Skeleton } from "../../design/ui";
import { PageHead } from "../../design/Vera";
import { texts } from "../../texts";
import type { ConnectionState } from "../../types/api";
import { errorText, formatMoment } from "../../utils/format";
import { ConnectionTag } from "./ConnectionLines";

const t = texts.connections;

export function ConnectionsPage() {
  const [items, setItems] = useState<ConnectionState[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    setError(null);
    try {
      setItems((await evaApi.getConnections()).connections);
    } catch (reason) {
      setError(errorText(reason));
    }
  }, []);
  useEffect(() => void load(), [load]);

  // Google sends the browser back here with the result in the address.
  const back = useSearchParams()[0].get("gmail") ?? "";
  const answer = t.returns[back];
  const broken = items?.filter((item) => item.state === "interrupted").length ?? 0;
  return (
    <div className="v page">
      <PageHead
        title={t.title}
        mood={!items && !error ? "think" : back === "connected" ? "smile" : "rest"}
        sentence={error ? t.failed : !items ? texts.common.loading : broken ? t.broken(broken) : t.sentence}
      />
      <section className="sheet" aria-label={t.title}>
        {answer ? (
          <p className={back === "connected" ? "notice" : "notice wrong"} role="status">
            {answer}
          </p>
        ) : null}
        {error ? (
          <Failure title={t.failed} message={error} onRetry={() => void load()} />
        ) : !items ? (
          <Skeleton />
        ) : (
          <ul className="services">
            {items.map((item) => (
              <li key={item.service} className="panel">
                <h2 className="title">{t.services[item.service]}</h2>
                <ConnectionTag state={item.state} />
                <p>{t.purposes[item.service]}</p>
                <p className="quiet">{t.explain[item.state]}</p>
                <dl className="facts">
                  {item.account ? (
                    <>
                      <dt>{t.account}</dt>
                      <dd>{item.account}</dd>
                    </>
                  ) : null}
                  <dt>{t.lastActivity}</dt>
                  <dd>{item.last_activity_at ? formatMoment(item.last_activity_at) : t.never}</dd>
                  {item.since ? (
                    <>
                      <dt>{t.since}</dt>
                      <dd>{formatMoment(item.since)}</dd>
                    </>
                  ) : null}
                  {item.missing.length ? (
                    <>
                      <dt>{t.missing}</dt>
                      <dd>{item.missing.join(", ")}</dd>
                    </>
                  ) : null}
                </dl>
                {item.service === "gmail" && item.state !== "not_configured" ? (
                  <GmailActions state={item.state} onFollowed={load} />
                ) : (
                  <p className="quiet">{t.onServer}</p>
                )}
              </li>
            ))}
          </ul>
        )}
      </section>
    </div>
  );
}

function GmailActions({ state, onFollowed }: { state: ConnectionState["state"]; onFollowed: () => Promise<void> }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function follow() {
    setBusy(true);
    setError("");
    try {
      await evaApi.followGmail();
      showMessage(t.followed);
      await onFollowed();
    } catch (reason) {
      setError(errorText(reason));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="actions">
      {state === "connected_manual" ? (
        <Button small busy={busy} onClick={() => void follow()}>
          {t.follow}
        </Button>
      ) : null}
      <a className={state === "not_connected" || state === "interrupted" ? "btn small" : "link"} href={evaApi.gmailConsentAddress}>
        {state === "not_connected" ? t.link : t.linkAgain}
      </a>
      {error ? (
        <p className="feedback wrong" role="alert">
          {error}
        </p>
      ) : null}
    </div>
  );
}
