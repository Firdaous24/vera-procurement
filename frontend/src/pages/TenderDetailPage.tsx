import {
  AlertCircle,
  CheckCircle2,
  ClipboardCheck,
  FileText,
  GitCompareArrows,
  History,
  Link as LinkIcon,
  RefreshCw,
  ShieldCheck,
  UserCheck,
  Users
} from "lucide-react";
import { textBlocks } from "../features/assistant/document";
import { DocumentBlocks } from "../features/assistant/document/DocumentBlocks";
import type { FormEvent } from "react";
import { useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { ApiError, evaApi } from "../api/client";
import { useAuth, usePermission } from "../auth/AuthContext";
import { EmptyState } from "../components/EmptyState";
import { ErrorState } from "../components/ErrorState";
import { LoadingState } from "../components/LoadingState";
import { StatusBadge } from "../components/StatusBadge";
import type {
  EVACentralWorkflowState,
  EVAWorkflowEvent,
  GmailAwardRecommendation,
  GmailSupplierComparison,
  GmailSupplierResponseField,
  GmailSupplierResponseEvaluation,
  GmailSupplierResponseExtraction,
  TenderActionAuditTimeline,
  TenderAuditResponse,
  TenderLifecycleSummary,
  TenderLifecycleTrace,
  TenderRegistryResponse,
  ValidationDecisionRequest,
  ValidationRecord
} from "../types/api";
import { formatDateTime, titleCase } from "../utils/format";

type TenderWorkspaceData = {
  lifecycle: TenderLifecycleSummary;
  trace: TenderLifecycleTrace;
  responses: GmailSupplierResponseExtraction[];
  evaluations: GmailSupplierResponseEvaluation[];
  comparison: GmailSupplierComparison | null;
  recommendation: GmailAwardRecommendation | null;
  validation: ValidationRecord | null;
  audit: TenderAuditResponse | null;
  workflow: EVACentralWorkflowState | null;
  workflowEvents: EVAWorkflowEvent[];
  tenders: TenderRegistryResponse;
};

type WorkspaceTab =
  | "overview"
  | "requirements"
  | "responses"
  | "evaluation"
  | "comparison"
  | "recommendation"
  | "validation"
  | "activity";

const tabs: Array<{ id: WorkspaceTab; label: string; icon: typeof FileText }> = [
  { id: "overview", label: "Overview", icon: FileText },
  { id: "requirements", label: "Requirements", icon: ClipboardCheck },
  { id: "responses", label: "Supplier Responses", icon: Users },
  { id: "evaluation", label: "Evaluation", icon: CheckCircle2 },
  { id: "comparison", label: "Comparison", icon: GitCompareArrows },
  { id: "recommendation", label: "Recommendation", icon: ShieldCheck },
  { id: "validation", label: "Validation", icon: UserCheck },
  { id: "activity", label: "Activity", icon: History }
];

export function TenderDetailPage() {
  const { tenderReference = "" } = useParams();
  const decodedReference = decodeURIComponent(tenderReference);
  const [data, setData] = useState<TenderWorkspaceData | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [activeTab, setActiveTab] = useState<WorkspaceTab>("overview");
  const [refreshToken, setRefreshToken] = useState(0);

  useEffect(() => {
    let active = true;
    setLoading(true);
    loadTenderWorkspace(decodedReference)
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
  }, [decodedReference, refreshToken]);

  function refresh() {
    setRefreshToken((value) => value + 1);
  }

  if (loading) {
    return <LoadingState label="Loading tender workspace" />;
  }

  if (error) {
    return (
      <section className="tender-workspace-page">
        <ErrorState message={error} />
        <Link className="workspace-secondary-link" to="/admin/tenders">
          Back to Tender Registry
        </Link>
      </section>
    );
  }

  if (!data) {
    return <EmptyState title="Tender not found" message="No persisted tender lifecycle data is available." />;
  }

  const ActiveIcon = tabs.find((tab) => tab.id === activeTab)?.icon ?? FileText;

  return (
    <section className="tender-workspace-page" aria-label={`Tender workspace for ${decodedReference}`}>
      <header className="tender-workspace-header">
        <div>
          <Link to="/admin/tenders" className="workspace-secondary-link">
            Tender Registry
          </Link>
          <h1>{decodedReference}</h1>
          <p>Follow this tender from saved requirements through supplier evaluation, recommendation, and Human Validation.</p>
        </div>
        <button type="button" className="tender-export-button" onClick={refresh}>
          <RefreshCw size={16} aria-hidden="true" />
          Refresh
        </button>
      </header>

      <TenderWorkspaceSummary data={data} />

      <nav className="tender-workspace-tabs" aria-label="Tender workspace sections">
        {tabs.map((tab) => {
          const Icon = tab.icon;
          return (
            <button
              key={tab.id}
              type="button"
              className={activeTab === tab.id ? "active" : ""}
              aria-current={activeTab === tab.id ? "page" : undefined}
              onClick={() => setActiveTab(tab.id)}
            >
              <Icon size={16} aria-hidden="true" />
              {tab.label}
            </button>
          );
        })}
      </nav>

      <section className="tender-workspace-card" aria-label={tabs.find((tab) => tab.id === activeTab)?.label}>
        <header className="workspace-card-header">
          <span aria-hidden="true">
            <ActiveIcon size={18} />
          </span>
          <div>
            <h2>{tabs.find((tab) => tab.id === activeTab)?.label}</h2>
            <p>{tabDescription(activeTab)}</p>
          </div>
        </header>
        {activeTab === "overview" ? <OverviewTab data={data} /> : null}
        {activeTab === "requirements" ? <RequirementsTab trace={data.trace} /> : null}
        {activeTab === "responses" ? (
          <ResponsesTab
            responses={data.responses}
            tenders={data.tenders.tenders.map((tender) => tender.tender_reference)}
            currentTender={decodedReference}
            onAssigned={refresh}
          />
        ) : null}
        {activeTab === "evaluation" ? <EvaluationTab evaluations={data.evaluations} /> : null}
        {activeTab === "comparison" ? <ComparisonTab comparison={data.comparison} evaluations={data.evaluations} /> : null}
        {activeTab === "recommendation" ? <RecommendationTab recommendation={data.recommendation} /> : null}
        {activeTab === "validation" ? (
          <ValidationTab validation={data.validation} workflow={data.workflow} onUpdated={refresh} />
        ) : null}
        {activeTab === "activity" ? (
          <ActivityTab trace={data.trace} audit={data.audit} workflow={data.workflow} workflowEvents={data.workflowEvents} />
        ) : null}
      </section>
    </section>
  );
}

async function loadTenderWorkspace(tenderReference: string): Promise<TenderWorkspaceData> {
  const lifecycle = await evaApi.getTenderLifecycle(tenderReference);
  const [
    trace,
    responses,
    evaluations,
    comparison,
    recommendation,
    audit,
    tenders
  ] = await Promise.all([
    evaApi.getTenderTrace(tenderReference),
    evaApi.getTenderSupplierResponses(tenderReference, { limit: 100, offset: 0 }),
    evaApi.getTenderSupplierEvaluations(tenderReference, { limit: 100, offset: 0 }),
    optional(() => evaApi.getTenderLatestComparison(tenderReference)),
    optional(() => evaApi.getTenderRecommendation(tenderReference)),
    optional(() => evaApi.getTenderAudit(tenderReference)),
    evaApi.getTenders({ limit: 200, offset: 0 })
  ]);
  const workflowId = findWorkflowId(trace);
  const workflow = workflowId ? await optional(() => evaApi.getWorkflow(workflowId)) : null;
  const workflowEvents = workflowId
    ? (await optional(() => evaApi.getWorkflowEvents(workflowId)))?.events ?? []
    : [];
  const validationId = trace.validation_record?.validation_id ?? workflow?.human_validation_id ?? lifecycle.validation_id ?? null;
  const validation =
    trace.validation_record ?? (validationId ? await optional(() => evaApi.getValidationRecord(validationId)) : null);

  return {
    lifecycle,
    trace,
    responses: responses.responses,
    evaluations: evaluations.evaluations,
    comparison,
    recommendation,
    validation,
    audit,
    workflow,
    workflowEvents,
    tenders
  };
}

async function optional<T>(loader: () => Promise<T>): Promise<T | null> {
  try {
    return await loader();
  } catch (err) {
    if (err instanceof ApiError && err.status === 404) {
      return null;
    }
    throw err;
  }
}

function TenderWorkspaceSummary({ data }: { data: TenderWorkspaceData }) {
  const topSupplier = data.comparison?.ranked_suppliers.find((item) => item.rank === 1) ?? null;
  return (
    <section className="workspace-summary-grid" aria-label="Tender lifecycle summary">
      <SummaryTile label="Lifecycle" value={titleCase(data.lifecycle.lifecycle_status)} helper="Current tender state" />
      <SummaryTile label="Supplier responses" value={data.responses.length} helper={`${data.lifecycle.supplier_count} linked to registry`} />
      <SummaryTile
        label="Top-ranked supplier"
        value={topSupplier?.supplier_name ?? data.lifecycle.best_supplier_name ?? "Not available"}
        helper={topSupplier ? `${topSupplier.normalized_score}% normalized score` : "Comparison not ready"}
      />
      <SummaryTile
        label="Validation"
        value={data.validation?.status ? titleCase(data.validation.status) : "Not requested"}
        helper={data.validation?.validation_id ?? "No validation checkpoint"}
      />
    </section>
  );
}

function SummaryTile({ label, value, helper }: { label: string; value: string | number; helper: string }) {
  return (
    <article className="workspace-summary-tile">
      <span>{label}</span>
      <strong>{value}</strong>
      <small>{helper}</small>
    </article>
  );
}

function OverviewTab({ data }: { data: TenderWorkspaceData }) {
  return (
    <div className="workspace-overview-grid">
      <div className="workspace-info-list">
        <InfoRow label="Tender reference" value={data.lifecycle.tender_reference} />
        <InfoRow label="Latest pipeline run" value={data.lifecycle.latest_pipeline_run_id ?? "Not linked"} />
        <InfoRow label="Pipeline runs" value={String(data.lifecycle.pipeline_run_count)} />
        <InfoRow label="Created" value={formatDateTime(data.lifecycle.created_at)} />
        <InfoRow label="Updated" value={formatDateTime(data.lifecycle.updated_at)} />
      </div>
      <div className="workspace-warning-panel">
        <strong>Warnings and inconsistencies</strong>
        {data.lifecycle.warnings.length ? (
          <ul>
            {data.lifecycle.warnings.map((warning) => (
              <li key={warning}>{titleCase(warning)}</li>
            ))}
          </ul>
        ) : (
          <p>No lifecycle warnings are currently reported.</p>
        )}
      </div>
    </div>
  );
}

function RequirementsTab({ trace }: { trace: TenderLifecycleTrace }) {
  const specification = extractSpecification(trace);
  if (!specification) {
    return <EmptyState title="No generated specification snapshot" message="This tender does not expose a saved specification snapshot yet." />;
  }

  return (
    <div className="workspace-document-preview">
      <h3>{stringValue(specification.title) || "Generated procurement specification"}</h3>
      <InfoRow label="Version" value={stringValue(specification.version) || "Not available"} />
      <InfoRow label="Generated at" value={formatDateTime(stringValue(specification.generated_at))} />
      {Array.isArray(specification.sections) ? (
        <div className="workspace-section-list">
          {specification.sections.slice(0, 8).map((section, index) => (
            <article key={`${index}-${stringValue((section as Record<string, unknown>).title)}`}>
              <strong>{stringValue((section as Record<string, unknown>).title) || `Section ${index + 1}`}</strong>
              {objectValue(section)?.needs_review ? (
                <small className="workspace-section-review">To review: this section holds text not written by the AI, or missing information.</small>
              ) : null}
              <DocumentBlocks blocks={textBlocks(sectionSummary(section))} />
            </article>
          ))}
        </div>
      ) : (
        <p>{stringValue(specification.generated_text) || "Specification content is stored in the tender snapshot."}</p>
      )}
    </div>
  );
}

function ResponsesTab({
  responses,
  tenders,
  currentTender,
  onAssigned
}: {
  responses: GmailSupplierResponseExtraction[];
  tenders: string[];
  currentTender: string;
  onAssigned: () => void;
}) {
  if (!responses.length) {
    return <EmptyState title="No supplier responses yet" message="Gmail supplier responses linked to this tender will appear here." />;
  }

  return (
    <div className="workspace-response-list">
      {responses.map((response) => (
        <SupplierResponseCard
          key={response.response_id}
          response={response}
          tenders={tenders}
          currentTender={currentTender}
          onAssigned={onAssigned}
        />
      ))}
    </div>
  );
}

function SupplierResponseCard({
  response,
  tenders,
  currentTender,
  onAssigned
}: {
  response: GmailSupplierResponseExtraction;
  tenders: string[];
  currentTender: string;
  onAssigned: () => void;
}) {
  const fields = fieldMap(response);
  const needsAssignment = response.requires_human_tender_assignment || response.tender_resolution_status !== "resolved";
  const canAssign = usePermission("supplier.assign");
  const [showAssign, setShowAssign] = useState(false);
  return (
    <article className="supplier-response-card">
      <header>
        <div>
          <strong>{fieldText(fields, "supplier_name") || "Supplier response"}</strong>
          <small>{fieldText(fields, "supplier_email") || response.message_id}</small>
        </div>
        <StatusBadge value={response.tender_resolution_status ?? "unresolved"} />
      </header>
      <div className="supplier-field-grid">
        <InfoRow label="Quotation" value={fieldText(fields, "quotation_reference") || "Missing"} />
        <InfoRow label="Tender reference" value={fieldText(fields, "tender_reference") || response.resolved_tender_reference || "Missing"} />
        <InfoRow label="Total price" value={priceText(fields)} />
        <InfoRow label="Delivery" value={fieldText(fields, "delivery_lead_time") || "Missing"} />
        <InfoRow label="Warranty" value={fieldText(fields, "warranty") || "Missing"} />
        <InfoRow label="Sources" value={`${response.sources.length} source records`} />
      </div>
      <SourceList response={response} />
      <WarningList warnings={[...response.warnings, ...response.tender_resolution_warnings]} />
      {response.manual_assignment ? (
        <p className="workspace-note">Manual assignment trace is preserved for this response.</p>
      ) : null}
      {needsAssignment && canAssign ? (
        <div className="assignment-callout">
          <AlertCircle size={16} aria-hidden="true" />
          <span>This response needs human tender assignment before evaluation can safely continue.</span>
          <button type="button" onClick={() => setShowAssign((value) => !value)}>
            {showAssign ? "Cancel assignment" : "Assign to Tender"}
          </button>
        </div>
      ) : null}
      {needsAssignment && !canAssign ? (
        <p className="workspace-note">You do not have permission to assign supplier responses.</p>
      ) : null}
      {showAssign ? (
        <AssignmentForm
          responseId={response.response_id}
          tenders={tenders}
          currentTender={currentTender}
          onAssigned={() => {
            setShowAssign(false);
            onAssigned();
          }}
        />
      ) : null}
    </article>
  );
}

function AssignmentForm({
  responseId,
  tenders,
  currentTender,
  onAssigned
}: {
  responseId: string;
  tenders: string[];
  currentTender: string;
  onAssigned: () => void;
}) {
  const [selectedTender, setSelectedTender] = useState(currentTender);
  const [reason, setReason] = useState("Manual procurement review from Tender Workspace.");
  const currentUser = useAuth();
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setSaving(true);
    setError(null);
    try {
      await evaApi.assignGmailSupplierResponseToTender(responseId, {
        tender_reference: selectedTender,
        assigned_by: currentUser.email ?? currentUser.username ?? currentUser.user_id,
        reason: reason.trim()
      });
      onAssigned();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Unable to assign supplier response.");
    } finally {
      setSaving(false);
    }
  }

  return (
    <form className="workspace-inline-form" onSubmit={(event) => void submit(event)} noValidate>
      <label>
        <span>Tender reference</span>
        <select value={selectedTender} onChange={(event) => setSelectedTender(event.target.value)}>
          {Array.from(new Set([currentTender, ...tenders])).map((reference) => (
            <option key={reference} value={reference}>
              {reference}
            </option>
          ))}
        </select>
      </label>
      <label>
        <span>Assignment reason</span>
        <input value={reason} onChange={(event) => setReason(event.target.value)} />
      </label>
      <p className="workspace-note">Assignment will be recorded as {currentUser.display_name}.</p>
      <button type="submit" disabled={saving}>
        {saving ? "Assigning..." : "Confirm Assignment"}
      </button>
      {error ? <span role="alert">{error}</span> : null}
    </form>
  );
}

