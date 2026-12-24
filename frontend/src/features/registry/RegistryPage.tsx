import { useEffect, useState } from "react";
import { useAuth } from "../../auth/AuthContext";
import { Icon } from "../../design/Icon";
import { Blank, ButtonLink, DueTag, Failure, InHeader, Pages, SaveState, Skeleton } from "../../design/ui";
import { PageHead } from "../../design/Vera";
import { texts } from "../../texts";
import type { Dossier, DossierList, Stage } from "../../types/api";
import { DossierSheet } from "./DossierSheet";
import { PAGE_SIZE, useRegistry } from "./useRegistry";
import { chartStages } from "./stages";
import "./registry.css";

const t = texts.registry;

export function RegistryPage() {
  const { user_id, permissions } = useAuth();
  const registry = useRegistry(user_id);
  const { filters, list, change } = registry;
  const [search, setSearch] = useState(filters.search);
  const [notice, setNotice] = useState("");
  const [opened, setOpened] = useState<Dossier | null>(null);
  const canBuy = permissions.includes("assistant.use");

  useEffect(() => setSearch(filters.search), [filters.search]);
  useEffect(() => {
    if (search === filters.search) return;
    const timer = setTimeout(() => change({ search }, { replace: true }), 300);
    return () => clearTimeout(timer);
  }, [search, filters.search, change]);
  useEffect(() => setNotice(""), [filters]);

  async function download() {
    setNotice(t.exporting);
    try {
      const file = await registry.download();
      const link = document.createElement("a");
      link.href = URL.createObjectURL(file);
      link.download = "appels-offres.csv";
      link.click();
      setTimeout(() => URL.revokeObjectURL(link.href), 1000);
      setNotice(t.exported(list?.pagination.total ?? 0));
    } catch {
      setNotice(t.exportFailed);
    }
  }

  const pages = Math.max(1, Math.ceil((list?.pagination.total ?? 0) / PAGE_SIZE));
  const inChart = list ? stageCount(list, "") : 0;
  const empty = Boolean(list && !list.total_dossiers);
  return (
    <div className="v page registry">
      <PageHead
        title={t.title}
        mood={registry.loading && !registry.error ? "think" : "rest"}
        sentence={registry.error ? t.unreachable : list ? situation(list, registry) : t.gathering}
      >
        {canBuy ? (
          <ButtonLink to="/assistant">{empty ? t.writeFirst : t.write}</ButtonLink>
        ) : permissions.includes("validation.decide") ? (
          <ButtonLink to="/approvals">{t.decide}</ButtonLink>
        ) : null}
      </PageHead>
      {registry.kept ? (
        <InHeader>
          <SaveState phase="saved" text={t.viewSaved} />
        </InHeader>
      ) : null}
      <div role="group" aria-label={t.byStage} className="stages">
        {["" as const, ...chartStages].map((stage) => (
          <button key={stage} type="button" aria-pressed={filters.stage === stage} onClick={() => change({ stage })}>
            <span>
              {stage ? texts.stages[stage] : t.all} <strong>{list ? stageCount(list, stage) : "–"}</strong>
            </span>
            <span className="track" aria-hidden="true">
              <i style={{ "--part": list && inChart ? stageCount(list, stage) / inChart : 0 } as React.CSSProperties} />
            </span>
          </button>
        ))}
      </div>

      <section className="sheet" tabIndex={0} aria-label={t.list}>
        <div className="filters">
          <label className="field">
            {t.search}
            <input type="search" value={search} placeholder={t.searchHint} onChange={(event) => setSearch(event.target.value)} />
          </label>
          <label className="field">
            {t.owner}
            <select value={filters.owner} onChange={(event) => change({ owner: event.target.value })}>
              <option value="">{t.everyone}</option>
              <option value="me">{t.me}</option>
              {list?.owners
                .filter((owner) => owner.user_id !== user_id)
                .map((owner) => (
                  <option key={owner.user_id} value={owner.user_id}>
                    {owner.name}
                  </option>
                ))}
              <option value="none">{t.unknownOwner}</option>
            </select>
          </label>
          <label className="field">
            {t.due}
            <select value={filters.due} onChange={(event) => change({ due: event.target.value })}>
              {Object.entries(t.dueChoices).map(([value, label]) => (
                <option key={value} value={value}>
                  {label}
                </option>
              ))}
            </select>
          </label>
          <label className="field">
            {t.sort}
            <select value={filters.sort || "urgency"} onChange={(event) => change({ sort: event.target.value })}>
              {Object.entries(t.sorts).map(([value, label]) => (
                <option key={value} value={value}>
                  {label}
                </option>
              ))}
            </select>
          </label>
          <button type="button" className="chip" onClick={() => void download()} disabled={!list?.pagination.total}>
            <Icon name="download" size={18} />
            {t.export}
          </button>
        </div>
        <div className="summary">
          <p role="status">
            {notice || (list ? t.count(list.pagination.total, list.total_dossiers) : "")}
            {!notice && list?.stage_counts.cancelled ? `, ${t.cancelled(list.stage_counts.cancelled)}` : ""}
          </p>
          {registry.filtered && list?.dossiers.length ? (
            <button type="button" className="link" onClick={registry.clear}>
              {t.clear}
            </button>
          ) : null}
        </div>
        {registry.error ? (
          <Failure title={t.failed} message={`${registry.error} ${t.failedDetail}`} onRetry={registry.retry} />
        ) : !list ? (
          <Skeleton lines={7} />
        ) : list.dossiers.length ? (
          <DossierTable dossiers={list.dossiers} onOpen={setOpened} />
        ) : registry.filtered ? (
          <Blank
            title={t.noMatch}
            action={
              <button type="button" className="chip" onClick={registry.clear}>
                {t.clear}
              </button>
            }
          >
            {t.noMatchDetail}
          </Blank>
        ) : (
          <Blank title={t.empty}>{canBuy ? t.emptyBuyer : t.emptyDetail}</Blank>
        )}
        {registry.error ? null : (
          <Pages page={registry.page} pages={pages} onChange={(page) => change({ page: String(page) })} />
        )}
      </section>
      {opened ? <DossierSheet dossier={opened} onClose={() => setOpened(null)} /> : null}
    </div>
  );
}

