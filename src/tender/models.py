"""Tender lifecycle aggregate models."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any

from .facts import TenderDocument


class TenderLifecycleStatus(str, Enum):
    """Supported read-model statuses for a tender lifecycle."""

    INTAKE_STARTED = "intake_started"
    RESPONSES_RECEIVED = "responses_received"
    EVALUATED = "evaluated"
    RECOMMENDATION_READY = "recommendation_ready"
    PENDING_VALIDATION = "pending_validation"
    CHANGES_REQUESTED = "changes_requested"
    VALIDATION_REJECTED = "validation_rejected"
    APPROVED_FOR_DECISION = "approved_for_decision"
    AWARDED = "awarded"
    NEGOTIATION_REQUIRED = "negotiation_required"
    TENDER_RELAUNCHED = "tender_relaunched"
    CANCELLED = "cancelled"
    FAILED = "failed"


class TenderActionType(str, Enum):
    """Operational action types derived from tender lifecycle state."""

    REVIEW_VALIDATION = "review_validation"
    REVIEW_REQUESTED_CHANGES = "review_requested_changes"
    RECORD_FINAL_DECISION = "record_final_decision"
    INVESTIGATE_FAILED_PIPELINE = "investigate_failed_pipeline"
    REVIEW_WARNING = "review_warning"
    RESUME_STARTED_PIPELINE = "resume_started_pipeline"


class TenderActionPriority(str, Enum):
    """Priority levels for tender action queue items."""

    CRITICAL = "critical"
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"


class TenderActionState(str, Enum):
    """Operational handling states for managed tender actions."""

    OPEN = "open"
    ACKNOWLEDGED = "acknowledged"
    IN_PROGRESS = "in_progress"
    RESOLVED = "resolved"
    DISMISSED = "dismissed"


class TenderActionReminderType(str, Enum):
    """Reminder types generated from managed action due dates."""

    UPCOMING_DUE = "upcoming_due"
    OVERDUE = "overdue"


class TenderActionReminderState(str, Enum):
    """Operational handling states for internal reminder records."""

    ACTIVE = "active"
    ACKNOWLEDGED = "acknowledged"
    DISMISSED = "dismissed"


class TenderSLAStatus(str, Enum):
    """SLA status values for managed tender actions."""

    HEALTHY = "healthy"
    WARNING = "warning"
    BREACHED = "breached"
    COMPLETED = "completed"


class TenderResolutionStatus(str, Enum):
    """Deterministic supplier-response tender resolution states."""

    RESOLVED = "resolved"
    AMBIGUOUS = "ambiguous"
    UNRESOLVED = "unresolved"


@dataclass(frozen=True)
class TenderResolutionResult:
    """Result of resolving a supplier response to an existing tender."""

    status: TenderResolutionStatus
    tender_reference: str | None
    evidence: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    candidate_tender_references: list[str] = field(default_factory=list)
    manually_assigned: bool = False
    assigned_by: str | None = None
    assigned_at: str | None = None


@dataclass(frozen=True)
class TenderLifecycleSummary:
    """Current lifecycle state of one tender reference."""

    tender_reference: str
    lifecycle_status: TenderLifecycleStatus
    latest_pipeline_run_id: str | None
    pipeline_run_count: int
    supplier_count: int
    best_supplier_name: str | None
    validation_id: str | None
    validation_status: str | None
    final_decision_id: str | None
    final_decision_status: str | None
    selected_supplier_name: str | None
    created_at: str | None
    updated_at: str | None
    warnings: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class TenderLifecycleTrace:
    """Full tender trace across pipeline, validation, and decision records."""

    summary: TenderLifecycleSummary
    pipeline_runs: list[dict[str, Any]]
    pipeline_events: list[dict[str, Any]]
    ranking_snapshot: dict[str, Any] | None
    award_recommendation_snapshot: dict[str, Any] | None
    validation_record: dict[str, Any] | None
    final_decision: dict[str, Any] | None


@dataclass(frozen=True)
class TenderRegistryItem:
    """One tender row in the read-only tender registry."""

    tender_reference: str
    lifecycle_status: TenderLifecycleStatus
    latest_pipeline_run_id: str | None
    pipeline_run_count: int
    supplier_count: int
    best_supplier_name: str | None
    validation_id: str | None
    validation_status: str | None
    final_decision_status: str | None
    selected_supplier_name: str | None
    created_at: str | None
    updated_at: str | None
    warning_count: int
    title: str | None = None
    owner_user_id: str | None = None
    owner_name: str | None = None
    # False for an interview that has not been saved as a tender yet.
    saved_as_tender: bool = True
    document: TenderDocument | None = None


@dataclass(frozen=True)
class TenderRegistryResult:
    """Paginated tender registry result."""

    items: list[TenderRegistryItem]
    total: int
    limit: int
    offset: int


@dataclass(frozen=True)
class TenderPortfolioSummary:
    """Portfolio-level tender lifecycle metrics."""

    total_tenders: int
    counts_by_lifecycle_status: dict[str, int]
    tenders_pending_validation: int
    tenders_approved_for_decision: int
    awarded_tenders: int
    failed_tenders: int
    tenders_with_warnings: int
    total_pipeline_runs: int
    total_supplier_responses: int


@dataclass(frozen=True)
class TenderActionItem:
    """One operational tender action requiring attention."""

    action_id: str
    tender_reference: str
    action_type: TenderActionType
    priority: TenderActionPriority
    lifecycle_status: TenderLifecycleStatus
    latest_pipeline_run_id: str | None
    validation_id: str | None
    validation_status: str | None
    final_decision_status: str | None
    best_supplier_name: str | None
    warning_count: int
    reason: str
    created_at: str | None
    updated_at: str | None
    # The buyer who follows the tender.
    owner_user_id: str | None = None


@dataclass(frozen=True)
class TenderActionQueueResult:
    """Paginated tender action queue result."""

    actions: list[TenderActionItem]
    total: int
    limit: int
    offset: int


@dataclass(frozen=True)
class TenderActionQueueSummary:
    """Portfolio-level summary for open tender actions."""

    total_actions: int
    counts_by_action_type: dict[str, int]
    counts_by_priority: dict[str, int]
    critical_actions: int
    high_priority_actions: int
    tenders_requiring_validation: int
    tenders_ready_for_final_decision: int
    failed_tenders: int
    tenders_with_warnings: int


@dataclass(frozen=True)
class TenderActionDueItem:
    """Managed action with an operational due date."""

    action_id: str
    tender_reference: str
    action_type: TenderActionType
    priority: TenderActionPriority
    state: TenderActionState
    assigned_to: str | None
    assigned_role: str | None
    due_at: str
    updated_at: str


@dataclass(frozen=True)
class TenderActionDashboard:
    """Operational dashboard metrics for managed tender actions."""

    total_managed_actions: int
    open_actions: int
    acknowledged_actions: int
    completed_actions: int
    dismissed_actions: int
    overdue_actions: int
    actions_by_priority: dict[str, int]
    actions_by_category: dict[str, int]
    actions_by_assignee: dict[str, int]
    actions_by_role: dict[str, int]
    actions_by_tender: dict[str, int]
    upcoming_due_actions: list[TenderActionDueItem]


@dataclass(frozen=True)
class TenderActionOperationalReport:
    """Read-only operational report built from dashboard metrics."""

    generated_at: str
    dashboard_summary: dict[str, int]
    action_state_summary: dict[str, int]
    priority_summary: dict[str, int]
    category_summary: dict[str, int]
    assignee_summary: dict[str, int]
    role_summary: dict[str, int]
    tender_summary: dict[str, int]
    overdue_summary: dict[str, int]
    upcoming_due_actions: list[TenderActionDueItem]


@dataclass(frozen=True)
class TenderActionAssignment:
    """Assignment input for a managed tender action."""

    assigned_to: str | None = None
    assigned_role: str | None = None


@dataclass(frozen=True)
class TenderActionRecord:
    """Persisted operational handling state for a tender action."""

    action_id: str
    tender_reference: str
    action_type: TenderActionType
    priority: TenderActionPriority
    lifecycle_status: TenderLifecycleStatus
    state: TenderActionState
    assigned_to: str | None
    assigned_role: str | None
    acknowledged_by: str | None
    acknowledged_at: str | None
    resolution_note: str
    created_at: str
    updated_at: str
    source_pipeline_run_id: str | None
    validation_id: str | None
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class TenderActionHistoryEvent:
    """Ordered history event for a managed tender action."""

    event_id: str
    action_id: str
    event_type: str
    created_at: str
    sequence: int
    payload: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class TenderActionReminderRecord:
    """Persisted internal reminder for a managed tender action."""

    reminder_id: str
    action_id: str
    tender_reference: str
    reminder_type: TenderActionReminderType
    state: TenderActionReminderState
    priority: TenderActionPriority
    action_priority: TenderActionPriority
    action_type: TenderActionType
    action_state: TenderActionState
    assigned_to: str | None
    assigned_role: str | None
    due_at: str
    message: str
    acknowledged_by: str | None
    acknowledged_at: str | None
    dismissed_by: str | None
    dismissed_at: str | None
    dismissal_reason: str
    created_at: str
    updated_at: str
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class TenderActionReminderEvent:
    """Ordered history event for an internal reminder."""

    event_id: str
    reminder_id: str
    event_type: str
    created_at: str
    sequence: int
    payload: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class TenderActionReminderSyncResult:
    """Result of reminder synchronization."""

    reminders: list[TenderActionReminderRecord]
    created: int
    updated: int
    unchanged: int


@dataclass(frozen=True)
class TenderActionAnalyticsSummary:
    """Summary performance indicators for managed tender actions."""

    generated_at: str
    total_actions: int
    open_actions: int
    in_progress_actions: int
    resolved_actions: int
    dismissed_actions: int
    overdue_actions: int
    upcoming_due_actions: int
    actions_without_due_date: int
    active_reminders: int
    acknowledged_reminders: int
    dismissed_reminders: int
    resolution_rate: float
    overdue_rate: float
    average_resolution_time_hours: float | None


@dataclass(frozen=True)
class TenderActionMetricBreakdownItem:
    """One count and percentage item in an analytics breakdown."""

    key: str
    count: int
    percentage: float


@dataclass(frozen=True)
class TenderActionAnalyticsResult:
    """Read-only analytics result for managed tender actions."""

    summary: TenderActionAnalyticsSummary
    by_state: list[TenderActionMetricBreakdownItem]
    by_priority: list[TenderActionMetricBreakdownItem]
    by_action_type: list[TenderActionMetricBreakdownItem]
    by_assignee: list[TenderActionMetricBreakdownItem]
    by_role: list[TenderActionMetricBreakdownItem]


@dataclass(frozen=True)
class TenderActionTrendPoint:
    """Daily trend counts for managed tender actions."""

    date: str
    created: int
    resolved: int
    dismissed: int
    overdue: int


@dataclass(frozen=True)
class TenderActionTrendResult:
    """Trend result for managed tender actions."""

    start_date: str
    end_date: str
    interval: str
    points: list[TenderActionTrendPoint]


@dataclass(frozen=True)
class TenderActionAuditEvent:
    """Immutable audit event for a managed tender action."""

    audit_event_id: str
    action_id: str
    tender_reference: str
    event_type: str
    performed_by: str | None
    performed_role: str | None
    created_at: str
    sequence: int
    payload: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class TenderActionAuditTimeline:
    """Ordered audit timeline for a managed tender action."""

    action_id: str
    tender_reference: str
    events: list[TenderActionAuditEvent]


@dataclass(frozen=True)
class TenderSLAPolicy:
    """SLA policy selected from action type and priority."""

    policy_id: str
    action_type: TenderActionType | None
    priority: TenderActionPriority
    target_hours: int
    warning_hours_before: int
    max_escalation_level: int
    enabled: bool


@dataclass(frozen=True)
class TenderActionSLA:
    """Persisted SLA state for one managed tender action."""

    action_id: str
    tender_reference: str
    priority: TenderActionPriority
    action_type: TenderActionType
    sla_policy_id: str
    created_at: str
    due_at: str
    status: TenderSLAStatus
    breached_at: str | None
    completed_at: str | None
    remaining_seconds: int
    elapsed_seconds: int
    escalation_level: int


@dataclass(frozen=True)
class TenderSLAEscalationEvent:
    """Append-only SLA escalation event."""

    event_id: str
    action_id: str
    tender_reference: str
    previous_level: int
    new_level: int
    reason: str
    created_at: str
    performed_by: str | None


@dataclass(frozen=True)
class TenderSLASummary:
    """Aggregated SLA metrics for managed tender actions."""

    total_sla_records: int
    healthy: int
    warning: int
    breached: int
    completed: int
    average_remaining_hours: float | None
    average_overdue_hours: float | None
    highest_escalation_level: int
