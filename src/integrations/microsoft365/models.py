"""Models for EVA Microsoft 365 integrations."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any


class GraphAuthMode(str, Enum):
    """Supported Microsoft Graph OAuth flows."""

    CLIENT_CREDENTIALS = "client_credentials"
    AUTHORIZATION_CODE = "authorization_code"
    REFRESH_TOKEN = "refresh_token"


class ExternalAuditEventType(str, Enum):
    """Auditable Microsoft 365 integration actions."""

    TOKEN_REFRESHED = "token_refreshed"
    EMAIL_SENT = "email_sent"
    EMAIL_RECEIVED = "email_received"
    FILE_UPLOADED = "file_uploaded"
    TEAMS_NOTIFICATION_SENT = "teams_notification_sent"
    GRAPH_SUBSCRIPTION_CREATED = "graph_subscription_created"
    SCHEDULER_EXECUTION = "scheduler_execution"
    CONFIG_UPDATED = "config_updated"


class ProcurementEmailClassification(str, Enum):
    """Rule-based incoming procurement email classes."""

    SUPPLIER_RESPONSE = "supplier_response"
    SUPPLIER_QUESTION = "supplier_question"
    UPDATED_QUOTATION = "updated_quotation"
    CLARIFICATION = "clarification"
    NON_PROCUREMENT = "non_procurement"


class GraphNotificationProcessingStatus(str, Enum):
    """Processing state for incoming Microsoft Graph webhook notifications."""

    RECEIVED = "received"
    DUPLICATE = "duplicate"
    REJECTED = "rejected"
    MALFORMED = "malformed"
    PENDING_EMAIL_RETRIEVAL = "pending_email_retrieval"


@dataclass(frozen=True)
class GraphCredentials:
    """Microsoft Graph tenant/application credentials.

    Secrets are intentionally represented in memory only. Repositories should
    store encrypted or environment-managed values in production.
    """

    tenant_id: str
    client_id: str
    client_secret: str | None = None
    scopes: tuple[str, ...] = ("https://graph.microsoft.com/.default",)
    redirect_uri: str | None = None


@dataclass(frozen=True)
class GraphToken:
    """OAuth token returned by Microsoft identity platform."""

    access_token: str
    token_type: str = "Bearer"
    expires_at: float = 0
    refresh_token: str | None = None
    scopes: tuple[str, ...] = field(default_factory=tuple)

    def is_expired(self, *, now: float, skew_seconds: int = 60) -> bool:
        """Return true when the token should be refreshed."""

        return self.expires_at <= now + skew_seconds


@dataclass(frozen=True)
class GraphRequest:
    """Serializable Graph request description."""

    method: str
    path: str
    json_body: dict[str, Any] | None = None
    headers: dict[str, str] = field(default_factory=dict)
    query: dict[str, str] = field(default_factory=dict)
    binary_body: bytes | None = None
    content_type: str | None = None


@dataclass(frozen=True)
class GraphResponse:
    """Graph response returned by a transport."""

    status_code: int
    data: dict[str, Any] | list[Any] | None = None
    headers: dict[str, str] = field(default_factory=dict)
    text: str = ""


@dataclass(frozen=True)
class EmailAttachmentContent:
    """Attachment to send through Outlook."""

    filename: str
    content_bytes: bytes
    content_type: str = "application/octet-stream"


@dataclass(frozen=True)
class ProcurementEmailRequest:
    """Procurement email request."""

    to: tuple[str, ...]
    subject: str
    html_body: str
    tender_reference: str
    cc: tuple[str, ...] = field(default_factory=tuple)
    attachments: tuple[EmailAttachmentContent, ...] = field(default_factory=tuple)
    save_to_sent_items: bool = True


@dataclass(frozen=True)
class SentEmailResult:
    """Result of an Outlook send operation."""

    tender_reference: str
    subject: str
    recipients: tuple[str, ...]
    graph_status_code: int
    audit_event_id: str | None = None


@dataclass(frozen=True)
class IncomingGraphEmail:
    """Normalized message from Microsoft Graph."""

    message_id: str
    sender: str
    subject: str
    body_preview: str
    received_at: str | None
    tender_reference: str | None
    has_attachments: bool
    attachment_names: tuple[str, ...] = field(default_factory=tuple)
    classification: ProcurementEmailClassification = ProcurementEmailClassification.NON_PROCUREMENT


@dataclass(frozen=True)
class InboxSyncResult:
    """Incoming mailbox synchronization result."""

    scanned_count: int
    procurement_count: int
    ignored_count: int
    messages: tuple[IncomingGraphEmail, ...]


@dataclass(frozen=True)
class SharePointUploadRequest:
    """Request to upload a procurement document to SharePoint or OneDrive."""

    drive_id: str
    folder_path: str
    filename: str
    content_bytes: bytes
    content_type: str
    tender_reference: str
    conflict_behavior: str = "rename"


@dataclass(frozen=True)
class FileUploadResult:
    """Result of a SharePoint/OneDrive upload."""

    tender_reference: str
    filename: str
    drive_item_id: str | None
    web_url: str | None
    version: str | None
    graph_status_code: int
    audit_event_id: str | None = None


@dataclass(frozen=True)
class TeamsNotificationRequest:
    """Request to post a Teams channel notification."""

    team_id: str
    channel_id: str
    title: str
    message: str
    tender_reference: str | None = None
    facts: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class TeamsNotificationResult:
    """Teams notification result."""

    team_id: str
    channel_id: str
    graph_status_code: int
    audit_event_id: str | None = None


@dataclass(frozen=True)
class Microsoft365Configuration:
    """Enterprise Microsoft 365 integration configuration."""

    config_id: str
    tenant_id: str
    client_id: str
    graph_base_url: str = "https://graph.microsoft.com/v1.0"
    default_sender: str | None = None
    sharepoint_site_id: str | None = None
    default_drive_id: str | None = None
    teams_team_id: str | None = None
    teams_channel_id: str | None = None
    mail_templates: dict[str, str] = field(default_factory=dict)
    notification_settings: dict[str, Any] = field(default_factory=dict)
    updated_at: str = ""


@dataclass(frozen=True)
class ExternalAuditEvent:
    """Immutable audit event for external Microsoft 365 activity."""

    audit_event_id: str
    event_type: ExternalAuditEventType
    tender_reference: str | None
    actor: str | None
    created_at: str
    target: str
    status: str
    payload: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class ScheduledJob:
    """Simple scheduler job definition for future background execution."""

    job_id: str
    job_type: str
    schedule: str
    enabled: bool = True
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class SchedulerRunResult:
    """Result of a scheduler tick."""

    executed_jobs: tuple[str, ...]
    skipped_jobs: tuple[str, ...]
    audit_event_ids: tuple[str, ...]


@dataclass(frozen=True)
class MicrosoftGraphNotification:
    """Normalized Microsoft Graph change notification."""

    subscription_id: str
    client_state: str | None
    change_type: str
    resource: str
    message_resource_id: str | None
    tenant_id: str | None = None
    raw_payload: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class IncomingSupplierEmailNotification:
    """Persisted placeholder for supplier email notification intake."""

    notification_id: str
    dedupe_key: str
    subscription_id: str
    resource: str
    change_type: str
    message_resource_id: str | None
    status: GraphNotificationProcessingStatus
    received_at: str
    payload: dict[str, Any] = field(default_factory=dict)
    error_message: str | None = None


@dataclass(frozen=True)
class MicrosoftGraphWebhookResult:
    """Result of processing a Graph webhook payload."""

    accepted_count: int
    duplicate_count: int
    rejected_count: int
    notification_ids: tuple[str, ...]
