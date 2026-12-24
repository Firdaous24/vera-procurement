import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { useAuth } from "../../auth/AuthContext";
import { EmptyState } from "../../components/EmptyState";
import { ErrorState } from "../../components/ErrorState";
import { LoadingState } from "../../components/LoadingState";
import { texts } from "../../texts";
import type { Dossier, Stage } from "../../types/api";
import { dueText } from "../../utils/format";
import { dossierPath } from "../home/taskView";
import { PAGE_SIZE, useRegistry } from "./useRegistry";

const t = texts.registry;
const chartStages: Stage[] = ["drafting", "offers_expected", "evaluation", "validation", "awarded"];

export function RegistryPage() {
  const registry = useRegistry();
  const { filters, list, change } = registry;
  const { user_id } = useAuth();
  const [search, setSearch] = useState(filters.search);
  const [notice, setNotice] = useState("");

  useEffect(() => setSearch(filters.search), [filters.search]);
  useEffect(() => {
    if (search === filters.search) return;
    const timer = setTimeout(() => change({ search }, { replace: true }), 300);
    return () => clearTimeout(timer);
  }, [search, filters.search, change]);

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
  return (
    <section className="registry" aria-labelledby="registry-title">
      <h1 id="registry-title">{t.title}</h1>
      <div role="group" aria-label={t.byStage} className="registry-stages">
        {["" as const, ...chartStages].map((stage) => (
          <button
            key={stage}
            type="button"
            aria-pressed={filters.stage === stage}
            onClick={() => change({ stage })}
          >
            {stage ? texts.stages[stage] : t.all}{" "}
            <strong>{list ? stageCount(list.stage_counts, stage) : "–"}</strong>
          </button>
        ))}
      </div>
      <div className="registry-filters">
        <label>
          {t.search}
          <input
            type="search"
            value={search}
            placeholder={t.searchHint}
            onChange={(event) => setSearch(event.target.value)}
          />
        </label>
        <label>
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
        <label>
          {t.due}
          <select value={filters.due} onChange={(event) => change({ due: event.target.value })}>
            {Object.entries(t.dueChoices).map(([value, label]) => (
              <option key={value} value={value}>
                {label}
              </option>
            ))}
          </select>
        </label>
        <label>
          {t.sort}
          <select value={filters.sort || "urgency"} onChange={(event) => change({ sort: event.target.value })}>
            {Object.entries(t.sorts).map(([value, label]) => (
              <option key={value} value={value}>
                {label}
              </option>
            ))}
          </select>
        </label>
        <button type="button" onClick={() => void download()} disabled={!list?.pagination.total}>
          {t.export}
        </button>
      </div>
      <p role="status">
        {notice || (list ? t.count(list.pagination.total, list.total_dossiers) : "")}
        {!notice && list?.stage_counts.cancelled ? `, ${t.cancelled(list.stage_counts.cancelled)}` : ""}
      </p>
      {registry.error ? (
        <>
          <ErrorState message={`${t.failed}. ${registry.error} ${t.failedDetail}`} />
          <button type="button" onClick={registry.retry}>
            {texts.common.retry}
          </button>
        </>
      ) : registry.loading && !list ? (
        <LoadingState label={texts.common.loading} />
      ) : list?.dossiers.length ? (
        <DossierTable dossiers={list.dossiers} />
      ) : registry.filtered ? (
        <>
          <EmptyState title={t.noMatch} message={t.noMatchDetail} />
          <button type="button" onClick={registry.clear}>
            {t.clear}
          </button>
        </>
      ) : (
        <EmptyState title={t.empty} message={t.emptyDetail} />
      )}
      {pages > 1 && !registry.error ? (
        <nav className="pages" aria-label={texts.common.page(registry.page, pages)}>
          <button
            type="button"
            disabled={registry.page <= 1}
            onClick={() => change({ page: String(registry.page - 1) })}
          >
            {texts.common.previous}
          </button>
          <span>{texts.common.page(registry.page, pages)}</span>
          <button
            type="button"
            disabled={registry.page >= pages}
            onClick={() => change({ page: String(registry.page + 1) })}
          >
            {texts.common.next}
          </button>
        </nav>
      ) : null}
    </section>
  );
}

function DossierTable({ dossiers }: { dossiers: Dossier[] }) {
  return (
    <div className="table-scroll">
      <table>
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
          {dossiers.map((dossier) => (
            <tr key={dossier.tender_reference}>
              <td>
                <Link to={dossierPath(dossier)}>{dossier.title ?? t.untitled}</Link>
                <small>
                  {dossier.tender_reference}, {dossier.owner_name ?? t.unknownOwner}
                </small>
              </td>
              <td>
                {texts.stages[dossier.stage]}
                {dossier.needs_check ? `, ${t.check}` : ""}
              </td>
              <td>{dossier.offer_count}</td>
              <td title={dossier.due_at ? texts.due.hint : undefined}>{dueText(dossier)}</td>
              <td>{dossier.next_step ? texts.steps[dossier.next_step] ?? t.noAction : t.noAction}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function stageCount(counts: Record<Stage, number>, stage: Stage | ""): number {
  return stage ? counts[stage] : chartStages.reduce((sum, name) => sum + counts[name], 0);
}
