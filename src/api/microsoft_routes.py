"""Microsoft 365 connection."""

from __future__ import annotations

import base64
import urllib.parse

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import JSONResponse, Response

from src.auth import AuthenticatedPrincipal, Permission, require_permission
from src.integrations.microsoft365 import (
    EmailAttachmentContent,
    external_audit_event_to_dict,
    ExternalAuditService,
    microsoft365_configuration_to_dict,
    Microsoft365Configuration,
    Microsoft365ConfigurationService,
    Microsoft365SchedulerService,
    MicrosoftGraphWebhookError,
    MicrosoftGraphWebhookService,
    OutlookEmailService,
    ProcurementEmailRequest,
    ScheduledJob,
    SharePointDocumentService,
    SharePointUploadRequest,
    TeamsNotificationRequest,
    TeamsNotificationService,
)
from src.integrations.microsoft365.outlook import IncomingMailSyncService

from .dependencies import (
    get_external_audit_service,
    get_incoming_mail_sync_service,
    get_microsoft365_configuration_service,
    get_microsoft365_scheduler_service,
    get_microsoft_graph_webhook_service,
    get_outlook_email_service,
    get_sharepoint_document_service,
    get_teams_notification_service,
)
from .route_helpers import to_jsonable
from .schemas import (
    EVAAPIResponse,
    Microsoft365ConfigurationPayload,
    Microsoft365EmailPayload,
    Microsoft365InboxSyncPayload,
    Microsoft365SchedulerJobPayload,
    Microsoft365SharePointUploadPayload,
    Microsoft365TeamsNotificationPayload,
)

# Reachable without a session: see routes.py.
public_router = APIRouter()
router = APIRouter()


@router.get(
    "/integrations/microsoft365/configuration",
    response_model=EVAAPIResponse,
    dependencies=[Depends(require_permission(Permission.ADMIN_ACCESS))],
)
def get_microsoft365_configuration(
    service: Microsoft365ConfigurationService = Depends(
        get_microsoft365_configuration_service
    ),
) -> EVAAPIResponse:
    """Return the active non-secret Microsoft 365 configuration."""

    configuration = service.get_configuration()
    return EVAAPIResponse(
        status="ok",
        data={
            "configuration": (
                microsoft365_configuration_to_dict(configuration)
                if configuration
                else None
            )
        },
    )


@router.post("/integrations/microsoft365/configuration", response_model=EVAAPIResponse)
def save_microsoft365_configuration(
    request: Microsoft365ConfigurationPayload,
    _principal: AuthenticatedPrincipal = Depends(
        require_permission(Permission.ADMIN_ACCESS)
    ),
    service: Microsoft365ConfigurationService = Depends(
        get_microsoft365_configuration_service
    ),
) -> EVAAPIResponse:
    """Save non-secret Microsoft 365 integration configuration."""

    configuration = service.save_configuration(
        Microsoft365Configuration(
            config_id=request.config_id,
            tenant_id=request.tenant_id,
            client_id=request.client_id,
            graph_base_url=request.graph_base_url,
            default_sender=request.default_sender,
            sharepoint_site_id=request.sharepoint_site_id,
            default_drive_id=request.default_drive_id,
            teams_team_id=request.teams_team_id,
            teams_channel_id=request.teams_channel_id,
            mail_templates=request.mail_templates,
            notification_settings=request.notification_settings,
        )
    )
    return EVAAPIResponse(
        status="ok",
        data={"configuration": microsoft365_configuration_to_dict(configuration)},
    )


@public_router.post("/integrations/microsoft365/graph/notifications")
async def receive_microsoft_graph_notifications(
    request: Request,
    validation_token: str | None = Query(default=None, alias="validationToken"),
    service: MicrosoftGraphWebhookService = Depends(get_microsoft_graph_webhook_service),
) -> Response:
    """Receive Microsoft Graph Outlook change notifications."""

    if validation_token is not None:
        decoded = urllib.parse.unquote(validation_token)
        return Response(content=decoded, media_type="text/plain", status_code=200)

    try:
        payload = await request.json()
    except Exception as exc:
        raise HTTPException(status_code=400, detail="Notification payload must be valid JSON.") from exc
    if not isinstance(payload, dict):
        raise HTTPException(status_code=400, detail="Notification payload must be a JSON object.")

    try:
        result = service.process_payload(payload)
    except MicrosoftGraphWebhookError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    if result.rejected_count and result.accepted_count == 0 and result.duplicate_count == 0:
        raise HTTPException(status_code=403, detail="Invalid Microsoft Graph clientState.")

    return JSONResponse(
        status_code=202,
        content={
            "status": "ok",
            "data": {
                "accepted_count": result.accepted_count,
                "duplicate_count": result.duplicate_count,
                "rejected_count": result.rejected_count,
                "notification_ids": list(result.notification_ids),
            },
        },
    )


