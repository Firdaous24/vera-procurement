import {
  ExternalLink,
  FileClock,
  HelpCircle,
  Search,
  ShieldCheck
} from "lucide-react";
import type { FormEvent } from "react";
import { useEffect, useMemo, useState } from "react";
import { evaApi } from "../../api/client";
import { ErrorState } from "../../components/ErrorState";
import { LoadingState } from "../../components/LoadingState";
import { StatusBadge } from "../../components/StatusBadge";
import { SummaryCard } from "../../components/SummaryCard";
import type {
  TenderActionAuditEvent,
  TenderActionAuditTimeline,
  TenderAuditResponse
} from "../../types/api";
import { formatDateTime, titleCase } from "../../utils/format";

type AuditMode = "tender" | "action";

type SubmittedLookup = {
  mode: AuditMode;
  reference: string;
};

export function AuditTimelinePage() {
  const [mode, setMode] = useState<AuditMode>("tender");
  const [referenceInput, setReferenceInput] = useState("");
  const [submittedLookup, setSubmittedLookup] = useState<SubmittedLookup | null>(null);
  const [actionTimeline, setActionTimeline] = useState<TenderActionAuditTimeline | null>(null);
  const [tenderAudit, setTenderAudit] = useState<TenderAuditResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!submittedLookup) {
      setActionTimeline(null);
      setTenderAudit(null);
      setLoading(false);
      setError(null);
      return;
    }

    let active = true;
    setActionTimeline(null);
    setTenderAudit(null);
    setError(null);
    setLoading(true);
    const request =
      submittedLookup.mode === "action"
        ? evaApi.getActionAudit(submittedLookup.reference)
        : evaApi.getTenderAudit(submittedLookup.reference);

    request
      .then((result) => {
        if (!active) return;
        if (submittedLookup.mode === "action") {
          setActionTimeline(result as TenderActionAuditTimeline);
          setTenderAudit(null);
        } else {
          setTenderAudit(result as TenderAuditResponse);
          setActionTimeline(null);
        }
        setError(null);
      })
      .catch((err: Error) => {
        if (!active) return;
        setActionTimeline(null);
        setTenderAudit(null);
        setError(err.message);
      })
      .finally(() => {
        if (active) setLoading(false);
      });

    return () => {
      active = false;
    };
  }, [submittedLookup]);

  const timelines = useMemo(() => {
    if (actionTimeline) return [actionTimeline];
    return tenderAudit?.timelines ?? [];
  }, [actionTimeline, tenderAudit]);

  const events = useMemo(
    () =>
      timelines
        .flatMap((timeline) => timeline.events)
        .sort((left, right) => {
          if (left.created_at !== right.created_at) {
            return left.created_at.localeCompare(right.created_at);
          }
          if (left.sequence !== right.sequence) {
            return left.sequence - right.sequence;
          }
          return left.audit_event_id.localeCompare(right.audit_event_id);
        }),
    [timelines]
  );

  const emptyTimelines = timelines.filter((timeline) => timeline.events.length === 0);
  const hasSuccessfulResponse = actionTimeline !== null || tenderAudit !== null;

  function submitSearch(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const reference = referenceInput.trim();
    setActionTimeline(null);
    setTenderAudit(null);
    setError(null);
    if (!reference) {
      setSubmittedLookup(null);
      setLoading(false);
      return;
    }
    setSubmittedLookup({ mode, reference });
  }

  function changeMode(nextMode: AuditMode) {
    setMode(nextMode);
    setActionTimeline(null);
    setTenderAudit(null);
    setError(null);
    setLoading(false);
    setSubmittedLookup(null);
  }

  return (
    <section className="audit-page" aria-labelledby="audit-page-title">
      <AuditHeader />
      <div className="audit-lookup-row">
        <AuditFilterCard
          mode={mode}
          referenceInput={referenceInput}
          onModeChange={changeMode}
          onReferenceChange={setReferenceInput}
          onSubmit={submitSearch}
        />
        <AuditHelpCard />
      </div>

      {hasSuccessfulResponse ? (
        <div className="summary-grid">
          <SummaryCard label="Timelines" value={timelines.length} />
          <SummaryCard label="Audit events" value={events.length} />
          <SummaryCard label="Empty timelines" value={emptyTimelines.length} />
        </div>
      ) : null}

      {loading ? <LoadingState label="Loading audit timeline" /> : null}
      {error ? <ErrorState message={error} /> : null}
      {!loading && !error && timelines.length === 0 ? <AuditEmptyState /> : null}
      {!loading && !error && timelines.length > 0 ? (
        <div className="audit-layout">
          <section className="timeline-list" aria-label="Audit event timeline">
            {events.length === 0 ? (
              <AuditNoEventsState />
            ) : (
              events.map((event) => <AuditEventItem key={event.audit_event_id} event={event} />)
            )}
          </section>
          <section className="details-panel" aria-label="Audit timeline coverage">
            <h2>Timeline Coverage</h2>
            <dl>
              {timelines.map((timeline) => (
                <div key={timeline.action_id}>
                  <dt>{timeline.action_id}</dt>
                  <dd>
                    {timeline.events.length} event{timeline.events.length === 1 ? "" : "s"}
                  </dd>
                </div>
              ))}
            </dl>
          </section>
        </div>
      ) : null}

      <AuditSecurityBanner />
    </section>
  );
}

function AuditHeader() {
  return (
    <header className="audit-page-header">
      <div>
        <h1 id="audit-page-title">Audit & Timeline</h1>
        <p>Immutable trace of managed tender action events and tender-level timelines.</p>
      </div>
    </header>
  );
}

