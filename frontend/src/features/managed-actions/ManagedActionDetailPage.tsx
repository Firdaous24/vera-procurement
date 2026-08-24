import { ArrowLeft, Check, ClipboardCheck, Play, UserRound, XCircle } from "lucide-react";
import type { FormEvent, ReactNode } from "react";
import { useCallback, useEffect, useMemo, useState } from "react";
import { Link, useLocation, useParams } from "react-router-dom";
import { ApiError, evaApi } from "../../api/client";
import { useAuth, usePermission } from "../../auth/AuthContext";
import { EmptyState } from "../../components/EmptyState";
import { ErrorState } from "../../components/ErrorState";
import { Field } from "../../components/Field";
import { LoadingState } from "../../components/LoadingState";
import { PageHeader } from "../../components/PageHeader";
import { PriorityBadge } from "../../components/PriorityBadge";
import { StatusBadge } from "../../components/StatusBadge";
import type {
  ManagedAction,
  TenderActionState,
  TenderActionAuditEvent,
  TenderActionAuditTimeline,
  TenderSLA
} from "../../types/api";
import { formatDateTime, formatEscalationLevel, titleCase } from "../../utils/format";

type OperationName = "assign" | "acknowledge" | "start" | "resolve" | "dismiss";

const ALLOWED_OPERATIONS = {
  open: ["assign", "acknowledge", "start", "resolve", "dismiss"],
  acknowledged: ["assign", "start", "resolve", "dismiss"],
  in_progress: ["assign", "resolve", "dismiss"],
  resolved: [],
  dismissed: []
} as const satisfies Record<TenderActionState, readonly OperationName[]>;

