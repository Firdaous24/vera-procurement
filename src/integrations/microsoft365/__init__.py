"""Microsoft 365 integration layer for EVA."""

from src.integrations.microsoft365.audit import (
    ExternalAuditService,
    SQLiteExternalAuditRepository,
    external_audit_event_to_dict,
)
from src.integrations.microsoft365.auth import (
    InMemoryTokenStorage,
    MicrosoftGraphAuthError,
    MicrosoftGraphAuthService,
)
from src.integrations.microsoft365.configuration import (
    Microsoft365ConfigurationService,
    SQLiteMicrosoft365ConfigurationRepository,
    microsoft365_configuration_to_dict,
)
from src.integrations.microsoft365.files import (
    OneDriveExportService,
    SharePointDocumentService,
)
from src.integrations.microsoft365.graph_client import (
    MicrosoftGraphClient,
    MicrosoftGraphError,
    MicrosoftGraphRateLimitError,
)
from src.integrations.microsoft365.models import (
    EmailAttachmentContent,
    ExternalAuditEvent,
    ExternalAuditEventType,
    FileUploadResult,
    GraphCredentials,
    GraphRequest,
    GraphResponse,
    GraphToken,
    GraphNotificationProcessingStatus,
    IncomingGraphEmail,
    IncomingSupplierEmailNotification,
    InboxSyncResult,
    Microsoft365Configuration,
    MicrosoftGraphNotification,
    MicrosoftGraphWebhookResult,
    ProcurementEmailClassification,
    ProcurementEmailRequest,
    ScheduledJob,
    SchedulerRunResult,
    SentEmailResult,
    SharePointUploadRequest,
    TeamsNotificationRequest,
    TeamsNotificationResult,
)
from src.integrations.microsoft365.webhooks import (
    MicrosoftGraphSupplierEmailClient,
    MicrosoftGraphWebhookError,
    MicrosoftGraphWebhookService,
    mark_notification_status,
    normalize_graph_notification,
    notification_dedupe_key,
)
from src.integrations.microsoft365.outlook import (
    IncomingMailSyncService,
    OutlookEmailService,
    classify_procurement_email,
    detect_tender_reference,
)
from src.integrations.microsoft365.scheduler import Microsoft365SchedulerService
from src.integrations.microsoft365.teams import TeamsNotificationService

__all__ = [
    "EmailAttachmentContent",
    "ExternalAuditEvent",
    "ExternalAuditEventType",
    "ExternalAuditService",
    "FileUploadResult",
    "GraphCredentials",
    "GraphRequest",
    "GraphResponse",
    "GraphToken",
    "GraphNotificationProcessingStatus",
    "InMemoryTokenStorage",
    "IncomingGraphEmail",
    "IncomingSupplierEmailNotification",
    "IncomingMailSyncService",
    "InboxSyncResult",
    "Microsoft365Configuration",
    "Microsoft365ConfigurationService",
    "Microsoft365SchedulerService",
    "MicrosoftGraphAuthError",
    "MicrosoftGraphAuthService",
    "MicrosoftGraphClient",
    "MicrosoftGraphError",
    "MicrosoftGraphNotification",
    "MicrosoftGraphRateLimitError",
    "MicrosoftGraphSupplierEmailClient",
    "MicrosoftGraphWebhookError",
    "MicrosoftGraphWebhookResult",
    "MicrosoftGraphWebhookService",
    "OneDriveExportService",
    "OutlookEmailService",
    "ProcurementEmailClassification",
    "ProcurementEmailRequest",
    "ScheduledJob",
    "SchedulerRunResult",
    "SentEmailResult",
    "SharePointDocumentService",
    "SharePointUploadRequest",
    "SQLiteExternalAuditRepository",
    "SQLiteMicrosoft365ConfigurationRepository",
    "TeamsNotificationRequest",
    "TeamsNotificationResult",
    "TeamsNotificationService",
    "classify_procurement_email",
    "detect_tender_reference",
    "external_audit_event_to_dict",
    "mark_notification_status",
    "microsoft365_configuration_to_dict",
    "normalize_graph_notification",
    "notification_dedupe_key",
]