type AuditFilterCardProps = {
  mode: AuditMode;
  referenceInput: string;
  onModeChange: (mode: AuditMode) => void;
  onReferenceChange: (value: string) => void;
  onSubmit: (event: FormEvent<HTMLFormElement>) => void;
};

function AuditFilterCard({
  mode,
  referenceInput,
  onModeChange,
  onReferenceChange,
  onSubmit
}: AuditFilterCardProps) {
  return (
    <section className="audit-filter-card" aria-label="Audit lookup">
      <div className="audit-segmented-control" role="group" aria-label="Audit lookup mode">
        <button
          type="button"
          className={mode === "tender" ? "active" : ""}
          onClick={() => onModeChange("tender")}
        >
          Tender
        </button>
        <button
          type="button"
          className={mode === "action" ? "active" : ""}
          onClick={() => onModeChange("action")}
        >
          Action
        </button>
      </div>
      <form className="audit-search-form" onSubmit={onSubmit}>
        <label className="audit-search-field">
          <span>{mode === "action" ? "Action ID" : "Tender reference"}</span>
          <input
            value={referenceInput}
            onChange={(event) => onReferenceChange(event.target.value)}
            placeholder={
              mode === "action"
                ? "Search by managed action ID..."
                : "Search by tender reference or ID..."
            }
          />
          <Search size={18} aria-hidden="true" />
        </label>
        <button type="submit" className="audit-search-button">
          <Search size={17} aria-hidden="true" />
          Search
        </button>
      </form>
    </section>
  );
}

function AuditHelpCard() {
  return (
    <aside className="audit-help-card" aria-label="Audit information">
      <span aria-hidden="true">
        <HelpCircle size={22} />
      </span>
      <div>
        <h2>What is shown?</h2>
        <p>Audit timeline shows key events performed on the selected tender and who performed them.</p>
      </div>
    </aside>
  );
}

function AuditEmptyState() {
  return (
    <section className="audit-empty-card" aria-label="Audit empty state">
      <div className="audit-empty-illustration" aria-hidden="true">
        <svg viewBox="0 0 96 96" role="img">
          <circle cx="48" cy="48" r="38" fill="#e5f8f2" />
          <path
            d="M31 30h26l10 10v26a5 5 0 0 1-5 5H31a5 5 0 0 1-5-5V35a5 5 0 0 1 5-5Z"
            fill="#fff"
            stroke="#16806f"
            strokeWidth="3"
          />
          <path d="M57 31v10h10" fill="none" stroke="#16806f" strokeWidth="3" />
          <path d="M36 48h22M36 58h16" stroke="#35c2a1" strokeWidth="4" strokeLinecap="round" />
          <circle cx="68" cy="26" r="6" fill="#35c2a1" />
        </svg>
      </div>
      <h2>No audit data yet</h2>
      <p>Search for a persisted tender reference or a managed action ID to view its audit timeline.</p>
      <button type="button">
        <Search size={17} aria-hidden="true" />
        Start searching
      </button>
    </section>
  );
}

function AuditNoEventsState() {
  return (
    <section className="audit-empty-card compact" aria-label="No audit events">
      <div className="audit-empty-illustration" aria-hidden="true">
        <FileClock size={38} />
      </div>
      <h2>No audit events</h2>
      <p>The managed action exists, but no audit events have been appended yet.</p>
    </section>
  );
}

function AuditSecurityBanner() {
  return (
    <section className="audit-security-banner" aria-label="Audit security">
      <div>
        <span aria-hidden="true">
          <ShieldCheck size={22} />
        </span>
        <p>
          <strong>Immutable and secure</strong>
          <small>All audit events are immutable and securely stored to ensure data integrity and compliance.</small>
        </p>
      </div>
      <button type="button">
        Learn more about audit
        <ExternalLink size={16} aria-hidden="true" />
      </button>
    </section>
  );
}

function AuditEventItem({ event }: { event: TenderActionAuditEvent }) {
  return (
    <article className="timeline-item">
      <div className="timeline-marker" aria-hidden="true">
        <FileClock size={16} />
      </div>
      <div className="timeline-content">
        <div className="timeline-heading">
          <div>
            <h2>{titleCase(event.event_type)}</h2>
            <p>{event.action_id}</p>
          </div>
          <StatusBadge value={event.event_type} />
        </div>
        <dl className="timeline-meta">
          <div>
            <dt>Tender</dt>
            <dd>{event.tender_reference}</dd>
          </div>
          <div>
            <dt>Sequence</dt>
            <dd>{event.sequence}</dd>
          </div>
          <div>
            <dt>Performed by</dt>
            <dd>{event.performed_by ?? "System"}</dd>
          </div>
          <div>
            <dt>Role</dt>
            <dd>{event.performed_role ?? "Not set"}</dd>
          </div>
          <div>
            <dt>Created</dt>
            <dd>{formatDateTime(event.created_at)}</dd>
          </div>
        </dl>
        <pre>{formatPayload(event.payload)}</pre>
      </div>
    </article>
  );
}

function formatPayload(payload: Record<string, unknown>): string {
  return JSON.stringify(sortValue(payload), null, 2);
}

function sortValue(value: unknown): unknown {
  if (Array.isArray(value)) {
    return value.map((item) => sortValue(item));
  }
  if (value && typeof value === "object") {
    return Object.fromEntries(
      Object.entries(value as Record<string, unknown>)
        .sort(([left], [right]) => left.localeCompare(right))
        .map(([key, item]) => [key, sortValue(item)])
    );
  }
  return value;
}
