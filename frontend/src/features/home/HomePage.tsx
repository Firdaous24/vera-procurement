import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";
import { Link } from "react-router-dom";
import { evaApi } from "../../api/client";
import { useAuth } from "../../auth/AuthContext";
import { usePageTitle } from "../../design/headerSlot";
import { Icon } from "../../design/Icon";
import { Blank, Button, ButtonLink, DueTag, Skeleton } from "../../design/ui";
import { VeraSays } from "../../design/Vera";
import { texts } from "../../texts";
import type { Home, HomeTask } from "../../types/api";
import { errorText, formatMoney } from "../../utils/format";
import { ConnectionLines } from "../connections/ConnectionLines";
import { chartStages } from "../registry/stages";
import { dossierPath, taskView } from "./taskView";
import "./home.css";

const t = texts.home;
/** An awarded file is no longer in progress. */
const openStages = chartStages.slice(0, 4);

/** What to do now on the left, the day on the right. The server chooses both. */
export function HomePage() {
  const { display_name, permissions, roles } = useAuth();
  const [home, setHome] = useState<Home | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [chosen, setChosen] = useState<string | null>(null);
  const title = useRef<HTMLHeadingElement>(null);
  const canBuy = permissions.includes("assistant.use");
  const isAdmin = roles.includes("admin");
  usePageTitle(t.title);

  const load = useCallback(async () => {
    setError(null);
    try {
      setHome(await evaApi.getHome());
    } catch (reason) {
      setError(errorText(reason));
    }
  }, []);
  useEffect(() => void load(), [load]);

  const tasks = home?.tasks ?? [];
  const task = tasks.find((item) => item.id === chosen) ?? tasks[0];
  const done = home?.done_today ?? [];
  const first = Boolean(home && canBuy && !tasks.length && !done.length && isEmpty(home));
  const delay = home ? delayOf(home, canBuy) : null;
  const name = display_name.split(" ")[0];
  const dots = home && done.length + tasks.length ? [...done.map(() => true), ...tasks.map(() => false)] : [false, false, false];

  return (
    <div className="v split home">
      <section className="talk" aria-label={t.now}>
        <h1 className="sr">{t.title}</h1>
        <VeraSays mood={home || error ? "rest" : "think"} dots={dots}>
          {error
            ? t.greeting(name, t.unreachable)
            : !home
              ? t.greeting(name, t.gathering)
              : chosen
                ? t.chosen
                : t.greeting(name, first ? t.discover : home.unavailable.length ? t.incomplete : situation(home, permissions))}
        </VeraSays>
        {home?.unavailable.length ? (
          <div className="notice wrong" role="status">
            <Icon name="alert" />
            <p>{t.partial}</p>
          </div>
        ) : null}
        {error ? (
          <Now title={t.failed} detail={`${error} ${t.failedDetail}`} alert>
            <Button onClick={() => void load()}>{texts.common.retry}</Button>
          </Now>
        ) : !home ? (
          <Skeleton lines={3} />
        ) : task ? (
          <TaskNow key={task.id} task={task} next={tasks.find((item) => item !== task)} heading={title} />
        ) : home.unavailable.length ? (
          <Now title={texts.common.unavailable} detail={t.failedDetail}>
            <Button onClick={() => void load()}>{texts.common.retry}</Button>
          </Now>
        ) : first ? (
          <Now title={t.first} detail={t.firstDetail}>
            <ButtonLink to="/assistant">{t.startWithVera}</ButtonLink>
          </Now>
        ) : delay ? (
          <Now title={t.nothingForYou} detail={delay.mine ? t.lateMineDetail : t.lateTeamDetail}>
            <ButtonLink to={`/admin/tenders?due=late${delay.mine ? "&owner=me" : ""}`}>{t.seeLate}</ButtonLink>
          </Now>
        ) : (
          <Now
            title={t.nothing}
            detail={canBuy ? t.nothingBuyer : permissions.includes("validation.decide") ? t.nothingValidator : t.nothingAdmin}
          >
            {canBuy ? (
              <ButtonLink to="/assistant">{t.startDocument}</ButtonLink>
            ) : (
              <ButtonLink to="/admin/tenders">{t.seeTenders}</ButtonLink>
            )}
          </Now>
        )}
        {home && !first ? (
          <div className="stats">
            {roles.some((role) => role !== "admin") ? <Stages home={home} canBuy={canBuy} /> : <Connections home={home} />}
          </div>
        ) : null}
      </section>

      <section className="sheet" tabIndex={0} aria-label={canBuy || !isAdmin ? t.day : t.toFix}>
        {error ? (
          <Blank title={t.dayWaiting}>{t.dayWaitingDetail}</Blank>
        ) : !home ? (
          <Skeleton />
        ) : (
          <Day
            home={home}
            title={canBuy || !isAdmin ? t.day : t.toFix}
            current={task}
            onChoose={(id) => {
              setChosen(id);
              // The button pressed disappears: the focus follows the task.
              window.requestAnimationFrame(() => title.current?.focus({ preventScroll: window.innerWidth > 900 }));
            }}
          >
            {first ? <Journey /> : null}
          </Day>
        )}
      </section>
    </div>
  );
}

