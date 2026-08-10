import { useEffect, useState } from "react";
import { evaApi } from "../../api/client";
import { DataTable } from "../../components/DataTable";
import { EmptyState } from "../../components/EmptyState";
import { ErrorState } from "../../components/ErrorState";
import { Field } from "../../components/Field";
import { FilterBar } from "../../components/FilterBar";
import { LoadingState } from "../../components/LoadingState";
import { PageHeader } from "../../components/PageHeader";
import { Pagination } from "../../components/Pagination";
import { PriorityBadge } from "../../components/PriorityBadge";
import { StatusBadge } from "../../components/StatusBadge";
import { SummaryCard } from "../../components/SummaryCard";
import type { TenderSLAResponse } from "../../types/api";
import { formatDateTime, formatDuration, formatEscalationLevel } from "../../utils/format";
import { useQueryFilters } from "../../utils/query";

export function SLAManagementPage() {
  const { values, updateFilter, clearFilters } = useQueryFilters();
  const [data, setData] = useState<TenderSLAResponse | null>(null);
  const [expandedActionId, setExpandedActionId] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    setLoading(true);
    evaApi
      .getSLAs({
        tender_reference: values.tender_reference,
        priority: values.priority,
        status: values.status,
        overdue_only: values.overdue_only,
        warning_only: values.warning_only,
        assigned_to: values.assigned_to,
        assigned_role: values.assigned_role,
        limit: values.limit,
        offset: values.offset
      })
      .then((result) => {
        if (!active) return;
        setData(result);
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
    values.status,
    values.overdue_only,
    values.warning_only,
    values.assigned_to,
    values.assigned_role,
    values.limit,
    values.offset
  ]);

  return (
    <>
      <PageHeader title="SLA Management" description="Synchronous SLA health, breach, and escalation tracking for managed tender actions." />
      <FilterBar onClear={clearFilters}>
        <Field label="Tender reference">
          <input value={values.tender_reference} onChange={(event) => updateFilter("tender_reference", event.target.value)} />
        </Field>
        <Field label="Priority">
          <select value={values.priority} onChange={(event) => updateFilter("priority", event.target.value)}>
            <option value="">All</option>
            <option value="critical">Critical</option>
            <option value="high">High</option>
            <option value="medium">Medium</option>
            <option value="low">Low</option>
          </select>
        </Field>
        <Field label="SLA status">
          <select value={values.status} onChange={(event) => updateFilter("status", event.target.value)}>
            <option value="">All</option>
            <option value="healthy">Healthy</option>
            <option value="warning">Warning</option>
            <option value="breached">Breached</option>
            <option value="completed">Completed</option>
          </select>
        </Field>
        <Field label="Assigned user">
          <input value={values.assigned_to} onChange={(event) => updateFilter("assigned_to", event.target.value)} />
        </Field>
        <Field label="Assigned role">
          <input value={values.assigned_role} onChange={(event) => updateFilter("assigned_role", event.target.value)} />
        </Field>
        <label className="check-field">
          <input type="checkbox" checked={values.overdue_only} onChange={(event) => updateFilter("overdue_only", event.target.checked)} />
          <span>Overdue only</span>
        </label>
        <label className="check-field">
          <input type="checkbox" checked={values.warning_only} onChange={(event) => updateFilter("warning_only", event.target.checked)} />
          <span>Warning only</span>
        </label>
      </FilterBar>
      {data ? (
        <div className="summary-grid">
          <SummaryCard label="SLA records" value={data.summary.total_sla_records} />
          <SummaryCard label="Healthy" value={data.summary.healthy} />
          <SummaryCard label="Warning" value={data.summary.warning} />
          <SummaryCard label="Breached" value={data.summary.breached} />
          <SummaryCard label="Completed" value={data.summary.completed} />
          <SummaryCard label="Highest escalation" value={data.summary.highest_escalation_level} />
        </div>
      ) : null}
      {loading ? <LoadingState label="Loading SLA records" /> : null}
      {error ? <ErrorState message={error} /> : null}
      {!loading && !error && data?.slas.length === 0 ? (
        <EmptyState title="No SLA records" message="No SLA records match the active filters." />
      ) : null}
      {!loading && !error && data && data.slas.length > 0 ? (
        <>
          <DataTable
            rows={data.slas}
            getRowKey={(row) => row.action_id}
            columns={[
              {
                header: "Action",
                render: (row) => (
                  <button type="button" className="link-button" onClick={() => setExpandedActionId(expandedActionId === row.action_id ? null : row.action_id)}>
                    {row.action_type.replaceAll("_", " ")}
                  </button>
                )
              },
              { header: "Tender", render: (row) => row.tender_reference },
              { header: "Priority", render: (row) => <PriorityBadge value={row.priority} /> },
              { header: "Status", render: (row) => <StatusBadge value={row.status} /> },
              { header: "Due", render: (row) => formatDateTime(row.due_at) },
              { header: "Remaining", render: (row) => formatDuration(row.remaining_seconds) },
              { header: "Escalation", render: (row) => formatEscalationLevel(row.escalation_level) },
              { header: "Completed", render: (row) => formatDateTime(row.completed_at) }
            ]}
          />
          {expandedActionId ? (
            <section className="details-panel">
              {data.slas
                .filter((sla) => sla.action_id === expandedActionId)
                .map((sla) => (
                  <dl key={sla.action_id}>
                    <div><dt>Action ID</dt><dd>{sla.action_id}</dd></div>
                    <div><dt>Policy</dt><dd>{sla.sla_policy_id}</dd></div>
                    <div><dt>Created</dt><dd>{formatDateTime(sla.created_at)}</dd></div>
                    <div><dt>Breached</dt><dd>{formatDateTime(sla.breached_at)}</dd></div>
                    <div><dt>Elapsed</dt><dd>{formatDuration(sla.elapsed_seconds)}</dd></div>
                  </dl>
                ))}
            </section>
          ) : null}
          <Pagination pagination={data.pagination} onPageChange={(offset) => updateFilter("offset", offset)} />
        </>
      ) : null}
    </>
  );
}
