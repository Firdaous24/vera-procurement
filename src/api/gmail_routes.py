"""The connection to the mailbox and the reading of its messages."""

from __future__ import annotations

import logging
from json import JSONDecodeError

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, Request
from fastapi.responses import RedirectResponse, Response
from urllib.parse import urlsplit

from src.auth import AuthenticatedPrincipal, Permission, require_permission
from src.auth.dependencies import allowed_origins
from src.integrations.gmail import (
    GMAIL_INBOX_PROCESSING_RUN_STATUSES,
    gmail_attachment_content_disposition,
    gmail_document_extraction_result_to_dict,
    gmail_full_message_to_dict,
    gmail_inbox_processing_message_to_dict,
    gmail_inbox_processing_run_to_dict,
    gmail_inbox_processing_stage_to_dict,
    gmail_inbox_result_to_dict,
    gmail_pubsub_notification_to_dict,
    gmail_supplier_email_classification_to_dict,
    gmail_supplier_response_extraction_to_dict,
    gmail_watch_state_to_dict,
    GmailDocumentExtractionError,
    GmailDocumentExtractionResult,
    GmailDocumentExtractionService,
    GmailInboxProcessingConfigurationError,
    GmailInboxProcessingRequest,
    GmailInboxProcessingService,
    GmailMailboxError,
    GmailMailboxService,
    GmailOAuthError,
    GmailOAuthService,
    GmailPubSubOIDCService,
    GmailWatchConfigurationError,
    GmailWatchError,
    GmailWatchService,
    SupplierEmailClassifier,
    SupplierResponseExtractionService as GmailSupplierResponseExtractionService,
)
from src.persistence import (
    SQLiteGmailInboxProcessingRepository,
    SQLiteGmailSupplierResponseRepository,
)

from .dependencies import (
    get_gmail_document_extraction_service,
    get_gmail_inbox_processing_repository,
    get_gmail_inbox_processing_service,
    get_gmail_mailbox_service,
    get_gmail_oauth_service,
    get_gmail_pubsub_oidc_service,
    get_gmail_supplier_response_extraction_service,
    get_gmail_supplier_response_repository,
    get_gmail_watch_service,
    get_supplier_email_classifier,
)
from .route_helpers import pagination
from .schemas import EVAAPIResponse, GmailInboxProcessingRunRequest

logger = logging.getLogger(__name__)
# Reachable without a session: see routes.py.
public_router = APIRouter()
router = APIRouter()


def _safe_gmail_response_source_filename(filename: str, attachment_id: str) -> str:
    basename = (filename or "").replace("\\", "/").rsplit("/", 1)[-1].strip()
    sanitized = "".join(
        character
        if character.isalnum() or character in {".", "_", "-"}
        else "_"
        for character in basename
    ).strip("._ ")
    if sanitized:
        return sanitized[:180]
    token = "".join(
        character
        if character.isalnum() or character in {"_", "-"}
        else "_"
        for character in attachment_id
    ).strip("_") or "attachment"
    return f"gmail-attachment-{token}"[:180]


@router.get(
    "/integrations/gmail/oauth/authorize",
    dependencies=[Depends(require_permission(Permission.ADMIN_ACCESS))],
)
def authorize_gmail_oauth(
    service: GmailOAuthService = Depends(get_gmail_oauth_service),
) -> RedirectResponse:
    """Redirect the user to Google's Gmail OAuth authorization URL."""

    try:
        authorization_url, _state = service.authorization_url()
    except GmailOAuthError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return RedirectResponse(authorization_url, status_code=302)


@router.get(
    "/integrations/gmail/oauth/callback",
    dependencies=[Depends(require_permission(Permission.ADMIN_ACCESS))],
)
def gmail_oauth_callback(
    request: Request,
    code: str | None = Query(default=None),
    state: str | None = Query(default=None),
    service: GmailOAuthService = Depends(get_gmail_oauth_service),
) -> RedirectResponse:
    """Store the agreement given to Google, then go back to the connections page."""

    # Google sends no code when the person refuses.
    outcome = "refused"
    if code and state:
        try:
            service.handle_callback(code, state)
            outcome = "connected"
        except GmailOAuthError as exc:
            logger.warning("Gmail OAuth callback failed: %s", exc)
            outcome = "failed"
    return RedirectResponse(
        f"{_workspace_origin(request)}/admin/connections?gmail={outcome}", status_code=303
    )


