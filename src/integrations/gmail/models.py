"""Models for Gmail OAuth integration."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


GMAIL_READONLY_SCOPE = "https://www.googleapis.com/auth/gmail.readonly"


@dataclass(frozen=True)
class GoogleOAuthCredentials:
    """Google OAuth client configuration."""

    client_id: str
    client_secret: str
    redirect_uri: str
    scopes: tuple[str, ...] = (GMAIL_READONLY_SCOPE,)


@dataclass(frozen=True)
class GoogleOAuthState:
    """Stored OAuth state challenge."""

    state_id: str
    state_hash: str
    created_at: str
    expires_at: str
    used_at: str | None = None


@dataclass(frozen=True)
class GmailOAuthToken:
    """Persisted Gmail delegated OAuth token metadata."""

    token_id: str
    refresh_token: str
    scope: str
    token_type: str
    created_at: str
    updated_at: str
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class GoogleOAuthTokenResponse:
    """Token response returned by Google OAuth."""

    access_token: str
    refresh_token: str | None
    scope: str
    token_type: str
    expires_in: int | None = None
    raw_response: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class GmailMessageReference:
    """Message reference returned by Gmail message listing."""

    message_id: str
    thread_id: str | None = None


@dataclass(frozen=True)
class GmailMessageSummary:
    """Read-only Gmail message metadata for inbox display."""

    message_id: str
    thread_id: str | None
    sender: str
    subject: str
    received_date: str
    snippet: str


@dataclass(frozen=True)
class GmailInboxResult:
    """Result returned by Gmail inbox reads."""

    messages: list[GmailMessageSummary]


@dataclass(frozen=True)
class GmailAttachmentMetadata:
    """Attachment metadata returned without downloading attachment bytes."""

    attachment_id: str | None
    filename: str
    mime_type: str
    estimated_size: int | None = None


@dataclass(frozen=True)
class GmailFullMessage:
    """Parsed Gmail message content and metadata."""

    message_id: str
    thread_id: str | None
    sender: str
    recipients: list[str]
    cc: list[str]
    subject: str
    received_date: str
    snippet: str
    plain_text_body: str
    html_body: str
    attachments: list[GmailAttachmentMetadata]


@dataclass(frozen=True)
class GmailSupplierEmailClassification:
    """Deterministic supplier-email classification result."""

    message_id: str
    is_supplier_email: bool
    confidence: float
    matched_rules: list[str]
    matched_keywords: list[str]


@dataclass(frozen=True)
class GmailAttachmentDownload:
    """Downloaded Gmail attachment bytes and safe response metadata."""

    message_id: str
    attachment_id: str
    filename: str
    mime_type: str
    content: bytes
    size_bytes: int


@dataclass(frozen=True)
class GmailDocumentExtractionResult:
    """Normalized text extraction result for a downloaded Gmail attachment."""

    message_id: str
    attachment_id: str
    filename: str
    mime_type: str
    detected_document_type: str
    extracted_text: str
    page_count: int | None = None
    sheet_names: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    extraction_status: str = "completed"


@dataclass(frozen=True)
class GmailSupplierResponseField:
    """One deterministic supplier-response field extraction."""

    field: str
    value: Any
    confidence: float
    source_type: str
    source_attachment_id: str | None
    evidence: str


@dataclass(frozen=True)
class GmailSupplierResponseSource:
    """Source used for supplier response extraction."""

    source_type: str
    attachment_id: str | None
    filename: str | None
    mime_type: str | None
    extraction_status: str | None
    warning_count: int = 0


@dataclass(frozen=True)
class GmailSupplierResponseExtraction:
    """Persisted deterministic supplier response extraction result."""

    response_id: str
    message_id: str
    supplier_classification: GmailSupplierEmailClassification
    extracted_fields: list[GmailSupplierResponseField]
    missing_fields: list[str]
    warnings: list[str]
    extraction_status: str
    created_at: str
    source_message_id: str
    source_attachment_ids: list[str] = field(default_factory=list)
    sources: list[GmailSupplierResponseSource] = field(default_factory=list)
    tender_resolution_status: str | None = None
    resolved_tender_reference: str | None = None
    tender_resolution_evidence: list[str] = field(default_factory=list)
    tender_resolution_warnings: list[str] = field(default_factory=list)
    candidate_tender_references: list[str] = field(default_factory=list)
    requires_human_tender_assignment: bool = False
    processing_run_id: str | None = None
    manual_assignment: dict[str, Any] | None = None
    # When the mailbox received it. Missing from older records.
    received_at: str | None = None


@dataclass(frozen=True)
class GmailSupplierEvaluationCriterionResult:
    """Deterministic result for one Gmail supplier-response evaluation criterion."""

    criterion_id: str
    criterion_name: str
    criterion_type: str
    weight: float
    raw_value: Any
    score: float
    maximum_score: float
    passed: bool
    mandatory: bool
    evidence_field: str | None
    explanation: str


@dataclass(frozen=True)
class GmailSupplierResponseEvaluation:
    """Persisted deterministic Gmail supplier-response evaluation."""

    evaluation_id: str
    response_id: str
    message_id: str
    supplier_name: str | None
    supplier_email: str | None
    tender_reference: str | None
    criterion_results: list[GmailSupplierEvaluationCriterionResult]
    total_score: float
    maximum_score: float
    normalized_score: float
    mandatory_failures: list[str]
    missing_information: list[str]
    warnings: list[str]
    evaluation_status: str
    matrix_id: str
    matrix_version: str
    configuration_hash: str
    evaluated_at: str
    created_at: str
    updated_at: str


@dataclass(frozen=True)
class GmailRankedSupplier:
    """One ranked supplier in a deterministic Gmail supplier comparison."""

    rank: int
    evaluation_id: str
    response_id: str
    supplier_name: str | None
    supplier_email: str | None
    normalized_score: float
    mandatory_failure_count: int
    total_price: float | None
    currency: str | None
    delivery_days: float | None
    warranty_months: float | None
    response_completeness_score: float | None
    ranking_reason: str


@dataclass(frozen=True)
class GmailSupplierComparison:
    """Persisted deterministic comparison of Gmail supplier evaluations."""

    comparison_id: str
    tender_reference: str | None
    evaluation_ids: list[str]
    evaluation_source_hash: str | None
    ranked_suppliers: list[GmailRankedSupplier]
    winner: GmailRankedSupplier | None
    ranking_reason: str
    comparison_warnings: list[str]
    comparison_timestamp: str
    created_at: str
    updated_at: str


@dataclass(frozen=True)
class GmailAwardRecommendation:
    """Deterministic award recommendation from persisted Gmail comparison data."""

    recommendation_id: str
    comparison_id: str
    tender_reference: str | None
    recommended_supplier: str | None
    recommended_evaluation_id: str | None
    recommendation_status: str
    recommendation_summary: str
    recommendation_reasons: list[str]
    recommendation_warnings: list[str]
    blocked_reasons: list[str]
    requires_human_validation: bool
    created_at: str
    updated_at: str


@dataclass(frozen=True)
class GmailInboxProcessingStage:
    """One persisted stage in a Gmail inbox processing message."""

    processing_stage_id: str
    processing_message_id: str
    stage_name: str
    stage_status: str
    warning_count: int
    safe_error: str | None
    started_at: str
    completed_at: str | None


@dataclass(frozen=True)
class GmailInboxProcessingMessageResult:
    """Message-level result for the deterministic Gmail processing pipeline."""

    processing_message_id: str
    processing_run_id: str
    processing_identity: str
    message_id: str
    processing_status: str
    completed_stages: list[str]
    skipped_stages: list[str]
    failed_stage: str | None
    response_id: str | None
    evaluation_id: str | None
    tender_reference: str | None
    warnings: list[str]
    safe_error: str | None
    started_at: str
    completed_at: str | None
    created_at: str
    updated_at: str


@dataclass(frozen=True)
class GmailInboxProcessingTenderResult:
    """Tender-level comparison and recommendation result for one run."""

    tender_reference: str
    evaluation_ids: list[str]
    comparison_id: str | None
    recommendation_id: str | None
    recommendation_status: str | None
    warnings: list[str]
    safe_error: str | None


@dataclass(frozen=True)
class GmailInboxProcessingRun:
    """Persisted run for deterministic Gmail inbox processing."""

    processing_run_id: str
    request: dict[str, Any]
    processing_status: str
    requested_message_count: int
    discovered_message_count: int
    processed_message_count: int
    skipped_message_count: int
    failed_message_count: int
    dry_run: bool
    message_results: list[GmailInboxProcessingMessageResult]
    tender_results: list[GmailInboxProcessingTenderResult]
    run_warnings: list[str]
    started_at: str
    completed_at: str | None
    created_at: str
    updated_at: str


@dataclass(frozen=True)
class GmailWatchState:
    """Persisted Gmail watch cursor for one mailbox account."""

    account_identity: str
    email_address: str | None
    topic_name: str
    label_ids: list[str]
    history_id: str
    expiration: str
    active: bool
    created_at: str
    updated_at: str


@dataclass(frozen=True)
class GmailPubSubNotification:
    """Persisted Gmail Pub/Sub push notification."""

    notification_id: str
    dedupe_key: str
    account_identity: str
    email_address: str | None
    pubsub_message_id: str
    publish_time: str | None
    subscription: str | None
    history_id: str
    status: str
    processing_run_id: str | None
    safe_error: str | None
    received_at: str
    updated_at: str
    attempt_count: int = 0
    last_attempt_at: str | None = None
    next_retry_at: str | None = None
    payload: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class GmailHistoryMessage:
    """One message discovered from Gmail History API."""

    message_id: str
    thread_id: str | None = None


@dataclass(frozen=True)
class GmailHistoryResult:
    """Parsed Gmail History API result."""

    account_identity: str
    start_history_id: str
    latest_history_id: str
    messages: list[GmailHistoryMessage]
    warnings: list[str] = field(default_factory=list)