function DossierTable({ dossiers, onOpen }: { dossiers: Dossier[]; onOpen: (dossier: Dossier) => void }) {
  const [, stage, offers, due, next] = t.columns;
  return (
    <table className="stack">
      <caption className="sr">{t.title}</caption>
      <thead>
        <tr>
          {t.columns.map((column) => (
            <th key={column} scope="col">
              {column}
            </th>
          ))}
        </tr>
      </thead>
      <tbody>
        {dossiers.map((dossier, index) => (
          // The button serves the keyboard; the whole line serves the mouse.
          <tr
            key={dossier.tender_reference}
            style={{ animationDelay: `${Math.min(index, 8) * 40}ms` }}
            onClick={(event) => {
              const button = event.currentTarget.querySelector("button");
              button?.focus();
              onOpen(dossier);
            }}
          >
            <td>
              <button type="button" className="opens" aria-haspopup="dialog">
                {dossier.title ?? t.untitled}
              </button>
              <small>
                {dossier.tender_reference}, {dossier.owner_name ?? t.unknownOwner}
              </small>
            </td>
            <td data-label={stage}>
              <span>
                {texts.stages[dossier.stage]}
                {dossier.needs_check ? `, ${t.check}` : ""}
                <StageSteps stage={dossier.stage} />
              </span>
            </td>
            <td data-label={offers}>{dossier.offer_count}</td>
            <td data-label={due}>
              <DueTag {...dossier} />
            </td>
            <td data-label={next}>{nextStep(dossier)}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

/** A small drawing beside the name of the stage. */
function StageSteps({ stage }: { stage: Stage }) {
  const reached = chartStages.indexOf(stage);
  if (reached < 0) return null;
  return (
    <span className="stage-steps" aria-hidden="true">
      {chartStages.map((name, index) => (
        <i key={name} className={index <= reached ? "on" : undefined} />
      ))}
    </span>
  );
}

function nextStep(dossier: Dossier): string {
  return (dossier.next_step && texts.steps[dossier.next_step]) || t.noAction;
}

function stageCount(list: DossierList, stage: Stage | ""): number {
  return stage ? list.stage_counts[stage] : chartStages.reduce((sum, name) => sum + list.stage_counts[name], 0);
}

/** One sentence about the list on screen, from what the server returned. */
function situation(list: DossierList, { filtered, filters, page }: ReturnType<typeof useRegistry>): string {
  const total = list.pagination.total;
  if (!total) return filtered ? t.nothingFound : t.beginning;
  const count = filtered ? t.matching(total) : t.inTeam(total);
  // The most urgent come first: only then does the first line speak for the list.
  if (page !== 1 || !["", "urgency"].includes(filters.sort)) return count;
  const [first] = list.dossiers;
  return `${count} ${first?.late ? t.watch(first.title ?? first.tender_reference) : t.noneLate}`;
}