function EvaluationTab({ evaluations }: { evaluations: GmailSupplierResponseEvaluation[] }) {
  if (!evaluations.length) {
    return <EmptyState title="No evaluations yet" message="Evaluations appear after responses are resolved and a tender matrix is available." />;
  }

  return (
    <div className="workspace-evaluation-list">
      {evaluations.map((evaluation) => (
        <article key={evaluation.evaluation_id} className="workspace-evaluation-card">
          <header>
            <div>
              <strong>{evaluation.supplier_name ?? evaluation.supplier_email ?? evaluation.evaluation_id}</strong>
              <small>{evaluation.evaluation_status} - Matrix {evaluation.matrix_id} / {evaluation.matrix_version}</small>
            </div>
            <span className="score-ring">{Math.round(evaluation.normalized_score)}%</span>
          </header>
          <WarningList warnings={[...evaluation.warnings, ...evaluation.mandatory_failures.map((item) => `Mandatory failure: ${item}`)]} />
          <div className="workspace-criteria-list">
            {evaluation.criterion_results.map((criterion) => (
              <details key={criterion.criterion_id}>
                <summary>
                  <span>{criterion.criterion_name}</span>
                  <strong>{criterion.score}/{criterion.maximum_score}</strong>
                  <StatusBadge value={criterion.passed ? "passed" : "failed"} />
                </summary>
                <p>{criterion.explanation}</p>
                <small>
                  Weight {criterion.weight}%{criterion.mandatory ? " - Mandatory" : ""}{criterion.evidence_field ? ` - Evidence: ${criterion.evidence_field}` : ""}
                </small>
              </details>
            ))}
          </div>
        </article>
      ))}
    </div>
  );
}

