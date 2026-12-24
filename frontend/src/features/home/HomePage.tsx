import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { evaApi } from "../../api/client";
import { useAuth } from "../../auth/AuthContext";
import { ErrorState } from "../../components/ErrorState";
import { LoadingState } from "../../components/LoadingState";
import { texts } from "../../texts";
import type { Home, Stage } from "../../types/api";
import { dueText, errorText, formatMoney } from "../../utils/format";
import { dossierPath, taskView } from "./taskView";

const t = texts.home;
const chartStages: Stage[] = ["drafting", "offers_expected", "evaluation", "validation", "awarded"];

export function HomePage() {
  const { roles, permissions } = useAuth();
  const [home, setHome] = useState<Home | null>(null);
  const [error, setError] = useState<string | null>(null);
  const canBuy = permissions.includes("assistant.use");
  const [share, setShare] = useState<"mine" | "team">(canBuy ? "mine" : "team");

  const load = useCallback(async () => {
    setError(null);
    try {
      setHome(await evaApi.getHome());
    } catch (reason) {
      setError(errorText(reason));
    }
  }, []);
  useEffect(() => void load(), [load]);

  if (error)
    return (
      <section>
        <h1>{t.failed}</h1>
        <ErrorState message={`${error} ${t.failedDetail}`} />
        <button type="button" onClick={() => void load()}>
          {texts.common.retry}
        </button>
      </section>
    );
  if (!home) return <LoadingState label={texts.common.loading} />;

  const [first, ...others] = home.tasks;
  const done = home.done_today;
  const counts = home.stages?.[share];
  const upcoming = home.upcoming?.[share];
  return (
    <section className="home" aria-labelledby="home-title">
      <h1 id="home-title">{t.title}</h1>
      {home.unavailable.length ? <p role="status">{t.partial}</p> : null}
      <section aria-labelledby="home-now">
        <h2 id="home-now">{t.now}</h2>
        {first ? (
          <>
            <p>
              <strong>{taskView(first).title}</strong> : {taskView(first).subject}
            </p>
            <p>{taskView(first).reason}</p>
            {first.due_at ? <p>{dueText(first)}</p> : null}
            <Link to={taskView(first).path}>{taskView(first).button}</Link>
          </>
        ) : home.unavailable.length ? (
          <p>{texts.common.unavailable}</p>
        ) : (
          <>
            <p>
              <strong>{t.nothing}</strong>
            </p>
            {canBuy ? <Link to="/assistant">{t.startDocument}</Link> : <Link to="/admin/tenders">{t.seeTenders}</Link>}
          </>
        )}
      </section>
      <section aria-labelledby="home-day">
        <h2 id="home-day">{t.day}</h2>
        <p>
          {done ? t.progress(done.length, done.length + home.task_total) : texts.common.unavailable}
        </p>
        <ol>
          {done?.map((item) => (
            <li key={`${item.kind}-${item.id}`}>
              {t.done[item.kind]} : {item.title || item.tender_reference}
            </li>
          ))}
          {others.map((task) => (
            <li key={task.id}>
              <Link to={taskView(task).path}>{taskView(task).title}</Link> : {taskView(task).subject}
              {task.due_at ? `, ${dueText(task)}` : ""}
            </li>
          ))}
        </ol>
        {home.task_total > home.tasks.length ? <p>{t.more(home.task_total - home.tasks.length)}</p> : null}
      </section>
      {home.decisions?.amount ? (
        <p>
          {t.toApprove(home.decisions.amount.currency)} : {formatMoney(home.decisions.amount.total, null)}
        </p>
      ) : null}
      <section aria-labelledby="home-stages">
        <h2 id="home-stages">{t.stages}</h2>
        {canBuy ? (
          <div role="group" aria-label={t.shown}>
            {(["mine", "team"] as const).map((name) => (
              <button key={name} type="button" aria-pressed={share === name} onClick={() => setShare(name)}>
                {t[name]}
              </button>
            ))}
          </div>
        ) : null}
        {counts ? (
          <ul>
            {chartStages.map((stage) => (
              <li key={stage}>
                <Link to={`/admin/tenders?stage=${stage}${share === "mine" ? "&owner=me" : ""}`}>
                  {texts.stages[stage]} : <strong>{counts[stage]}</strong>
                </Link>
              </li>
            ))}
          </ul>
        ) : (
          <p>{texts.common.unavailable}</p>
        )}
      </section>
      <section aria-labelledby="home-upcoming">
        <h2 id="home-upcoming">{t.upcoming}</h2>
        {upcoming?.length ? (
          <ul>
            {upcoming.map((dossier) => (
              <li key={dossier.tender_reference}>
                <Link to={dossierPath(dossier)}>{dossier.title ?? dossier.tender_reference}</Link>,{" "}
                {dueText(dossier)}
              </li>
            ))}
          </ul>
        ) : (
          <p>{upcoming ? t.noUpcoming : texts.common.unavailable}</p>
        )}
      </section>
      {roles.includes("admin") ? (
        <section aria-labelledby="home-connections">
          <h2 id="home-connections">{t.connections}</h2>
          {home.connections ? (
            <ul>
              {home.connections.map((item) => (
                <li key={item.service}>
                  {texts.connections.services[item.service]} : {texts.connections.states[item.state]}
                </li>
              ))}
            </ul>
          ) : (
            <p>{texts.common.unavailable}</p>
          )}
        </section>
      ) : null}
    </section>
  );
}