export function ManagedActionDetailPage() {
  const currentUser = useAuth();
  const canManageActions = usePermission("action.manage");
  const { actionId = "" } = useParams();
  const decodedActionId = actionId;
  const location = useLocation();
  const backTo = (location.state as { from?: string } | null)?.from ?? "/admin/actions";

  const [action, setAction] = useState<ManagedAction | null>(null);
  const [sla, setSla] = useState<TenderSLA | null>(null);
  const [audit, setAudit] = useState<TenderActionAuditTimeline | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [operationError, setOperationError] = useState<string | null>(null);
  const [activeOperation, setActiveOperation] = useState<OperationName | null>(null);

  const loadDetails = useCallback(async () => {
    if (!decodedActionId) return;
    setLoading(true);
    setError(null);
    setOperationError(null);
    try {
      const [actionData, auditData, slaData] = await Promise.all([
        evaApi.getManagedAction(decodedActionId),
        evaApi.getActionAudit(decodedActionId),
        evaApi.getManagedActionSLA(decodedActionId).catch((err: Error) => {
          if (err instanceof ApiError && err.status === 404) return null;
          throw err;
        })
      ]);
      setAction(actionData);
      setAudit(auditData);
      setSla(slaData);
    } catch (err) {
      setAction(null);
      setAudit(null);
      setSla(null);
      setError(err instanceof Error ? err.message : "Unable to load managed action.");
    } finally {
      setLoading(false);
    }
  }, [decodedActionId]);

  useEffect(() => {
    void loadDetails();
  }, [loadDetails]);

  const allowedOperations = useMemo(() => allowedForState(action), [action]);
  const isClosed = action ? ALLOWED_OPERATIONS[action.state].length === 0 : false;

  async function runMutation(
    operation: OperationName,
    mutate: () => Promise<ManagedAction>,
    options: { confirmMessage?: string } = {}
  ) {
    if (activeOperation) return;
    if (options.confirmMessage && !window.confirm(options.confirmMessage)) {
      return;
    }
    setActiveOperation(operation);
    setOperationError(null);
    try {
      await mutate();
      await loadDetails();
    } catch (err) {
      setOperationError(err instanceof Error ? err.message : "Operation failed.");
    } finally {
      setActiveOperation(null);
    }
  }

  if (loading) return <LoadingState label="Loading managed action details" />;
  if (error) return <ErrorState message={error} />;
  if (!action) {
    return (
      <EmptyState
        title="Managed action not found"
        message="The selected managed action could not be loaded."
      />
    );
  }

  return (
    <>
      <PageHeader
        title="Managed Action Detail"
        description="State, SLA, lifecycle metadata, and immutable audit history for one managed tender action."
      />
      <Link className="back-link" to={backTo}>
        <ArrowLeft size={16} aria-hidden="true" />
        <span>Back to managed actions</span>
      </Link>

      <section className="detail-grid" aria-label="Managed action summary">
        <DetailField label="Action ID" value={action.action_id} />
        <DetailField label="Tender reference" value={action.tender_reference} />
        <DetailField label="Action type" value={titleCase(action.action_type)} />
        <DetailField label="Priority" value={<PriorityBadge value={action.priority} />} />
        <DetailField label="Lifecycle" value={<StatusBadge value={action.lifecycle_status} />} />
        <DetailField label="State" value={<StatusBadge value={action.state} />} />
        <DetailField label="Assigned user" value={action.assigned_to ?? "Unassigned"} />
        <DetailField label="Assigned role" value={action.assigned_role ?? "Unassigned"} />
        <DetailField label="Acknowledged by" value={action.acknowledged_by ?? "Not acknowledged"} />
        <DetailField label="Acknowledged at" value={formatDateTime(action.acknowledged_at)} />
        <DetailField label="Created" value={formatDateTime(action.created_at)} />
        <DetailField label="Updated" value={formatDateTime(action.updated_at)} />
        <DetailField label="Due" value={formatDateTime(sla?.due_at ?? action.due_at ?? String(action.metadata.due_at ?? ""))} />
        <DetailField label="SLA status" value={<StatusBadge value={sla?.status ?? action.sla_status ?? "unknown"} />} />
        <DetailField label="Escalation" value={formatEscalationLevel(sla?.escalation_level ?? action.escalation_level)} />
        <DetailField label="Source pipeline run" value={action.source_pipeline_run_id ?? "Not set"} />
        <DetailField label="Validation reference" value={action.validation_id ?? "Not set"} />
      </section>

      {operationError ? <ErrorState message={operationError} /> : null}

      <section className="operation-panel" aria-label="Lifecycle operations">
        <h2>Lifecycle Operations</h2>
        {!canManageActions ? (
          <p>You do not have permission to perform managed action lifecycle operations.</p>
        ) : null}
        {isClosed ? (
          <p>This action is closed. Assignment, acknowledgement, start, resolve, and dismiss operations are unavailable.</p>
        ) : null}
        {canManageActions ? <div className="operation-grid">
          {allowedOperations.has("assign") ? (
            <AssignForm
              action={action}
              disabled={activeOperation !== null}
              busy={activeOperation === "assign"}
              onSubmit={(payload) =>
                runMutation("assign", () => evaApi.assignManagedAction(action.action_id, payload))
              }
            />
          ) : null}
          {allowedOperations.has("acknowledge") ? (
            <AcknowledgeForm
              currentActor={currentUser.email ?? currentUser.username ?? currentUser.user_id}
              displayName={currentUser.display_name}
              disabled={activeOperation !== null}
              busy={activeOperation === "acknowledge"}
              onSubmit={(acknowledgedBy) =>
                runMutation("acknowledge", () =>
                  evaApi.acknowledgeManagedAction(action.action_id, {
                    acknowledged_by: acknowledgedBy
                  })
                )
              }
            />
          ) : null}
          {allowedOperations.has("start") ? (
            <OperationButton
              icon={<Play size={16} aria-hidden="true" />}
              label="Start progress"
              busy={activeOperation === "start"}
              disabled={activeOperation !== null}
              onClick={() =>
                runMutation("start", () => evaApi.startManagedAction(action.action_id))
              }
            />
          ) : null}
          {allowedOperations.has("resolve") ? (
            <ResolutionForm
              title="Resolve action"
              buttonLabel="Resolve action"
              noteLabel="Resolution note"
              busy={activeOperation === "resolve"}
              disabled={activeOperation !== null}
              onSubmit={(resolutionNote) =>
                runMutation(
                  "resolve",
                  () =>
                    evaApi.resolveManagedAction(action.action_id, {
                      resolution_note: resolutionNote
                    }),
                  { confirmMessage: "Resolve this managed action?" }
                )
              }
            />
          ) : null}
          {allowedOperations.has("dismiss") ? (
            <ResolutionForm
              title="Dismiss action"
              buttonLabel="Dismiss action"
              noteLabel="Dismissal reason"
              busy={activeOperation === "dismiss"}
              disabled={activeOperation !== null}
              onSubmit={(resolutionNote) =>
                runMutation(
                  "dismiss",
                  () =>
                    evaApi.dismissManagedAction(action.action_id, {
                      resolution_note: resolutionNote
                    }),
                  { confirmMessage: "Dismiss this managed action?" }
                )
              }
            />
          ) : null}
        </div> : null}
      </section>

      <section className="details-panel" aria-label="Action metadata">
        <h2>Metadata</h2>
        <pre>{formatPayload(action.metadata)}</pre>
      </section>

      <section className="details-panel" aria-label="Related audit timeline">
        <h2>Related Audit Timeline</h2>
        {audit?.events.length ? (
          <div className="timeline-list">
            {audit.events.map((event) => (
              <AuditEventSummary key={event.audit_event_id} event={event} />
            ))}
          </div>
        ) : (
          <EmptyState
            title="No audit events"
            message="This managed action exists, but no audit events have been appended yet."
          />
        )}
      </section>
    </>
  );
}