function ComparisonTab({
  comparison,
  evaluations
}: {
  comparison: GmailSupplierComparison | null;
  evaluations: GmailSupplierResponseEvaluation[];
}) {
  if (!comparison) {
    return (
      <EmptyState
        title={evaluations.length < 2 ? "Comparison needs at least two evaluated suppliers" : "No comparison yet"}
        message="EVA compares persisted evaluations only. No Gmail calls or AI ranking are performed here."
      />
    );
  }

  return (
    <div>
      <p className="workspace-note">{comparison.ranking_reason}</p>
      <WarningList warnings={comparison.comparison_warnings} />
      <div className="workspace-table-wrap">
        <table className="workspace-table">
          <thead>
            <tr>
              <th>Rank</th>
              <th>Supplier</th>
              <th>Score</th>
              <th>Mandatory failures</th>
              <th>Price</th>
              <th>Delivery</th>
              <th>Warranty</th>
            </tr>
          </thead>
          <tbody>
            {comparison.ranked_suppliers.map((supplier) => (
              <tr key={supplier.evaluation_id} className={supplier.rank === 1 ? "top-ranked" : ""}>
                <td>{supplier.rank}</td>
                <td>
                  <strong>{supplier.supplier_name ?? supplier.supplier_email ?? supplier.evaluation_id}</strong>
                  <small>{supplier.rank === 1 ? "Top-ranked supplier" : supplier.ranking_reason}</small>
                </td>
                <td>{supplier.normalized_score}%</td>
                <td>{supplier.mandatory_failure_count}</td>
                <td>{supplier.total_price !== null ? `${supplier.total_price} ${supplier.currency ?? ""}` : "Not comparable"}</td>
                <td>{supplier.delivery_days !== null ? `${supplier.delivery_days} days` : "Missing"}</td>
                <td>{supplier.warranty_months !== null ? `${supplier.warranty_months} months` : "Missing"}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}

function RecommendationTab({ recommendation }: { recommendation: GmailAwardRecommendation | null }) {
  if (!recommendation) {
    return <EmptyState title="No recommendation support yet" message="A deterministic recommendation appears after a persisted comparison is available." />;
  }

  return (
    <div className="workspace-recommendation-panel">
      <StatusBadge value={recommendation.recommendation_status} />
      <h3>{recommendation.recommendation_summary}</h3>
      <InfoRow label="Recommended supplier" value={recommendation.recommended_supplier ?? "No supplier recommended"} />
      <InfoRow label="Human validation" value={recommendation.requires_human_validation ? "Required before award" : "Required"} />
      <ListBlock title="Reasons" items={recommendation.recommendation_reasons} />
      <ListBlock title="Warnings" items={recommendation.recommendation_warnings} />
      <ListBlock title="Blocking reasons" items={recommendation.blocked_reasons} />
    </div>
  );
}

function ValidationTab({
  validation,
  workflow,
  onUpdated
}: {
  validation: ValidationRecord | null;
  workflow: EVACentralWorkflowState | null;
  onUpdated: () => void;
}) {
  const [decision, setDecision] = useState<ValidationDecisionRequest["status"]>("approved");
  const [comments, setComments] = useState("");
  const currentUser = useAuth();
  const canDecide = usePermission("validation.decide");
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!validation) return;
    const actorValue = currentUser.email ?? currentUser.username ?? currentUser.user_id;
    setSaving(true);
    setError(null);
    try {
      await evaApi.updateValidationDecision(validation.validation_id, {
        status: decision,
        decided_by: actorValue,
        comments: comments.trim(),
        metadata: { source: "tender_workspace" }
      });
      if (workflow?.workflow_id) {
        await optional(() =>
          evaApi.resumeWorkflow(workflow.workflow_id, {
            human_action: {
              type: "validation_decision_recorded",
              performed_by: actorValue
            }
          })
        );
      }
      onUpdated();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Unable to record validation decision.");
    } finally {
      setSaving(false);
    }
  }

  if (!validation) {
    return <EmptyState title="No Human Validation checkpoint" message="Validation appears here when the recommendation workflow creates a pending record." />;
  }

  return (
    <div className="workspace-validation-panel">
      <InfoRow label="Validation ID" value={validation.validation_id} />
      <InfoRow label="Target" value={validation.request.target_id} />
      <InfoRow label="Status" value={titleCase(validation.status)} />
      {validation.decision ? (
        <div className="workspace-warning-panel success">
          <strong>Decision recorded</strong>
          <p>{validation.decision.comments || "No comments provided."}</p>
        </div>
      ) : canDecide ? (
        <form className="workspace-inline-form validation" onSubmit={(event) => void submit(event)} noValidate>
          <label>
            <span>Decision</span>
            <select value={decision} onChange={(event) => setDecision(event.target.value as ValidationDecisionRequest["status"])}>
              <option value="approved">Approve for decision support</option>
              <option value="changes_requested">Request changes</option>
              <option value="rejected">Reject recommendation</option>
            </select>
          </label>
          <p className="workspace-note">Decision will be recorded as {currentUser.display_name}.</p>
          <label>
            <span>Comments</span>
            <textarea value={comments} onChange={(event) => setComments(event.target.value)} />
          </label>
          <button type="submit" disabled={saving}>
            {saving ? "Recording..." : "Record Human Validation Decision"}
          </button>
          {error ? <span role="alert">{error}</span> : null}
        </form>
      ) : (
        <p className="workspace-note">You do not have permission to submit Human Validation decisions.</p>
      )}
      <p className="workspace-note">This screen records explicit Human Validation only. It does not create an automatic supplier award.</p>
    </div>
  );
}

function ActivityTab({
  trace,
  audit,
  workflow,
  workflowEvents
}: {
  trace: TenderLifecycleTrace;
  audit: TenderAuditResponse | null;
  workflow: EVACentralWorkflowState | null;
  workflowEvents: EVAWorkflowEvent[];
}) {
  const events = [
    ...trace.pipeline_events.map((event) => ({
      id: event.event_id ?? event.pipeline_event_id ?? `${event.event_type}-${event.created_at}`,
      label: titleCase(event.event_type),
      time: event.created_at,
      source: "Supplier pipeline"
    })),
    ...workflowEvents.map((event) => ({
      id: event.event_id,
      label: `${titleCase(event.agent_name)}: ${titleCase(event.event_type)}`,
      time: event.created_at,
      source: "Central workflow"
    })),
    ...auditTimelines(audit).map((event) => ({
      id: event.audit_event_id,
      label: titleCase(event.event_type),
      time: event.created_at,
      source: event.action_id
    }))
  ].sort((left, right) => new Date(right.time).getTime() - new Date(left.time).getTime());

  return (
    <div className="workspace-activity-grid">
      <WorkflowPanel workflow={workflow} />
      <div className="workspace-timeline">
        {events.length ? (
          events.map((event) => (
            <article key={event.id}>
              <span aria-hidden="true" />
              <div>
                <strong>{event.label}</strong>
                <small>{event.source} - {formatDateTime(event.time)}</small>
              </div>
            </article>
          ))
        ) : (
          <EmptyState title="No activity yet" message="Pipeline, workflow, and audit events will appear here as they are persisted." />
        )}
      </div>
    </div>
  );
}

function WorkflowPanel({ workflow }: { workflow: EVACentralWorkflowState | null }) {
  const stages = [
    "need_analysis",
    "specification",
    "tender",
    "supplier_responses",
    "evaluation",
    "comparison",
    "recommendation",
    "human_validation"
  ];
  if (!workflow) {
    return (
      <div className="workspace-warning-panel">
        <strong>No central workflow linked yet</strong>
        <p>This tender can still be followed through lifecycle, supplier pipeline, validation, and audit records.</p>
      </div>
    );
  }
  return (
    <div className="workflow-stage-list">
      <strong>Workflow status: {titleCase(workflow.status)}</strong>
      {stages.map((stage) => {
        const current = workflow.current_stage === stage;
        const complete = stageOrder(stage) < stageOrder(workflow.current_stage ?? "");
        return (
          <div key={stage} className={current ? "current" : complete ? "complete" : ""}>
            <span>{complete ? <CheckCircle2 size={14} /> : null}</span>
            <p>{titleCase(stage)}</p>
          </div>
        );
      })}
      <WarningList warnings={[...workflow.warnings, ...workflow.blocking_reasons]} />
    </div>
  );
}

function InfoRow({ label, value }: { label: string; value: string }) {
  return (
    <div className="workspace-info-row">
      <span>{label}</span>
      <strong>{value}</strong>
    </div>
  );
}

function SourceList({ response }: { response: GmailSupplierResponseExtraction }) {
  if (!response.sources.length) return null;
  return (
    <div className="workspace-source-list">
      {response.sources.map((source) => (
        <span key={`${source.source_type}-${source.attachment_id ?? source.filename ?? "message"}`}>
          <LinkIcon size={13} aria-hidden="true" />
          {source.filename ?? source.source_type} - {source.extraction_status ?? "metadata"}
        </span>
      ))}
    </div>
  );
}

function WarningList({ warnings }: { warnings: string[] }) {
  const unique = Array.from(new Set(warnings.filter(Boolean)));
  if (!unique.length) return null;
  return (
    <ul className="workspace-warning-list">
      {unique.map((warning) => (
        <li key={warning}>{warning}</li>
      ))}
    </ul>
  );
}

function ListBlock({ title, items }: { title: string; items: string[] }) {
  if (!items.length) return null;
  return (
    <section className="workspace-list-block">
      <strong>{title}</strong>
      <ul>
        {items.map((item) => (
          <li key={item}>{item}</li>
        ))}
      </ul>
    </section>
  );
}

function fieldMap(response: GmailSupplierResponseExtraction): Map<string, GmailSupplierResponseField> {
  return new Map(response.extracted_fields.map((field) => [field.field, field]));
}

function fieldText(fields: Map<string, GmailSupplierResponseField>, field: string): string {
  const value = fields.get(field)?.value;
  return value === null || value === undefined ? "" : String(value);
}

function priceText(fields: Map<string, GmailSupplierResponseField>): string {
  const price = fieldText(fields, "total_price");
  const currency = fieldText(fields, "currency");
  return price ? `${price}${currency ? ` ${currency}` : ""}` : "Missing";
}

function extractSpecification(trace: TenderLifecycleTrace): Record<string, unknown> | null {
  for (const run of trace.pipeline_runs) {
    const snapshot = objectValue(run.generated_specification_snapshot) ?? objectValue(run.specification_snapshot);
    if (snapshot) return snapshot;
    const metadata = objectValue(run.metadata);
    const generated = metadata ? objectValue(metadata.generated_specification) : null;
    if (generated) return generated;
  }
  // A tender may be saved several times: show the latest version.
  for (const event of [...trace.pipeline_events].sort((a, b) => b.created_at.localeCompare(a.created_at))) {
    const payload = objectValue(event.payload);
    const snapshot = payload ? objectValue(payload.specification) ?? objectValue(payload.generated_specification) : null;
    if (snapshot) return snapshot;
  }
  return null;
}

function findWorkflowId(trace: TenderLifecycleTrace): string | null {
  for (const event of trace.pipeline_events) {
    const payload = objectValue(event.payload);
    const metadata = payload ? objectValue(payload.metadata) : null;
    const workflowId = stringValue(metadata?.workflow_id ?? payload?.workflow_id);
    if (workflowId) return workflowId;
  }
  const validationMetadata = trace.validation_record ? objectValue(trace.validation_record.request.metadata) : null;
  return stringValue(validationMetadata?.workflow_id);
}

function objectValue(value: unknown): Record<string, unknown> | null {
  return typeof value === "object" && value !== null && !Array.isArray(value) ? value as Record<string, unknown> : null;
}

function stringValue(value: unknown): string {
  return typeof value === "string" ? value : "";
}

function sectionSummary(value: unknown): string {
  const section = objectValue(value);
  if (!section) return "";
  const text = stringValue(section.text) || stringValue(section.content) || stringValue(section.summary);
  if (text) return text;
  const paragraphs = Array.isArray(section.paragraphs) ? section.paragraphs : [];
  return paragraphs
    .map((item) => stringValue(objectValue(item)?.text) || stringValue(item))
    .filter(Boolean)
    .slice(0, 2)
    .join(" ");
}

function auditTimelines(audit: TenderAuditResponse | null): TenderActionAuditTimeline["events"] {
  return audit?.timelines.flatMap((timeline) => timeline.events) ?? [];
}

function stageOrder(stage: string): number {
  const order = [
    "need_analysis",
    "specification",
    "tender",
    "supplier_responses",
    "evaluation",
    "comparison",
    "recommendation",
    "human_validation"
  ];
  const index = order.indexOf(stage);
  return index >= 0 ? index : Number.MAX_SAFE_INTEGER;
}

function tabDescription(tab: WorkspaceTab): string {
  const descriptions: Record<WorkspaceTab, string> = {
    overview: "Current state, identifiers, and lifecycle warnings.",
    requirements: "Saved procurement request and generated specification snapshot.",
    responses: "Gmail supplier response extractions and tender assignment checkpoints.",
    evaluation: "Tender-matrix evaluation results for persisted supplier responses.",
    comparison: "Deterministic ranking from persisted evaluations only.",
    recommendation: "Decision-support recommendation that still requires Human Validation.",
    validation: "Explicit Human Validation checkpoint and decision recording.",
    activity: "Workflow, supplier pipeline, and managed-action audit timeline."
  };
  return descriptions[tab];
}