function isEmpty(home: Home): boolean {
  return home.stages !== null && chartStages.every((stage) => home.stages!.mine[stage] === 0) && !home.unavailable.length;
}

/** What is late although this person has no task: their own files first, then the team's. */
function delayOf(home: Home, canBuy: boolean): { count: number; mine: boolean } | null {
  if (canBuy && home.late?.mine) return { count: home.late.mine, mine: true };
  return home.late?.team ? { count: home.late.team, mine: false } : null;
}

/** One sentence that says how the day looks. */
function situation(home: Home, permissions: string[]): string {
  const count = home.task_total;
  if (!count) {
    const delay = delayOf(home, permissions.includes("assistant.use"));
    if (delay) return (delay.mine ? t.lateMine : t.lateTeam)(delay.count);
    return home.done_today?.length ? t.upToDate : t.calm;
  }
  const only = permissions.includes("assistant.use")
    ? t.waitingDossiers
    : permissions.includes("validation.decide") && home.tasks.every((task) => task.validation_id)
      ? t.waitingDecisions
      : t.waitingPoints;
  return `${only(count)}${home.tasks[0].late ? ` ${t.firstIsLate}` : ""}`;
}

function TaskNow({
  task,
  next,
  heading
}: {
  task: HomeTask;
  next?: HomeTask;
  heading: React.RefObject<HTMLHeadingElement>;
}) {
  const view = taskView(task);
  return (
    <Now
      heading={heading}
      title={view.title}
      detail={
        <>
          <strong>{view.subject}.</strong> {view.reason}
          {task.given_to ? ` ${texts.task.givenTo(task.given_to)}` : null}
        </>
      }
      tag={task.due_at ? <DueTag {...task} /> : null}
      next={next ? `${taskView(next).title}, ${taskView(next).subject}` : t.nothingAfter}
    >
      <ButtonLink to={view.path}>{view.button}</ButtonLink>
    </Now>
  );
}

function Now({
  title,
  detail,
  tag,
  next,
  alert = false,
  heading,
  children
}: {
  title: string;
  detail: ReactNode;
  tag?: ReactNode;
  next?: string;
  alert?: boolean;
  heading?: React.RefObject<HTMLHeadingElement>;
  children: ReactNode;
}) {
  return (
    <div className="now cascade" role={alert ? "alert" : undefined}>
      <p className="kicker">{t.now}</p>
      <h2 className="big" ref={heading} tabIndex={-1}>
        {title}
      </h2>
      <p className="lead">{detail}</p>
      {tag ? <div>{tag}</div> : null}
      <div className="forward">
        {children}
        {next ? (
          <span className="next">
            {t.next}
            <strong>{next}</strong>
          </span>
        ) : null}
      </div>
    </div>
  );
}

/** How many files stand at each stage. Each bar opens the registry on that stage. */
function Stages({ home, canBuy }: { home: Home; canBuy: boolean }) {
  const [share, setShare] = useState<"mine" | "team">(canBuy ? "mine" : "team");
  const counts = home.stages?.[share];
  const most = counts ? Math.max(1, ...chartStages.map((stage) => counts[stage])) : 1;
  return (
    <section className="panel" aria-labelledby="home-stages">
      <header>
        <h2 className="title" id="home-stages">
          {t.stages}
        </h2>
        {canBuy ? (
          <div className="switch" role="group" aria-label={t.shown}>
            {(["mine", "team"] as const).map((name) => (
              <button key={name} type="button" aria-pressed={share === name} onClick={() => setShare(name)}>
                {t[name]}
              </button>
            ))}
          </div>
        ) : null}
      </header>
      {counts ? (
        <ul className="stage-bars">
          {chartStages.map((stage, index) => (
            <li key={stage}>
              <Link to={`/admin/tenders?stage=${stage}${share === "mine" ? "&owner=me" : ""}`}>
                <span>{texts.stages[stage]}</span>
                <i aria-hidden="true">
                  <b style={{ width: `${(counts[stage] / most) * 100}%`, animationDelay: `${index * 60}ms` }} />
                </i>
                <strong>{counts[stage]}</strong>
              </Link>
            </li>
          ))}
        </ul>
      ) : (
        <p className="quiet">{texts.common.unavailable}</p>
      )}
    </section>
  );
}

function Connections({ home }: { home: Home }) {
  return (
    <section className="panel" aria-labelledby="home-connections">
      <header>
        <h2 className="title" id="home-connections">
          {t.connections}
        </h2>
        <Link to="/admin/connections">{t.seeConnections}</Link>
      </header>
      {home.connections ? <ConnectionLines connections={home.connections} /> : <p className="quiet">{texts.common.unavailable}</p>}
    </section>
  );
}