function DetailField({ label, value }: { label: string; value: ReactNode }) {
  return (
    <div className="detail-field">
      <span>{label}</span>
      <strong>{value}</strong>
    </div>
  );
}

function AssignForm({
  action,
  busy,
  disabled,
  onSubmit
}: {
  action: ManagedAction;
  busy: boolean;
  disabled: boolean;
  onSubmit: (payload: { assigned_to?: string | null; assigned_role?: string | null }) => void;
}) {
  const [assignedTo, setAssignedTo] = useState(action.assigned_to ?? "");
  const [assignedRole, setAssignedRole] = useState(action.assigned_role ?? "");
  const [error, setError] = useState("");

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!assignedTo.trim() && !assignedRole.trim()) {
      setError("Assigned user or assigned role is required.");
      return;
    }
    setError("");
    onSubmit({
      assigned_to: assignedTo.trim() || null,
      assigned_role: assignedRole.trim() || null
    });
  }

  return (
    <form className="operation-card" onSubmit={submit}>
      <h3>
        <UserRound size={16} aria-hidden="true" />
        Assign or reassign
      </h3>
      <Field label="Assigned user">
        <input value={assignedTo} onChange={(event) => setAssignedTo(event.target.value)} disabled={disabled} />
      </Field>
      <Field label="Assigned role">
        <input value={assignedRole} onChange={(event) => setAssignedRole(event.target.value)} disabled={disabled} />
      </Field>
      {error ? <p className="form-error" role="alert">{error}</p> : null}
      <button type="submit" disabled={disabled}>
        {busy ? "Assigning..." : "Save assignment"}
      </button>
    </form>
  );
}

function AcknowledgeForm({
  currentActor,
  displayName,
  busy,
  disabled,
  onSubmit
}: {
  currentActor: string;
  displayName: string;
  busy: boolean;
  disabled: boolean;
  onSubmit: (acknowledgedBy: string) => void;
}) {
  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    onSubmit(currentActor);
  }

  return (
    <form className="operation-card" onSubmit={submit}>
      <h3>
        <ClipboardCheck size={16} aria-hidden="true" />
        Acknowledge
      </h3>
      <p className="workspace-note">Acknowledgement will be recorded as {displayName}.</p>
      <button type="submit" disabled={disabled}>
        {busy ? "Acknowledging..." : "Acknowledge action"}
      </button>
    </form>
  );
}

function ResolutionForm({
  title,
  buttonLabel,
  noteLabel,
  busy,
  disabled,
  onSubmit
}: {
  title: string;
  buttonLabel: string;
  noteLabel: string;
  busy: boolean;
  disabled: boolean;
  onSubmit: (resolutionNote: string) => void;
}) {
  const [resolutionNote, setResolutionNote] = useState("");
  const [error, setError] = useState("");

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!resolutionNote.trim()) {
      setError(`${noteLabel} is required.`);
      return;
    }
    setError("");
    onSubmit(resolutionNote.trim());
  }

  return (
    <form className="operation-card" onSubmit={submit}>
      <h3>
        <Check size={16} aria-hidden="true" />
        {title}
      </h3>
      <Field label={noteLabel}>
        <input value={resolutionNote} onChange={(event) => setResolutionNote(event.target.value)} disabled={disabled} />
      </Field>
      {error ? <p className="form-error" role="alert">{error}</p> : null}
      <button type="submit" disabled={disabled}>
        {busy ? "Submitting..." : buttonLabel}
      </button>
    </form>
  );
}

function OperationButton({
  icon,
  label,
  busy,
  disabled,
  onClick
}: {
  icon: ReactNode;
  label: string;
  busy: boolean;
  disabled: boolean;
  onClick: () => void;
}) {
  return (
    <div className="operation-card">
      <h3>
        {icon}
        Progress
      </h3>
      <button type="button" disabled={disabled} onClick={onClick}>
        {busy ? "Starting..." : label}
      </button>
    </div>
  );
}

function AuditEventSummary({ event }: { event: TenderActionAuditEvent }) {
  return (
    <article className="timeline-item compact">
      <div className="timeline-marker" aria-hidden="true">
        <XCircle size={16} />
      </div>
      <div className="timeline-content">
        <div className="timeline-heading">
          <div>
            <h2>{titleCase(event.event_type)}</h2>
            <p>{formatDateTime(event.created_at)}</p>
          </div>
          <StatusBadge value={event.event_type} />
        </div>
        <pre>{formatPayload(event.payload)}</pre>
      </div>
    </article>
  );
}

function allowedForState(action: ManagedAction | null) {
  if (!action) return new Set<OperationName>();
  const operations = new Set<OperationName>(ALLOWED_OPERATIONS[action.state]);
  if (action.acknowledged_by !== null) {
    operations.delete("acknowledge");
  }
  return operations;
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