def _workspace_origin(request: Request) -> str:
    """Return the address of the screens: the allowed one on the host in use."""

    origins = allowed_origins()
    same_host = (item for item in origins if urlsplit(item).hostname == request.url.hostname)
    return next(same_host, origins[0] if origins else "").rstrip("/")


@router.get(
    "/integrations/gmail/inbox",
    response_model=EVAAPIResponse,
    dependencies=[Depends(require_permission(Permission.ADMIN_ACCESS))],
)
def get_gmail_inbox(
    limit: int = Query(default=10, ge=1, le=100),
    query: str | None = Query(default=None),
    service: GmailMailboxService = Depends(get_gmail_mailbox_service),
) -> EVAAPIResponse:
    """Return recent Gmail inbox message metadata."""

    try:
        try:
            result = service.get_inbox(limit=limit, query=query)
        except TypeError:
            if query:
                raise
            result = service.get_inbox(limit=limit)
    except GmailMailboxError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return EVAAPIResponse(status="ok", data=gmail_inbox_result_to_dict(result))


@router.post("/integrations/gmail/watch", response_model=EVAAPIResponse)
def register_gmail_watch(
    _principal: AuthenticatedPrincipal = Depends(
        require_permission(Permission.ADMIN_ACCESS)
    ),
    service: GmailWatchService = Depends(get_gmail_watch_service),
) -> EVAAPIResponse:
    """Register Gmail users.watch for automatic Pub/Sub triggering."""

    try:
        state = service.register_watch()
    except (GmailWatchConfigurationError, GmailWatchError, GmailMailboxError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return EVAAPIResponse(status="ok", data=gmail_watch_state_to_dict(state))


@router.post("/integrations/gmail/watch/renew", response_model=EVAAPIResponse)
def renew_gmail_watch(
    _principal: AuthenticatedPrincipal = Depends(
        require_permission(Permission.ADMIN_ACCESS)
    ),
    service: GmailWatchService = Depends(get_gmail_watch_service),
) -> EVAAPIResponse:
    """Renew the Gmail watch when it is missing or close to expiration."""

    try:
        state = service.renew_watch_if_needed()
    except (GmailWatchConfigurationError, GmailWatchError, GmailMailboxError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return EVAAPIResponse(status="ok", data=gmail_watch_state_to_dict(state))


@public_router.post("/integrations/gmail/pubsub/notifications", response_model=EVAAPIResponse)
async def receive_gmail_pubsub_notification(
    request: Request,
    background_tasks: BackgroundTasks,
    service: GmailWatchService = Depends(get_gmail_watch_service),
    oidc_service: GmailPubSubOIDCService = Depends(get_gmail_pubsub_oidc_service),
) -> EVAAPIResponse:
    """Receive Gmail Pub/Sub push notifications and trigger processing."""

    try:
        oidc_service.verify_authorization_header(request.headers.get("Authorization"))
        payload = await request.json()
        if not isinstance(payload, dict):
            raise GmailWatchError("Pub/Sub notification payload must be a JSON object.")
        notification = service.receive_pubsub_notification(payload)
    except (GmailWatchConfigurationError, GmailWatchError, JSONDecodeError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if notification.status != "duplicate":
        background_tasks.add_task(service.process_notification, notification.notification_id)
    return EVAAPIResponse(status="ok", data=gmail_pubsub_notification_to_dict(notification))


@router.get("/integrations/gmail/pubsub/status", response_model=EVAAPIResponse)
def get_gmail_pubsub_status(
    _principal: AuthenticatedPrincipal = Depends(
        require_permission(Permission.ADMIN_ACCESS)
    ),
    service: GmailWatchService = Depends(get_gmail_watch_service),
) -> EVAAPIResponse:
    """Return safe Gmail Pub/Sub/watch operational status."""

    try:
        return EVAAPIResponse(status="ok", data=service.operational_status())
    except (GmailWatchConfigurationError, GmailWatchError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/integrations/gmail/inbox-processing-runs", response_model=EVAAPIResponse)
def create_gmail_inbox_processing_run(
    request: GmailInboxProcessingRunRequest,
    _principal: AuthenticatedPrincipal = Depends(
        require_permission(Permission.ADMIN_ACCESS)
    ),
    service: GmailInboxProcessingService = Depends(get_gmail_inbox_processing_service),
) -> EVAAPIResponse:
    """Manually trigger deterministic Gmail inbox processing."""

    try:
        run = service.process(
            GmailInboxProcessingRequest(
                message_ids=request.message_ids,
                query=request.query,
                max_messages=request.max_messages,
                tender_reference=request.tender_reference,
                dry_run=request.dry_run,
                force_reprocess=request.force_reprocess,
            )
        )
    except (GmailInboxProcessingConfigurationError, GmailMailboxError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return EVAAPIResponse(status="ok", data=gmail_inbox_processing_run_to_dict(run))


@router.get(
    "/integrations/gmail/inbox-processing-runs",
    response_model=EVAAPIResponse,
    dependencies=[Depends(require_permission(Permission.ADMIN_ACCESS))],
)
def list_gmail_inbox_processing_runs(
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    processing_status: str | None = Query(default=None),
    tender_reference: str | None = Query(default=None),
    repository: SQLiteGmailInboxProcessingRepository = Depends(
        get_gmail_inbox_processing_repository
    ),
) -> EVAAPIResponse:
    """List persisted Gmail inbox processing runs."""

    if (
        processing_status is not None
        and processing_status not in GMAIL_INBOX_PROCESSING_RUN_STATUSES
    ):
        raise HTTPException(status_code=400, detail="Invalid Gmail inbox processing status filter.")
    runs = repository.list_runs(
        limit=limit,
        offset=offset,
        processing_status=processing_status,
        tender_reference=tender_reference,
    )
    total = repository.count_runs(
        processing_status=processing_status,
        tender_reference=tender_reference,
    )
    return EVAAPIResponse(
        status="ok",
        data={
            "runs": [gmail_inbox_processing_run_to_dict(run) for run in runs],
            "pagination": pagination(limit, offset, len(runs), total),
        },
    )


@router.get(
    "/integrations/gmail/inbox-processing-runs/{processing_run_id}",
    response_model=EVAAPIResponse,
    dependencies=[Depends(require_permission(Permission.ADMIN_ACCESS))],
)
def get_gmail_inbox_processing_run(
    processing_run_id: str,
    repository: SQLiteGmailInboxProcessingRepository = Depends(
        get_gmail_inbox_processing_repository
    ),
) -> EVAAPIResponse:
    """Return one Gmail inbox processing run."""

    run = repository.get_run(processing_run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="Gmail inbox processing run not found.")
    return EVAAPIResponse(status="ok", data=gmail_inbox_processing_run_to_dict(run))


@router.get(
    "/integrations/gmail/messages/{message_id}/processing-history",
    response_model=EVAAPIResponse,
    dependencies=[Depends(require_permission(Permission.ADMIN_ACCESS))],
)
def get_gmail_message_processing_history(
    message_id: str,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    repository: SQLiteGmailInboxProcessingRepository = Depends(
        get_gmail_inbox_processing_repository
    ),
) -> EVAAPIResponse:
    """Return persisted processing history for one Gmail message."""

    messages = repository.list_messages_by_message_id(
        message_id,
        limit=limit,
        offset=offset,
    )
    total = repository.count_messages_by_message_id(message_id)
    if not messages and total == 0:
        raise HTTPException(status_code=404, detail="Gmail message processing history not found.")
    return EVAAPIResponse(
        status="ok",
        data={
            "message_id": message_id,
            "history": [
                {
                    **gmail_inbox_processing_message_to_dict(message),
                    "stages": [
                        gmail_inbox_processing_stage_to_dict(stage)
                        for stage in repository.list_stages_for_message(
                            message.processing_message_id
                        )
                    ],
                }
                for message in messages
            ],
            "pagination": pagination(limit, offset, len(messages), total),
        },
    )


@router.post(
    "/integrations/gmail/messages/{message_id}/supplier-response/extract",
    response_model=EVAAPIResponse,
)
def extract_gmail_supplier_response(
    message_id: str,
    _principal: AuthenticatedPrincipal = Depends(
        require_permission(Permission.SUPPLIER_EVALUATE)
    ),
    mailbox_service: GmailMailboxService = Depends(get_gmail_mailbox_service),
    classifier: SupplierEmailClassifier = Depends(get_supplier_email_classifier),
    document_extractor: GmailDocumentExtractionService = Depends(
        get_gmail_document_extraction_service
    ),
    response_extractor: GmailSupplierResponseExtractionService = Depends(
        get_gmail_supplier_response_extraction_service
    ),
    repository: SQLiteGmailSupplierResponseRepository = Depends(
        get_gmail_supplier_response_repository
    ),
) -> EVAAPIResponse:
    """Extract and persist one deterministic Gmail supplier response."""

    try:
        message = mailbox_service.get_full_message(message_id)
        classification = classifier.classify(message)
        attachment_extractions = []
        if (
            classification.is_supplier_email
            and classification.confidence
            >= response_extractor.config.supplier_confidence_threshold
        ):
            processed_count = 0
            for attachment in message.attachments:
                if processed_count >= response_extractor.config.max_attachments_per_response:
                    break
                if not attachment.attachment_id:
                    continue
                processed_count += 1
                try:
                    download = mailbox_service.download_attachment(
                        message.message_id,
                        attachment.attachment_id,
                    )
                    attachment_extractions.append(document_extractor.extract(download))
                except (GmailMailboxError, GmailDocumentExtractionError):
                    attachment_extractions.append(
                        GmailDocumentExtractionResult(
                            message_id=message.message_id,
                            attachment_id=attachment.attachment_id,
                            filename=_safe_gmail_response_source_filename(
                                attachment.filename,
                                attachment.attachment_id,
                            ),
                            mime_type=attachment.mime_type or "application/octet-stream",
                            detected_document_type="unsupported",
                            extracted_text="",
                            warnings=["Attachment could not be processed safely and was skipped."],
                            extraction_status="failed",
                        )
                    )
        result = response_extractor.build_response(
            message,
            classification,
            attachment_extractions,
        )
        if result.extraction_status != "rejected_non_supplier":
            result = repository.save_response(result)
    except GmailMailboxError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return EVAAPIResponse(
        status="ok",
        data=gmail_supplier_response_extraction_to_dict(result),
    )


@router.get(
    "/integrations/gmail/messages/{message_id}/attachments/{attachment_id}/extract",
    response_model=EVAAPIResponse,
    dependencies=[Depends(require_permission(Permission.ADMIN_ACCESS))],
)
def extract_gmail_attachment(
    message_id: str,
    attachment_id: str,
    service: GmailMailboxService = Depends(get_gmail_mailbox_service),
    extractor: GmailDocumentExtractionService = Depends(
        get_gmail_document_extraction_service
    ),
) -> EVAAPIResponse:
    """Download and deterministically extract text from one Gmail attachment."""

    try:
        attachment = service.download_attachment(message_id, attachment_id)
        result = extractor.extract(attachment)
    except (GmailMailboxError, GmailDocumentExtractionError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return EVAAPIResponse(
        status="ok",
        data=gmail_document_extraction_result_to_dict(result),
    )


@router.get(
    "/integrations/gmail/messages/{message_id}/attachments/{attachment_id}",
    dependencies=[Depends(require_permission(Permission.ADMIN_ACCESS))],
)
def download_gmail_attachment(
    message_id: str,
    attachment_id: str,
    service: GmailMailboxService = Depends(get_gmail_mailbox_service),
) -> Response:
    """Download a Gmail attachment after validating message metadata."""

    try:
        attachment = service.download_attachment(message_id, attachment_id)
    except GmailMailboxError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return Response(
        content=attachment.content,
        media_type=attachment.mime_type,
        headers={
            "Content-Disposition": gmail_attachment_content_disposition(attachment),
            "Content-Length": str(attachment.size_bytes),
        },
    )


@router.get(
    "/integrations/gmail/messages/{message_id}",
    response_model=EVAAPIResponse,
    dependencies=[Depends(require_permission(Permission.ADMIN_ACCESS))],
)
def get_gmail_message(
    message_id: str,
    service: GmailMailboxService = Depends(get_gmail_mailbox_service),
) -> EVAAPIResponse:
    """Return parsed Gmail message content without downloading attachments."""

    try:
        message = service.get_full_message(message_id)
    except GmailMailboxError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return EVAAPIResponse(status="ok", data=gmail_full_message_to_dict(message))


@router.get(
    "/integrations/gmail/messages/{message_id}/classification",
    response_model=EVAAPIResponse,
    dependencies=[Depends(require_permission(Permission.ADMIN_ACCESS))],
)
def classify_gmail_message(
    message_id: str,
    service: GmailMailboxService = Depends(get_gmail_mailbox_service),
    classifier: SupplierEmailClassifier = Depends(get_supplier_email_classifier),
) -> EVAAPIResponse:
    """Classify a Gmail message as supplier/procurement-related."""

    try:
        message = service.get_full_message(message_id)
        classification = classifier.classify(message)
    except GmailMailboxError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return EVAAPIResponse(
        status="ok",
        data=gmail_supplier_email_classification_to_dict(classification),
    )
