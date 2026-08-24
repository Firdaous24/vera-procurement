import {
  CalendarDays,
  Download,
  FileText,
  Filter,
  MoreVertical,
  Play,
  Search,
  ShieldCheck,
  Shield,
  Users,
  X
} from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { evaApi } from "../api/client";
import { EmptyState } from "../components/EmptyState";
import { ErrorState } from "../components/ErrorState";
import { LoadingState } from "../components/LoadingState";
import type { TenderRegistryItem, TenderRegistryResponse } from "../types/api";
import { titleCase } from "../utils/format";
import { useQueryFilters } from "../utils/query";

type TenderMetricTone = "green" | "blue" | "purple" | "amber" | "red";

type TenderMetric = {
  label: string;
  value: string | number;
  helper: string;
  tone: TenderMetricTone;
  icon: typeof FileText;
};

export function TendersPage() {
  const { values, updateFilter, clearFilters } = useQueryFilters();
  const [data, setData] = useState<TenderRegistryResponse | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    let active = true;
    setLoading(true);
    evaApi
      .getTenders({
        search: values.tender_reference,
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
  }, [values.tender_reference, values.limit, values.offset]);

  const metrics = useMemo(() => buildTenderMetrics(data), [data]);

  return (
    <section className="tender-registry-page" aria-label="Tender Registry">
      <TenderRegistryHeader />

      <section className="tender-metric-row" aria-label="Tender Registry metrics">
        {metrics.map((metric) => (
          <TenderMetricCard key={metric.label} metric={metric} />
        ))}
      </section>

      <TenderFilterBar
        searchValue={values.tender_reference}
        onSearchChange={(value) => updateFilter("tender_reference", value)}
        onClear={clearFilters}
      />

      {loading ? <LoadingState label="Loading tenders" /> : null}
      {error ? <ErrorState message={error} /> : null}
      {!loading && !error && data?.tenders.length === 0 ? (
        <EmptyState title="No tenders found" message="No persisted tender pipeline data matches the current filters." />
      ) : null}
      {!loading && !error && data && data.tenders.length > 0 ? (
        <TenderTable data={data} onPageChange={(offset) => updateFilter("offset", offset)} />
      ) : null}

      <TenderSecurityBanner />
    </section>
  );
}

function TenderRegistryHeader() {
  return (
    <header className="tender-registry-header">
      <div>
        <h1>Tender Registry</h1>
        <p>Read-only registry of persisted tender references and lifecycle state.</p>
      </div>
      <button type="button" className="tender-export-button">
        <Download size={16} aria-hidden="true" />
        Export
      </button>
    </header>
  );
}

function TenderMetricCard({ metric }: { metric: TenderMetric }) {
  const Icon = metric.icon;
  return (
    <article className={`tender-metric-card ${metric.tone}`}>
      <span className="tender-metric-icon" aria-hidden="true">
        <Icon size={20} />
      </span>
      <div>
        <span>{metric.label}</span>
        <strong>{metric.value}</strong>
        <p>{metric.helper}</p>
      </div>
    </article>
  );
}

function TenderFilterBar({
  searchValue,
  onSearchChange,
  onClear
}: {
  searchValue: string;
  onSearchChange: (value: string) => void;
  onClear: () => void;
}) {
  return (
    <section className="tender-filter-card" aria-label="Search and filters">
      <h2>Search and filters</h2>
      <div className="tender-filter-row">
        <label className="tender-search-field">
          <span className="sr-only">Search tenders</span>
          <input
            value={searchValue}
            onChange={(event) => onSearchChange(event.target.value)}
            placeholder="Search by tender name, reference, or keyword..."
          />
          <Search size={18} aria-hidden="true" />
        </label>
        <label className="tender-select-field">
          <span>Lifecycle</span>
          <select defaultValue="all" aria-label="Lifecycle">
            <option value="all">All</option>
            <option value="intake_started">Intake Started</option>
            <option value="pending_validation">Pending Validation</option>
            <option value="awarded">Awarded</option>
          </select>
        </label>
        <label className="tender-select-field">
          <span>Validation</span>
          <select defaultValue="all" aria-label="Validation">
            <option value="all">All</option>
            <option value="pending">Pending</option>
            <option value="not_requested">Not requested</option>
            <option value="approved">Approved</option>
          </select>
        </label>
        <button type="button" className="tender-more-filters">
          <Filter size={16} aria-hidden="true" />
          More filters
        </button>
      </div>
      <button type="button" className="tender-clear-filters" onClick={onClear}>
        <X size={16} aria-hidden="true" />
        Clear filters
      </button>
    </section>
  );
}

