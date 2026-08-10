import {
  AlertTriangle,
  ChevronUp,
  ClipboardList,
  Clock3,
  Download,
  Filter,
  Flag,
  MoreVertical,
  Search,
  ShieldCheck,
  UserRound,
  Users,
  X
} from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import type { ReactNode } from "react";
import { Link, useLocation } from "react-router-dom";
import { evaApi } from "../../api/client";
import { EmptyState } from "../../components/EmptyState";
import { ErrorState } from "../../components/ErrorState";
import { LoadingState } from "../../components/LoadingState";
import type { ManagedAction, ManagedActionsResponse } from "../../types/api";
import { formatDateTime, formatEscalationLevel, titleCase } from "../../utils/format";
import { useQueryFilters } from "../../utils/query";

export function ManagedActionsPage() {
  const { values, updateFilter, clearFilters } = useQueryFilters();
  const location = useLocation();
  const [actions, setActions] = useState<ManagedActionsResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    setLoading(true);
    const params = {
      tender_reference: values.tender_reference,
      priority: values.priority,
      state: values.state,
      assigned_to: values.assigned_to,
      assigned_role: values.assigned_role,
      limit: values.limit,
      offset: values.offset
    };
    evaApi
      .getManagedActions(params)
      .then((actionData) => {
        if (!active) return;
        setActions(actionData);
        setError(null);
      })
      .catch((err: Error) => {
        if (!active) return;
        setError(err.message);
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [
    values.tender_reference,
    values.priority,
    values.state,
    values.assigned_to,
    values.assigned_role,
    values.limit,
    values.offset
  ]);

  const metrics = useMemo(
    () => buildManagedActionMetrics(actions?.actions ?? [], actions?.pagination.total),
    [actions?.actions, actions?.pagination.total]
  );

  return (
    <section className="managed-actions-page" aria-labelledby="managed-actions-title">
      <ManagedActionsHeader />
      <div className="managed-metric-row" aria-label="Managed action metrics">
        {metrics.map((metric) => (
          <MetricCard key={metric.label} {...metric} />
        ))}
      </div>
      <ManagedActionsFilterBar values={values} updateFilter={updateFilter} clearFilters={clearFilters} />

      {loading ? <LoadingState label="Loading managed actions" /> : null}
      {error ? <ErrorState message={error} /> : null}
      {!loading && !error && actions?.actions.length === 0 ? (
        <EmptyState title="No managed actions" message="No managed tender actions match the active filters." />
      ) : null}
      {!loading && !error && actions && actions.actions.length > 0 ? (
        <ManagedActionsTable
          actions={actions.actions}
          pagination={actions.pagination}
          currentPath={`${location.pathname}${location.search}`}
          onPageChange={(offset) => updateFilter("offset", offset)}
        />
      ) : null}

      <ManagedActionsBottomBanner />
    </section>
  );
}

function ManagedActionsHeader() {
  return (
    <header className="managed-actions-header">
      <div>
        <h1 id="managed-actions-title">Managed Actions</h1>
        <p>Operational handling queue for tender actions requiring human attention.</p>
      </div>
      <button type="button" className="managed-export-button">
        <Download size={17} aria-hidden="true" />
        Export
      </button>
    </header>
  );
}

type MetricCardProps = {
  label: string;
  value: string | number;
  helper: string;
  tone: "green" | "blue" | "amber" | "red" | "purple";
  icon: ReactNode;
  accent?: boolean;
};

function MetricCard({ label, value, helper, tone, icon, accent = false }: MetricCardProps) {
  return (
    <article className={`managed-metric-card ${tone}${accent ? " accent" : ""}`}>
      <span className="managed-metric-icon" aria-hidden="true">
        {icon}
      </span>
      <div>
        <span>{label}</span>
        <strong>{value}</strong>
        <p>{helper}</p>
      </div>
    </article>
  );
}

type QueryFilterValues = Record<string, string | number | boolean | undefined>;

type ManagedActionsFilterBarProps = {
  values: QueryFilterValues;
  updateFilter: (name: string, value: string | number | boolean) => void;
  clearFilters: () => void;
};

function ManagedActionsFilterBar({ values, updateFilter, clearFilters }: ManagedActionsFilterBarProps) {
  const [filtersVisible, setFiltersVisible] = useState(true);

  return (
    <section className="managed-filter-card" aria-label="Managed action filters">
      <div className="managed-filter-header">
        <h2>
          <Filter size={18} aria-hidden="true" />
          Filters
        </h2>
        <button type="button" onClick={() => setFiltersVisible((current) => !current)} aria-expanded={filtersVisible}>
          {filtersVisible ? "Hide filters" : "Show filters"}
          <ChevronUp size={16} aria-hidden="true" className={filtersVisible ? "" : "collapsed"} />
        </button>
      </div>
      {filtersVisible ? (
        <>
          <div className="managed-filter-grid">
            <label className="managed-search-field">
              <span>Tender reference</span>
              <input
                value={String(values.tender_reference ?? "")}
                onChange={(event) => updateFilter("tender_reference", event.target.value)}
                placeholder="Search tender reference..."
              />
              <Search size={18} aria-hidden="true" />
            </label>
            <label className="managed-select-field">
              <span>Priority</span>
              <select value={String(values.priority ?? "")} onChange={(event) => updateFilter("priority", event.target.value)}>
                <option value="">All</option>
                <option value="critical">Critical</option>
                <option value="high">High</option>
                <option value="medium">Medium</option>
                <option value="low">Low</option>
              </select>
            </label>
            <label className="managed-select-field">
              <span>State</span>
              <select value={String(values.state ?? "")} onChange={(event) => updateFilter("state", event.target.value)}>
                <option value="">All</option>
                <option value="open">Open</option>
                <option value="acknowledged">Acknowledged</option>
                <option value="in_progress">In progress</option>
                <option value="resolved">Resolved</option>
                <option value="dismissed">Dismissed</option>
              </select>
            </label>
            <label className="managed-select-field">
              <span>Assigned user</span>
              <select value={String(values.assigned_to ?? "")} onChange={(event) => updateFilter("assigned_to", event.target.value)}>
                <option value="">All users</option>
                <option value="buyer_1">buyer_1</option>
                <option value="procurement_manager">procurement_manager</option>
              </select>
            </label>
            <label className="managed-select-field">
              <span>Assigned role</span>
              <select
                value={String(values.assigned_role ?? "")}
                onChange={(event) => updateFilter("assigned_role", event.target.value)}
              >
                <option value="">All roles</option>
                <option value="buyer">buyer</option>
                <option value="procurement_manager">procurement_manager</option>
              </select>
            </label>
          </div>
          <button type="button" className="managed-clear-filters" onClick={clearFilters}>
            <X size={17} aria-hidden="true" />
            Clear filters
          </button>
        </>
      ) : null}
    </section>
  );
}

type ManagedActionsTableProps = {
  actions: ManagedAction[];
  pagination: ManagedActionsResponse["pagination"];
  currentPath: string;
  onPageChange: (offset: number) => void;
};

function ManagedActionsTable({ actions, pagination, currentPath, onPageChange }: ManagedActionsTableProps) {
  return (
    <section className="managed-table-card" aria-label="Managed actions table">
      <div className="managed-table-wrap">
        <table className="managed-actions-table">
          <thead>
            <tr>
              <th>Action</th>
              <th>Tender</th>
              <th>Priority</th>
              <th>State</th>
              <th>Assignee</th>
              <th>Role</th>
              <th>SLA</th>
              <th>Escalation</th>
              <th>Due</th>
              <th>Created</th>
              <th>Actions</th>
            </tr>
          </thead>
          <tbody>
            {actions.map((action, index) => (
              <ManagedActionRow key={action.action_id} action={action} index={index} currentPath={currentPath} />
            ))}
          </tbody>
        </table>
      </div>
      <div className="managed-table-footer">
        <span>
          Showing {pagination.returned} of {pagination.total} results
        </span>
        <div className="managed-pagination">
          <button
            type="button"
            disabled={pagination.offset <= 0}
            onClick={() => onPageChange(Math.max(0, pagination.offset - pagination.limit))}
          >
            Previous
          </button>
          <button type="button" className="active" aria-current="page">
            {Math.floor(pagination.offset / Math.max(pagination.limit, 1)) + 1}
          </button>
          <button
            type="button"
            disabled={!pagination.has_more}
            onClick={() => onPageChange(pagination.offset + pagination.limit)}
          >
            Next
          </button>
        </div>
      </div>
    </section>
  );
}

function ManagedActionRow({ action, index, currentPath }: { action: ManagedAction; index: number; currentPath: string }) {
  const dueAt = action.due_at ?? String(action.metadata.due_at ?? "");
  const isBreached = action.sla_status === "breached";

  return (
    <tr>
      <td>
        <div className="managed-action-cell">
          <span className="managed-action-dot" aria-hidden="true" />
          <div>
            <Link
              to={`/admin/actions/${encodeURIComponent(action.action_id)}`}
              state={{ from: currentPath }}
              className="managed-action-link"
            >
              {titleCase(action.action_type)}
            </Link>
            <span>{formatActionReference(index)}</span>
          </div>
        </div>
      </td>
      <td>
        <div className="managed-tender-cell">
          <strong>{action.tender_reference}</strong>
          <span>{formatProjectReference(index)}</span>
        </div>
      </td>
      <td>
        <span className={`managed-badge priority-${action.priority}`}>{titleCase(action.priority)}</span>
      </td>
      <td>
        <span className={`managed-badge state-${action.state}`}>{titleCase(action.state)}</span>
      </td>
      <td>
        <PersonCell value={action.assigned_to} />
      </td>
      <td>
        <PersonCell value={action.assigned_role} />
      </td>
      <td>
        <span className={`managed-sla-pill ${action.sla_status ?? "unknown"}`}>{titleCase(action.sla_status ?? "unknown")}</span>
      </td>
      <td>
        <div className="managed-stack-cell">
          <strong>{formatEscalationLevel(action.escalation_level)}</strong>
          {isBreached ? <span className="managed-overdue">Overdue</span> : null}
        </div>
      </td>
      <td>
        <div className="managed-stack-cell">
          <strong>{formatDateTime(dueAt)}</strong>
          {isBreached ? <span className="managed-overdue">Overdue</span> : null}
        </div>
      </td>
      <td>
        <div className="managed-stack-cell">
          <strong>{formatDateTime(action.created_at)}</strong>
          <span>by System</span>
        </div>
      </td>
      <td>
        <button type="button" className="managed-row-menu" aria-label={`More actions for ${action.action_id}`}>
          <MoreVertical size={18} aria-hidden="true" />
        </button>
      </td>
    </tr>
  );
}

function PersonCell({ value }: { value: string | null }) {
  return (
    <span className="managed-person-cell">
      <span aria-hidden="true">
        <UserRound size={16} />
      </span>
      {value ?? "Unassigned"}
    </span>
  );
}

function ManagedActionsBottomBanner() {
  return (
    <section className="managed-bottom-banner" aria-label="SLA overview reminder">
      <div>
        <span aria-hidden="true">
          <ShieldCheck size={22} />
        </span>
        <p>
          <strong>Keep your actions on track</strong>
          <small>Timely handling helps maintain SLA health and ensures smooth procurement cycles.</small>
        </p>
      </div>
      <Link to="/admin/sla">Go to SLA Overview →</Link>
    </section>
  );
}

function buildManagedActionMetrics(actions: ManagedAction[], totalFromPagination = actions.length): MetricCardProps[] {
  const total = totalFromPagination ?? actions.length;
  const open = actions.filter((action) => action.state === "open").length;
  const unassigned = actions.filter((action) => !action.assigned_to && !action.assigned_role).length;
  const dueSoon = actions.filter((action) => isDueSoon(action.due_at ?? String(action.metadata.due_at ?? ""))).length;
  const overdue = actions.filter((action) => action.sla_status === "breached").length;

  return [
    {
      label: "Total Actions",
      value: total,
      helper: "All pending actions",
      tone: "green",
      icon: <ClipboardList size={22} />
    },
    {
      label: "Open",
      value: open,
      helper: `${percentage(open, total)}% of total`,
      tone: "blue",
      icon: <Flag size={22} />,
      accent: true
    },
    {
      label: "Due Soon",
      value: dueSoon,
      helper: "Next 48 hours",
      tone: "amber",
      icon: <Clock3 size={22} />
    },
    {
      label: "Overdue",
      value: overdue,
      helper: "Past due",
      tone: "red",
      icon: <AlertTriangle size={22} />
    },
    {
      label: "Unassigned",
      value: unassigned,
      helper: "Need assignment",
      tone: "purple",
      icon: <Users size={22} />
    }
  ];
}

function percentage(value: number, total: number) {
  if (total <= 0) return 0;
  return Math.round((value / total) * 100);
}

function isDueSoon(value: string) {
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return false;
  const now = Date.now();
  const diff = date.getTime() - now;
  return diff > 0 && diff <= 48 * 60 * 60 * 1000;
}

function formatActionReference(index: number) {
  return `#ACT-${String(index + 1).padStart(4, "0")}`;
}

function formatProjectReference(index: number) {
  return `PRJ-2026-${String(index + 11).padStart(3, "0")}`;
}
