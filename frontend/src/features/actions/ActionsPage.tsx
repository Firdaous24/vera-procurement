import { useEffect, useMemo, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { evaApi } from "../../api/client";
import { Blank, DueTag, Failure, Pages, Skeleton } from "../../design/ui";
import { PageHead } from "../../design/Vera";
import { texts } from "../../texts";
import type { ActionItem, ActionList } from "../../types/api";
import { errorText, formatDay } from "../../utils/format";
import { actionName } from "../journal/history";
import { assigneeOf } from "./assignee";
import "../registry/registry.css";
import "./actions.css";

const t = texts.actions;
const PAGE_SIZE = 20;
/** Names in the address, with the value used when nothing is chosen. */
const defaults = { portee: "mine", recherche: "", etat: "todo", priorite: "", delai: "" };
type Filter = keyof typeof defaults;

/** The actions of the person or of the team, seen as tasks or as due dates. */
export function ActionsPage() {
  const [address, setAddress] = useSearchParams();
  const query = address.toString();
  const view = address.get("vue") === "echeances" ? "echeances" : "actions";
  const page = Math.max(1, Number(address.get("page")) || 1);
  const filters = useMemo(() => {
    const read = new URLSearchParams(query);
    return Object.fromEntries(
      Object.entries(defaults).map(([name, value]) => [name, read.get(name) ?? value])
    ) as Record<Filter, string>;
  }, [query]);
  const [list, setList] = useState<ActionList | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [attempt, setAttempt] = useState(0);
  const [search, setSearch] = useState(filters.recherche);

  useEffect(() => {
    let current = true;
    evaApi
      .getActions({
        scope: filters.portee,
        view: filters.etat,
        search: filters.recherche,
        priority: filters.priorite,
        due: filters.delai,
        limit: PAGE_SIZE,
        offset: (page - 1) * PAGE_SIZE
      })
      .then((result) => {
        if (!current) return;
        setList(result);
        setError(null);
      })
      .catch((reason: unknown) => {
        if (current) setError(errorText(reason));
      });
    return () => {
      current = false;
    };
  }, [filters, page, attempt]);

  function change(changes: Partial<Record<Filter | "vue" | "page", string>>, replace = false) {
    setAddress(
      (before) => {
        const next = new URLSearchParams(before);
        next.delete("page");
        for (const [name, value] of Object.entries(changes)) {
          if (!value || value === defaults[name as Filter]) next.delete(name);
          else next.set(name, value);
        }
        return next;
      },
      { replace }
    );
  }

  useEffect(() => setSearch(filters.recherche), [filters.recherche]);
  useEffect(() => {
    if (search === filters.recherche) return;
    const timer = setTimeout(() => change({ recherche: search }, true), 300);
    return () => clearTimeout(timer);
    // `change` only writes the address.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [search, filters.recherche]);

  const filtered = Boolean(filters.recherche || filters.priorite || filters.delai || filters.etat !== "todo");
  const clear = () => change({ recherche: "", priorite: "", delai: "", etat: "" });
  const mine = filters.portee !== "team";
  const sentence = error
    ? t.unreachable
    : !list
      ? t.gathering
      : list.todo_count
        ? t.waiting(list.todo_count, list.late_count)
        : mine
          ? t.nothingMine
          : t.nothingTeam;
  const pages = Math.max(1, Math.ceil((list?.pagination.total ?? 0) / PAGE_SIZE));
  return (
    <div className="v page registry actions-list">
      <PageHead title={t.title} mood={!list && !error ? "think" : "rest"} sentence={sentence}>
        <Choice
          label={t.scopeLabel}
          options={t.scopes}
          value={mine ? "mine" : "team"}
          onChange={(portee) => change({ portee })}
        />
      </PageHead>
      <section className="sheet" tabIndex={0} aria-label={t.list}>
        <div className="filters">
          <label className="field">
            {t.search}
            <input type="search" value={search} placeholder={t.searchHint} onChange={(event) => setSearch(event.target.value)} />
          </label>
          <Select label={t.state} options={t.stateChoices} value={filters.etat} onChange={(etat) => change({ etat })} />
          <Select
            label={t.priority}
            options={{ "": t.everyPriority, ...t.priorities }}
            value={filters.priorite}
            onChange={(priorite) => change({ priorite })}
          />
          <Select label={t.due} options={t.dueChoices} value={filters.delai} onChange={(delai) => change({ delai })} />
        </div>
        <div className="summary">
          <Choice label={t.viewsLabel} options={t.views} value={view} onChange={(vue) => change({ vue: vue === "actions" ? "" : vue })} />
          <p role="status">{list ? t.count(list.pagination.total) : ""}</p>
          {filtered && list?.actions.length ? (
            <button type="button" className="link" onClick={clear}>
              {t.clear}
            </button>
          ) : null}
        </div>
        {error ? (
          <Failure title={t.failed} message={`${error} ${t.failedDetail}`} onRetry={() => setAttempt((value) => value + 1)} />
        ) : !list ? (
          <Skeleton />
        ) : list.actions.length ? (
          <ActionTable actions={list.actions} dates={view === "echeances"} from={query} />
        ) : filtered ? (
          <Blank
            title={t.noMatch}
            action={
              <button type="button" className="chip" onClick={clear}>
                {t.clear}
              </button>
            }
          >
            {t.noMatchDetail}
          </Blank>
        ) : (
          <Blank
            title={t.empty}
            action={
              mine ? (
                <button type="button" className="chip" onClick={() => change({ portee: "team" })}>
                  {t.seeTeam}
                </button>
              ) : undefined
            }
          >
            {t.emptyDetail}
          </Blank>
        )}
        {error ? null : <Pages page={page} pages={pages} onChange={(next) => change({ page: String(next) })} />}
      </section>
    </div>
  );
}

function ActionTable({ actions, dates, from }: { actions: ActionItem[]; dates: boolean; from: string }) {
  const columns = dates ? t.dueColumns : t.columns;
  return (
    <table className="stack">
      <caption className="sr">{t.title}</caption>
      <thead>
        <tr>
          {columns.map((column) => (
            <th key={column} scope="col">
              {column}
            </th>
          ))}
        </tr>
      </thead>
      <tbody>
        {actions.map((action) => (
          <tr key={action.action_id} onClick={(event) => event.currentTarget.querySelector("a")?.click()}>
            <td>
              <Link
                className="opens"
                to={`/admin/actions/${encodeURIComponent(action.action_id)}`}
                state={{ from }}
                onClick={(event) => event.stopPropagation()}
              >
                {actionName(action.action_id)}
              </Link>
              <small>
                {action.title ?? texts.registry.untitled}, {action.tender_reference}
              </small>
            </td>
            {dates ? <Dates action={action} columns={columns} /> : <Task action={action} columns={columns} />}
          </tr>
        ))}
      </tbody>
    </table>
  );
}

type Cells = { action: ActionItem; columns: string[] };

function Task({ action, columns: [, state, priority, assignee, due] }: Cells) {
  return (
    <>
      <td data-label={state}>{t.states[action.state]}</td>
      <td data-label={priority}>{t.priorities[action.priority]}</td>
      <td data-label={assignee}>{assigneeOf(action)}</td>
      <td data-label={due}>
        <DueTag {...action} done={!action.open} />
      </td>
    </>
  );
}

function Dates({ action, columns: [, planned, delay, reminders, closed] }: Cells) {
  return (
    <>
      <td data-label={planned}>{action.due_at ? formatDay(action.due_at) : texts.due.none}</td>
      <td data-label={delay}>
        <DueTag {...action} done={!action.open} />
      </td>
      <td data-label={reminders}>{action.escalation_level}</td>
      <td data-label={closed}>
        {action.completed_at ? formatDay(action.completed_at) : <span className="quiet">{t.states[action.state]}</span>}
      </td>
    </>
  );
}

function Choice<Value extends string>({
  label,
  options,
  value,
  onChange
}: {
  label: string;
  options: Record<Value, string>;
  value: Value;
  onChange: (value: Value) => void;
}) {
  return (
    <div className="switch" role="group" aria-label={label}>
      {(Object.keys(options) as Value[]).map((option) => (
        <button key={option} type="button" aria-pressed={option === value} onClick={() => onChange(option)}>
          {options[option]}
        </button>
      ))}
    </div>
  );
}

function Select({
  label,
  options,
  value,
  onChange
}: {
  label: string;
  options: Record<string, string>;
  value: string;
  onChange: (value: string) => void;
}) {
  return (
    <label className="field">
      {label}
      <select value={value} onChange={(event) => onChange(event.target.value)}>
        {Object.entries(options).map(([key, text]) => (
          <option key={key} value={key}>
            {text}
          </option>
        ))}
      </select>
    </label>
  );
}
