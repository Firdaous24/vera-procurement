import { useCallback, useEffect, useState } from "react";
import { evaApi } from "../../api/client";
import { Failure, Skeleton } from "../../design/ui";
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

  const broken = items?.filter((item) => item.state === "interrupted").length ?? 0;
  return (
    <div className="v page">
      <PageHead
        title={t.title}
        mood={!items && !error ? "think" : "rest"}
        sentence={error ? t.failed : !items ? texts.common.loading : broken ? t.broken(broken) : t.sentence}
      />
      <section className="sheet" aria-label={t.title}>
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
              </li>
            ))}
          </ul>
        )}
      </section>
    </div>
  );
}