function TenderTable({ data, onPageChange }: { data: TenderRegistryResponse; onPageChange: (offset: number) => void }) {
  const previousOffset = Math.max(0, data.pagination.offset - data.pagination.limit);
  const nextOffset = data.pagination.offset + data.pagination.limit;
  const currentPage = Math.floor(data.pagination.offset / data.pagination.limit) + 1;

  return (
    <section className="tender-table-card" aria-label="Tender Registry table">
      <div className="tender-table-wrap">
        <table className="tender-registry-table">
          <thead>
            <tr>
              <th>Tender</th>
              <th>Lifecycle</th>
              <th>Suppliers</th>
              <th>Best supplier</th>
              <th>Validation</th>
              <th>Updated</th>
              <th>Actions</th>
            </tr>
          </thead>
          <tbody>
            {data.tenders.map((tender) => (
              <TenderRow key={tender.tender_reference} tender={tender} />
            ))}
          </tbody>
        </table>
      </div>
      <footer className="tender-table-footer">
        <span>
          Showing {data.pagination.returned} of {data.pagination.total} results
        </span>
        <nav className="tender-pagination" aria-label="Pagination">
          <button type="button" onClick={() => onPageChange(previousOffset)} disabled={data.pagination.offset <= 0}>
            Previous
          </button>
          <button type="button" aria-current="page">
            {currentPage}
          </button>
          <button type="button" onClick={() => onPageChange(nextOffset)} disabled={!data.pagination.has_more}>
            Next
          </button>
        </nav>
      </footer>
    </section>
  );
}

function TenderRow({ tender }: { tender: TenderRegistryItem }) {
  return (
    <tr>
      <td>
        <Link
          className="tender-reference-cell"
          to={`/admin/tenders/${encodeURIComponent(tender.tender_reference)}`}
        >
          <FileText size={20} aria-hidden="true" />
          <span>
            <strong>{tender.tender_reference}</strong>
            <small>{tender.tender_reference}</small>
          </span>
        </Link>
      </td>
      <td>
        <span className="tender-lifecycle-pill">
          {titleCase(tender.lifecycle_status)}
          <i aria-hidden="true" />
        </span>
      </td>
      <td>
        <span className="tender-supplier-count">
          <Users size={17} aria-hidden="true" />
          {tender.supplier_count}
        </span>
      </td>
      <td>
        <span className="tender-muted-stack">
          <strong>{tender.best_supplier_name ?? "-"}</strong>
          <small>{tender.best_supplier_name ? "Current best offer" : "Not available"}</small>
        </span>
      </td>
      <td>
        <span className="tender-validation-pill">
          <i aria-hidden="true" />
          {formatValidation(tender.validation_status)}
        </span>
      </td>
      <td>
        <span className="tender-muted-stack">
          <strong>{formatTenderDateTime(tender.updated_at)}</strong>
          <small>by System</small>
        </span>
      </td>
      <td>
        <Link
          className="tender-row-menu"
          to={`/admin/tenders/${encodeURIComponent(tender.tender_reference)}`}
          aria-label={`Open tender workspace for ${tender.tender_reference}`}
        >
          <MoreVertical size={18} aria-hidden="true" />
        </Link>
      </td>
    </tr>
  );
}

function TenderSecurityBanner() {
  return (
    <section className="tender-security-banner" aria-label="Security notice">
      <div>
        <span aria-hidden="true">
          <ShieldCheck size={22} />
        </span>
        <p>
          <strong>Your data is secure and confidential.</strong>
          <small>EVA uses enterprise-grade security to protect your information.</small>
        </p>
      </div>
      <button type="button">
        Security Overview -&gt;
      </button>
    </section>
  );
}

function buildTenderMetrics(data: TenderRegistryResponse | null): TenderMetric[] {
  const tenders = data?.tenders ?? [];
  const total = data?.pagination.total ?? tenders.length;
  const intakeStarted = tenders.filter((tender) => tender.lifecycle_status === "intake_started").length;
  const pendingValidation = tenders.filter((tender) =>
    ["pending", "not_requested", null].includes(tender.validation_status)
  ).length;
  const supplierCount = tenders.reduce((sum, tender) => sum + tender.supplier_count, 0);
  const lastUpdated = newestDate(tenders.map((tender) => tender.updated_at));

  return [
    { label: "Total Tenders", value: total, helper: "This registry", tone: "green", icon: FileText },
    { label: "Intake Started", value: intakeStarted, helper: total ? `${Math.round((intakeStarted / total) * 100)}% of total` : "0% of total", tone: "blue", icon: Play },
    { label: "Suppliers Involved", value: supplierCount, helper: "Across all tenders", tone: "purple", icon: Users },
    { label: "Pending Validation", value: pendingValidation, helper: "Awaiting review", tone: "amber", icon: Shield },
    { label: "Last Updated", value: formatTenderDate(lastUpdated), helper: "Most recent update", tone: "red", icon: CalendarDays }
  ];
}

function newestDate(values: Array<string | null>): string | null {
  const dates = values
    .filter((value): value is string => Boolean(value))
    .map((value) => new Date(value))
    .filter((date) => !Number.isNaN(date.getTime()))
    .sort((left, right) => right.getTime() - left.getTime());
  return dates[0]?.toISOString() ?? null;
}

function formatTenderDate(value: string | null): string {
  if (!value) return "-";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "-";
  const day = date.getDate().toString().padStart(2, "0");
  const month = date.toLocaleString("en-GB", { month: "short" });
  return `${day} ${month}. ${date.getFullYear()}`;
}

function formatTenderDateTime(value: string | null): string {
  if (!value) return "-";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "-";
  const day = date.getDate().toString().padStart(2, "0");
  const month = date.toLocaleString("en-GB", { month: "short" });
  const hours = date.getHours().toString().padStart(2, "0");
  const minutes = date.getMinutes().toString().padStart(2, "0");
  return `${day} ${month}. ${date.getFullYear()}, ${hours}:${minutes}`;
}

function formatValidation(value: string | null): string {
  if (!value || value === "not_requested") {
    return "Not requested";
  }
  return titleCase(value);
}