function Day({
  home,
  title,
  current,
  onChoose,
  children
}: {
  home: Home;
  title: string;
  current?: HomeTask;
  onChoose: (id: string) => void;
  children: ReactNode;
}) {
  const { permissions, roles } = useAuth();
  const canBuy = permissions.includes("assistant.use");
  const done = home.done_today;
  const total = (done?.length ?? 0) + home.task_total;
  const upcoming = home.upcoming?.[canBuy ? "mine" : "team"];
  const isAdmin = roles.includes("admin");
  return (
    <>
      <header className="sheet-head">
        <div>
          <h2>{title}</h2>
          {total ? <span>{done ? t.progress(done.length, total) : texts.common.unavailable}</span> : null}
        </div>
        <dl className="figures">
          {figures(home, permissions, isAdmin).map(([label, value]) => (
            <div key={label}>
              <dt>{label}</dt>
              <dd>{value ?? <span className="missing">{texts.common.unavailable}</span>}</dd>
            </div>
          ))}
        </dl>
        {total && done ? (
          <span className="track" aria-hidden="true">
            <i style={{ "--part": done.length / total } as React.CSSProperties} />
          </span>
        ) : null}
      </header>
      {children ??
        (total ? (
          <ol className="cascade">
            {home.tasks.map((task, index) => {
              const view = taskView(task);
              const here = task === current;
              return (
                <li key={task.id} className={here ? "row here" : "row"} aria-current={here || undefined}>
                  <span className="number" aria-hidden="true">
                    {index + 1}
                  </span>
                  <h3>{view.subject}</h3>
                  <span className="actions">
                    {task.due_at ? <DueTag {...task} /> : null}
                    {here ? null : (
                      <button type="button" className="link" onClick={() => onChoose(task.id)}>
                        {t.choose}{" "}
                        <span className="sr">: {`${view.title}, ${view.subject}`}</span>
                      </button>
                    )}
                  </span>
                  <p className="body quiet">
                    <span>
                      {view.title} {task.tender_reference ? <small>{task.tender_reference}</small> : null}
                      {task.given_to ? <> {texts.task.givenTo(task.given_to)}</> : null}
                    </span>
                  </p>
                </li>
              );
            })}
            {done
              ?.map((item) => (
                <li key={`${item.kind}-${item.id}`} className="row done">
                  <span className="number">
                    <Icon name="check" size={18} />
                  </span>
                  <h3>{item.title || item.tender_reference || texts.task.untitled}</h3>
                  <span className="tag good">{t.done[item.kind]}</span>
                </li>
              ))
              .reverse()}
          </ol>
        ) : (
          <Blank title={delayOf(home, canBuy) ? t.noTask : t.calmDay}>{isAdmin && !canBuy ? t.nothingAdmin : t.calmDayDetail}</Blank>
        ))}
      {home.task_total > home.tasks.length ? <p className="quiet">{t.more(home.task_total - home.tasks.length)}</p> : null}
      {children || (isAdmin && roles.length === 1) ? null : (
        <section aria-labelledby="home-upcoming">
          <h3 className="title" id="home-upcoming">
            {t.upcoming}
          </h3>
          {upcoming?.length ? (
            <ul className="lines">
              {upcoming.map((dossier) => (
                <li key={dossier.tender_reference}>
                  <Link to={dossierPath(dossier)}>{dossier.title ?? dossier.tender_reference}</Link>
                  <DueTag {...dossier} />
                </li>
              ))}
            </ul>
          ) : (
            <p className="quiet">{upcoming ? t.noUpcoming : texts.common.unavailable}</p>
          )}
        </section>
      )}
      {isAdmin && roles.length > 1 ? <Connections home={home} /> : null}
    </>
  );
}

/** At most four figures. A figure the server could not read is null, never zero. */
function figures(home: Home, permissions: string[], isAdmin: boolean): Array<[label: string, value: string | null]> {
  const list: Array<[string, string | null]> = [];
  const add = (label: string, value: number | null | undefined) => list.push([label, value == null ? null : formatMoney(value, null)]);
  const canBuy = permissions.includes("assistant.use");
  const canDecide = permissions.includes("validation.decide");
  if (canDecide) add(t.decisions, home.decisions?.count);
  if (canBuy) add(t.inProgress, home.stages && openStages.reduce((sum, stage) => sum + home.stages!.mine[stage], 0));
  if (canBuy || canDecide) add(canBuy ? t.late : t.lateInTeam, home.late?.[canBuy ? "mine" : "team"]);
  if (canDecide && home.decisions?.amount) add(t.toApprove(home.decisions.amount.currency), home.decisions.amount.total);
  if (isAdmin && list.length < 3) {
    if (!list.length) add(t.fixes, home.unavailable.length ? null : home.task_total);
    add(t.activeConnections, home.connections?.filter((item) => ["connected", "connected_manual"].includes(item.state)).length);
    add(t.accounts, home.accounts?.active);
  }
  return list.slice(0, 4);
}

/** What a new buyer can expect. */
function Journey() {
  return (
    <>
      <Blank title={t.dayStarts}>{t.dayStartsDetail}</Blank>
      <h3 className="title">{t.journeyTitle}</h3>
      <ol className="cascade">
        {t.journey.map((step, index) => (
          <li key={step} className="row later">
            <span className="number" aria-hidden="true">
              {index + 1}
            </span>
            <h3>{step}</h3>
          </li>
        ))}
      </ol>
    </>
  );
}
