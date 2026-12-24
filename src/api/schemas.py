"""FastAPI schemas for EVA endpoints."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


class EVATextRequest(BaseModel):
    """Simple text input for EVA service endpoints."""

    text: str = Field(..., min_length=1, description="Purchasing need or tender text")


class EVARunRequest(BaseModel):
    """Unified orchestration input for EVA workflow routing."""

    text: str = Field(..., min_length=1, description="Purchasing need or tender text")
    operation: str | None = Field(
        default=None,
        description=(
            "Optional operation: purchasing_need_analysis, "
            "specification_generation, supplier_comparison, or "
            "recommendation_generation"
        ),
    )
    require_validation: bool = Field(
        default=False,
        description="When true, create a pending human validation record",
    )
    validation_type: str | None = Field(
        default=None,
        description="Optional validation type; defaults to the routed operation",
    )
    requested_by: str | None = Field(
        default=None,
        description="User or role requesting human validation",
    )


class RunCleanupRequest(BaseModel):
    """Internal-only request body for explicit orchestration history cleanup."""

    older_than_days: int = Field(
        default=90,
        description="Delete runs older than this many days when dry_run is false",
    )
    statuses: list[str] = Field(
        default_factory=lambda: ["completed", "failed"],
        description="Run statuses eligible for cleanup; started is not allowed",
    )
    dry_run: bool = Field(
        default=True,
        description="When true, report matches without deleting records",
    )


class EVACentralWorkflowStartRequest(BaseModel):
    """Request body for starting the central shared-state workflow."""

    procurement_project_id: str | None = Field(default=None)
    tender_reference: str | None = Field(default=None)
    metadata: dict[str, Any] = Field(default_factory=dict)
    run_until_checkpoint: bool = Field(default=True)


class EVACentralWorkflowResumeRequest(BaseModel):
    """Request body for resuming a central shared-state workflow."""

    updates: dict[str, Any] = Field(default_factory=dict)
    human_action: dict[str, Any] | None = Field(default=None)


class EmailAttachmentPayload(BaseModel):
    """Attachment payload for supplier pipeline sample emails."""

    filename: str = Field(..., min_length=1, description="Attachment filename")
    content_type: str | None = Field(default=None, description="MIME content type")
    size_bytes: int | None = Field(default=None, ge=0, description="Attachment size")


class EmailMessagePayload(BaseModel):
    """Email payload accepted by the rule-based supplier pipeline."""

    message_id: str = Field(..., min_length=1, description="Email message ID")
    sender: str = Field(..., min_length=1, description="Email sender")
    recipients: list[str] = Field(default_factory=list, description="Recipients")
    subject: str = Field(default="", description="Email subject")
    body: str = Field(default="", description="Plain-text body")
    received_at: str | None = Field(default=None, description="Received timestamp")
    attachments: list[EmailAttachmentPayload] = Field(default_factory=list)
    headers: dict[str, str] = Field(default_factory=dict)


class SupplierPipelineRequest(BaseModel):
    """Request body for the rule-based supplier intake pipeline."""

    emails: list[EmailMessagePayload] = Field(
        ...,
        min_length=1,
        description="Sample email messages to scan and evaluate",
    )
    require_validation: bool = Field(
        default=False,
        description="When true, create a pending human validation record",
    )
    validation_type: str | None = Field(
        default=None,
        description=(
            "Optional validation type; defaults to supplier_award_recommendation"
        ),
    )
    requested_by: str | None = Field(
        default=None,
        description="User or role requesting human validation",
    )


class SupplierAwardDecisionPayload(BaseModel):
    """Request body for recording a final supplier award decision."""

    validation_id: str = Field(..., min_length=1, description="Validation record ID")
    pipeline_run_id: str | None = Field(
        default=None,
        description="Optional supplier pipeline run linked to the validation",
    )
    selected_supplier_name: str | None = Field(
        default=None,
        description="Supplier selected by the human decision-maker",
    )
    selected_supplier_email: str | None = Field(
        default=None,
        description="Selected supplier contact email",
    )
    tender_reference: str | None = Field(
        default=None,
        description="Tender reference linked to the decision",
    )
    decided_by: str = Field(..., min_length=1, description="Human decision-maker")
    decision_status: str = Field(
        ...,
        description=(
            "One of awarded, negotiation_required, rejected, tender_relaunched, "
            "cancelled"
        ),
    )
    comments: str = Field(default="", description="Decision comments")
    metadata: dict[str, Any] = Field(default_factory=dict)


class GeneratedTenderPayload(BaseModel):
    """Request body for saving an EVA-generated specification as a tender."""

    tender_reference: str = Field(..., min_length=1, description="Tender reference")
    title: str = Field(..., min_length=1, description="Tender title")
    session_id: str | None = Field(
        default=None, description="Interview the specification comes from"
    )
    procurement_request: dict[str, Any] = Field(
        default_factory=dict,
        description="Structured procurement request captured by the assistant",
    )
    specification: dict[str, Any] = Field(
        default_factory=dict,
        description="Generated specification snapshot",
    )
    source_ids: list[str] = Field(default_factory=list, description="EVA source IDs")
    confidence_score: float | None = Field(
        default=None,
        ge=0,
        le=1,
        description="EVA confidence score when available",
    )
    requested_by: str | None = Field(default=None, description="Requesting user or role")
    metadata: dict[str, Any] = Field(default_factory=dict)


class AISectionReviewPayload(BaseModel):
    """Request body for section-level AI specification review decisions."""

    decision: str = Field(
        ...,
        description="One of approve, request_changes, or reject",
    )
    comments: str = Field(default="", description="Reviewer comments")
    reviewer_id: str | None = Field(
        default=None,
        description="Reviewer identity for local development; production auth should derive this",
    )


class LearningRejectionPayload(BaseModel):
    """Request body for rejecting a learning object."""

    rejection_reason: str = Field(..., min_length=1, description="Reason for rejection")
    reviewed_by: str | None = Field(default=None, description="Reviewer identity")


class Microsoft365ConfigurationPayload(BaseModel):
    """Non-secret Microsoft 365 configuration payload."""

    config_id: str = Field(default="default", min_length=1)
    tenant_id: str = Field(..., min_length=1)
    client_id: str = Field(..., min_length=1)
    graph_base_url: str = Field(default="https://graph.microsoft.com/v1.0")
    default_sender: str | None = None
    sharepoint_site_id: str | None = None
    default_drive_id: str | None = None
    teams_team_id: str | None = None
    teams_channel_id: str | None = None
    mail_templates: dict[str, str] = Field(default_factory=dict)
    notification_settings: dict[str, Any] = Field(default_factory=dict)


class Microsoft365EmailAttachmentPayload(BaseModel):
    """Attachment payload for Microsoft 365 outbound email."""

    filename: str = Field(..., min_length=1)
    content_base64: str = Field(..., min_length=1)
    content_type: str = Field(default="application/octet-stream")


class Microsoft365EmailPayload(BaseModel):
    """Request body for sending procurement email through Outlook."""

    to: list[str] = Field(..., min_length=1)
    subject: str = Field(..., min_length=1)
    html_body: str = Field(..., min_length=1)
    tender_reference: str = Field(..., min_length=1)
    cc: list[str] = Field(default_factory=list)
    attachments: list[Microsoft365EmailAttachmentPayload] = Field(default_factory=list)


class Microsoft365InboxSyncPayload(BaseModel):
    """Request body for polling incoming procurement emails."""

    top: int = Field(default=25, ge=1, le=100)


class Microsoft365SharePointUploadPayload(BaseModel):
    """Request body for uploading a document to SharePoint or OneDrive."""

    drive_id: str = Field(..., min_length=1)
    folder_path: str = Field(default="")
    filename: str = Field(..., min_length=1)
    content_base64: str = Field(..., min_length=1)
    content_type: str = Field(default="application/octet-stream")
    tender_reference: str = Field(..., min_length=1)
    conflict_behavior: str = Field(default="rename")


class Microsoft365TeamsNotificationPayload(BaseModel):
    """Request body for sending a Teams notification."""

    team_id: str = Field(..., min_length=1)
    channel_id: str = Field(..., min_length=1)
    title: str = Field(..., min_length=1)
    message: str = Field(..., min_length=1)
    tender_reference: str | None = None
    facts: dict[str, str] = Field(default_factory=dict)


class Microsoft365SchedulerJobPayload(BaseModel):
    """Request body for registering a scheduler job."""

    job_id: str = Field(..., min_length=1)
    job_type: str = Field(..., min_length=1)
    schedule: str = Field(..., min_length=1)
    enabled: bool = True
    metadata: dict[str, Any] = Field(default_factory=dict)


class GmailSupplierEvaluationRequest(BaseModel):
    """Optional deterministic matrix inputs for Gmail supplier response evaluation."""

    matrix_id: str | None = Field(default=None)
    matrix_version: str | None = Field(default=None)
    budget: float | None = Field(default=None, ge=0)
    currency: str | None = Field(default=None)
    maximum_price: float | None = Field(default=None, ge=0)
    maximum_delivery_days: float | None = Field(default=None, ge=0)
    minimum_warranty_months: float | None = Field(default=None, ge=0)
    required_incoterms: list[str] = Field(default_factory=list)
    required_country_of_origin: str | None = Field(default=None)
    mandatory_fields: list[str] = Field(default_factory=list)
    criterion_weights: dict[str, float] = Field(default_factory=dict)
    custom_criteria: list[dict[str, Any]] = Field(default_factory=list)


class GmailSupplierComparisonRequest(BaseModel):
    """Request body for deterministic Gmail supplier evaluation comparison."""

    tender_reference: str | None = Field(default=None, min_length=1)
    evaluation_ids: list[str] = Field(default_factory=list)


class GmailAwardRecommendationRequest(BaseModel):
    """Request body for deterministic Gmail award recommendation."""

    comparison_id: str = Field(..., min_length=1)


class GmailInboxProcessingRunRequest(BaseModel):
    """Request body for manual deterministic Gmail inbox processing."""

    message_ids: list[str] = Field(default_factory=list)
    query: str | None = Field(default=None)
    max_messages: int = Field(default=50, ge=1)
    tender_reference: str | None = Field(default=None)
    dry_run: bool = Field(default=False)
    force_reprocess: bool = Field(default=False)


class GmailSupplierResponseTenderAssignmentRequest(BaseModel):
    """Request body for manually assigning a Gmail supplier response to a tender."""

    tender_reference: str = Field(..., min_length=1)
    assigned_by: str = Field(..., min_length=1)
    reason: str | None = Field(default=None)


class TenderActionAssignPayload(BaseModel):
    """Request body for assigning a managed tender action."""

    assigned_to: str | None = Field(default=None, description="Assigned user")
    assigned_role: str | None = Field(default=None, description="Assigned role")


class TenderActionAcknowledgePayload(BaseModel):
    """Request body for acknowledging a managed tender action."""

    acknowledged_by: str = Field(..., min_length=1, description="Acknowledging user")


class TenderActionResolutionPayload(BaseModel):
    """Request body for resolving or dismissing a managed tender action."""

    resolution_note: str = Field(default="", description="Resolution or dismissal note")


class TenderActionReminderSyncPayload(BaseModel):
    """Request body for syncing managed action reminders."""

    upcoming_window_hours: int = Field(
        default=24,
        description="Generate upcoming reminders due within this many hours",
    )


class TenderActionReminderAcknowledgePayload(BaseModel):
    """Request body for acknowledging a reminder."""

    acknowledged_by: str = Field(..., min_length=1, description="Acknowledging user")


class TenderActionReminderDismissPayload(BaseModel):
    """Request body for dismissing a reminder."""

    dismissed_by: str = Field(..., min_length=1, description="Dismissing user")
    reason: str | None = Field(default=None, description="Optional dismissal reason")


class EVAAPIResponse(BaseModel):
    """Structured API response wrapper."""

    status: str
    data: dict[str, Any]


class HealthResponse(BaseModel):
    """Health endpoint response."""

    status: str
    service: str
    persistence: dict[str, Any] | None = None
    neo4j: dict[str, Any] | None = None
    configuration: dict[str, Any] | None = None


class ValidationRequestPayload(BaseModel):
    """Request body for creating a validation record."""

    target_id: str = Field(..., min_length=1, description="Workflow or response ID")
    validation_type: str = Field(
        ...,
        min_length=1,
        description="Type of validation requested",
    )
    requested_by: str | None = Field(
        default=None,
        description="User or role requesting validation",
    )
    summary: str = Field(default="", description="Short validation summary")
    eva_response: dict[str, Any] | None = Field(
        default=None,
        description="Optional EVA response snapshot to validate",
    )
    metadata: dict[str, Any] = Field(
        default_factory=dict,
        description="Additional validation metadata",
    )


class ValidationDecisionPayload(BaseModel):
    """Request body for recording a human validation decision."""

    status: str = Field(
        ...,
        description="One of pending, approved, changes_requested, rejected",
    )
    decided_by: str = Field(..., min_length=1, description="Human decision-maker")
    comments: str = Field(default="", description="Decision comments")
    changes_requested: list[str] = Field(
        default_factory=list,
        description="Requested changes when status is changes_requested",
    )
    metadata: dict[str, Any] = Field(
        default_factory=dict,
        description="Additional decision metadata",
    )