@router.post("/integrations/microsoft365/outlook/send-email", response_model=EVAAPIResponse)
def send_microsoft365_procurement_email(
    request: Microsoft365EmailPayload,
    _principal: AuthenticatedPrincipal = Depends(
        require_permission(Permission.ADMIN_ACCESS)
    ),
    service: OutlookEmailService = Depends(get_outlook_email_service),
) -> EVAAPIResponse:
    """Send a procurement email through Outlook/Microsoft Graph."""

    try:
        attachments = tuple(
            EmailAttachmentContent(
                filename=item.filename,
                content_bytes=base64.b64decode(item.content_base64),
                content_type=item.content_type,
            )
            for item in request.attachments
        )
    except Exception as exc:
        raise HTTPException(status_code=400, detail="Attachment content_base64 is invalid.") from exc
    result = service.send_procurement_email(
        ProcurementEmailRequest(
            to=tuple(request.to),
            cc=tuple(request.cc),
            subject=request.subject,
            html_body=request.html_body,
            tender_reference=request.tender_reference,
            attachments=attachments,
        )
    )
    return EVAAPIResponse(status="ok", data={"email": to_jsonable(result)})


@router.post("/integrations/microsoft365/outlook/sync-inbox", response_model=EVAAPIResponse)
def sync_microsoft365_inbox(
    request: Microsoft365InboxSyncPayload,
    _principal: AuthenticatedPrincipal = Depends(
        require_permission(Permission.ADMIN_ACCESS)
    ),
    service: IncomingMailSyncService = Depends(get_incoming_mail_sync_service),
) -> EVAAPIResponse:
    """Poll the procurement mailbox and classify incoming messages."""

    result = service.poll_inbox(top=request.top)
    return EVAAPIResponse(status="ok", data={"sync_result": to_jsonable(result)})


@router.post("/integrations/microsoft365/sharepoint/upload", response_model=EVAAPIResponse)
def upload_microsoft365_sharepoint_document(
    request: Microsoft365SharePointUploadPayload,
    _principal: AuthenticatedPrincipal = Depends(
        require_permission(Permission.ADMIN_ACCESS)
    ),
    service: SharePointDocumentService = Depends(get_sharepoint_document_service),
) -> EVAAPIResponse:
    """Upload a procurement document to SharePoint or OneDrive drive storage."""

    try:
        content = base64.b64decode(request.content_base64)
    except Exception as exc:
        raise HTTPException(status_code=400, detail="content_base64 is invalid.") from exc
    result = service.upload_document(
        SharePointUploadRequest(
            drive_id=request.drive_id,
            folder_path=request.folder_path,
            filename=request.filename,
            content_bytes=content,
            content_type=request.content_type,
            tender_reference=request.tender_reference,
            conflict_behavior=request.conflict_behavior,
        )
    )
    return EVAAPIResponse(status="ok", data={"upload": to_jsonable(result)})


@router.post("/integrations/microsoft365/teams/notify", response_model=EVAAPIResponse)
def send_microsoft365_teams_notification(
    request: Microsoft365TeamsNotificationPayload,
    _principal: AuthenticatedPrincipal = Depends(
        require_permission(Permission.ADMIN_ACCESS)
    ),
    service: TeamsNotificationService = Depends(get_teams_notification_service),
) -> EVAAPIResponse:
    """Send a procurement notification to Microsoft Teams."""

    result = service.send_notification(
        TeamsNotificationRequest(
            team_id=request.team_id,
            channel_id=request.channel_id,
            title=request.title,
            message=request.message,
            tender_reference=request.tender_reference,
            facts=request.facts,
        )
    )
    return EVAAPIResponse(status="ok", data={"notification": to_jsonable(result)})


@router.post("/integrations/microsoft365/scheduler/jobs", response_model=EVAAPIResponse)
def register_microsoft365_scheduler_job(
    request: Microsoft365SchedulerJobPayload,
    _principal: AuthenticatedPrincipal = Depends(
        require_permission(Permission.ADMIN_ACCESS)
    ),
    service: Microsoft365SchedulerService = Depends(
        get_microsoft365_scheduler_service
    ),
) -> EVAAPIResponse:
    """Register a Microsoft 365 integration scheduler job."""

    job = ScheduledJob(
        job_id=request.job_id,
        job_type=request.job_type,
        schedule=request.schedule,
        enabled=request.enabled,
        metadata=request.metadata,
    )
    service.register_job(job)
    return EVAAPIResponse(status="ok", data={"job": to_jsonable(job)})


@router.post("/integrations/microsoft365/scheduler/run", response_model=EVAAPIResponse)
def run_microsoft365_scheduler(
    _principal: AuthenticatedPrincipal = Depends(
        require_permission(Permission.ADMIN_ACCESS)
    ),
    service: Microsoft365SchedulerService = Depends(
        get_microsoft365_scheduler_service
    ),
) -> EVAAPIResponse:
    """Run due Microsoft 365 scheduler hooks explicitly."""

    result = service.run_due_jobs()
    return EVAAPIResponse(status="ok", data={"scheduler": to_jsonable(result)})


@router.get(
    "/integrations/microsoft365/audit",
    response_model=EVAAPIResponse,
    dependencies=[Depends(require_permission(Permission.ADMIN_ACCESS))],
)
def list_microsoft365_external_audit_events(
    tender_reference: str | None = Query(default=None),
    event_type: str | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    service: ExternalAuditService = Depends(get_external_audit_service),
) -> EVAAPIResponse:
    """List Microsoft 365 external action audit events."""

    events = service.list_events(
        tender_reference=tender_reference,
        event_type=event_type,
        limit=limit,
        offset=offset,
    )
    return EVAAPIResponse(
        status="ok",
        data={"events": [external_audit_event_to_dict(event) for event in events]},
    )
