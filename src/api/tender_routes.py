"""Tenders: list, dossier, home page."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response

from src.auth import (
    AuthenticatedPrincipal,
    get_current_principal,
    Permission,
    require_permission,
)
from src.decision import SupplierAwardDecisionService
from src.persistence import (
    SQLiteAISpecificationRepository,
    SQLiteSupplierPipelineRepository,
    tender_action_audit_timeline_to_dict,
)
from src.procurement import ProcurementSessionService, TenderReferenceUnavailableError
from src.tender import (
    InvalidTenderReferenceError,
    tender_lifecycle_summary_to_dict,
    tender_lifecycle_trace_to_dict,
    tender_portfolio_summary_to_dict,
    tender_registry_result_to_dict,
    TenderActionAuditNotFoundError,
    TenderActionAuditService,
    TenderActionAuditTimeline,
    TenderActionManagementService,
    TenderLifecycleNotFoundError,
    TenderLifecycleService,
    TenderLifecycleStatus,
    TenderRegistryService,
)
from src.tender.home_service import HomeReader, HomeService
from src.tender.overview_service import DossierFilters, SortKey, TenderOverviewService

from .dependencies import (
    dossier_filters,
    get_ai_specification_repository,
    get_home_service,
    get_procurement_session_service,
    get_supplier_award_decision_service,
    get_supplier_pipeline_history_repository,
    get_tender_action_audit_service,
    get_tender_action_management_service,
    get_tender_lifecycle_service,
    get_tender_overview_service,
    get_tender_registry_service,
    require_session_owner,
)
from .route_helpers import (
    DEFAULT_RUN_HISTORY_LIMIT,
    parse_optional_timestamp,
    supplier_pipeline_run_response,
    SupplierPipelineRunTracker,
    utc_now,
    validate_pagination,
)
from .schemas import EVAAPIResponse, GeneratedTenderPayload

router = APIRouter()


@router.post("/tenders/generated-specification", response_model=EVAAPIResponse)
def save_generated_specification_as_tender(
    request: GeneratedTenderPayload,
    principal: AuthenticatedPrincipal = Depends(
        require_permission(Permission.TENDER_CREATE)
    ),
    repository: SQLiteSupplierPipelineRepository = Depends(
        get_supplier_pipeline_history_repository
    ),
    action_service: TenderActionManagementService = Depends(
        get_tender_action_management_service
    ),
    decision_service: SupplierAwardDecisionService = Depends(
        get_supplier_award_decision_service
    ),
    session_service: ProcurementSessionService = Depends(get_procurement_session_service),
    specifications: SQLiteAISpecificationRepository = Depends(
        get_ai_specification_repository
    ),
) -> EVAAPIResponse:
    """Register the latest stored version of a specification as a tender.

    The text always comes from the database, never from the request.
    """

    session = require_session_owner(request.session_id, principal, session_service)
    runs = specifications.list_runs(session.session_id)
    run = next((item for item in runs if item.generation_id == request.generation_id), None)
    if run is None:
        raise HTTPException(
            status_code=404, detail=f"Specification not found: {request.generation_id}"
        )
    if run.specification is None or run != runs[0]:
        raise HTTPException(
            status_code=409, detail="Only the latest finished version can be saved as a tender."
        )
    specification = run.specification
    tender_reference = session.tender_reference
    try:
        # The same interview may be saved again; another tender may not reuse the reference.
        session_service.claim_tender_reference(tender_reference, session.session_id)
    except TenderReferenceUnavailableError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    source_ids = [item.source_id for item in specification.evidence]

    tracker = SupplierPipelineRunTracker(
        repository,
        email_count=0,
        validation_requested=False,
    )
    tracker.run = replace(
        tracker.run,
        tender_reference=tender_reference,
        updated_at=utc_now(),
    )
    tracker._update()
    tracker.event(
        "generated_tender_saved",
        {
            "tender_reference": tender_reference,
            "session_id": session.session_id,
            "generation_id": run.generation_id,
            "version_number": run.version_number,
            "title": specification.title,
            "requested_by": principal.actor_id,
            "requested_by_user_id": principal.user_id,
            "source_ids": source_ids,
            "scope": session.scope,
            "metadata": {"origin": "eva_procurement_assistant"},
        },
    )
    tracker.event(
        "generated_specification_snapshot",
        {
            "procurement_request": {
                question_id: answer.value
                for question_id, answer in session.answered_questions.items()
                if not answer.skipped
            },
            "specification": {
                "generation_id": run.generation_id,
                "version_number": run.version_number,
                "version": str(run.version_number),
                "status": run.status.value,
                "title": specification.title,
                "generated_at": specification.generated_at,
                "source_ids": source_ids,
                "sections": [
                    {
                        "section_type": section.section_type.value,
                        "title": section.title,
                        "text": "\n\n".join(item.text for item in section.paragraphs),
                        "needs_review": any(item.needs_review for item in section.paragraphs),
                    }
                    for section in specification.sections
                    if section.paragraphs
                ],
            },
        },
    )
    synced_actions = action_service.sync_generated_actions()
    run_data = supplier_pipeline_run_response(
        tracker.run,
        decision_service,
    )
    return EVAAPIResponse(
        status="ok",
        data={
            "tender_reference": tender_reference,
            "generation_id": run.generation_id,
            "version_number": run.version_number,
            "pipeline_run": run_data,
            "pipeline_run_id": tracker.pipeline_run_id,
            "synced_action_count": len(synced_actions),
        },
    )


@router.get("/tenders", response_model=EVAAPIResponse)
def list_tenders(
    lifecycle_status: str | None = Query(default=None),
    start_at: str | None = Query(default=None),
    end_at: str | None = Query(default=None),
    search: str | None = Query(default=None),
    limit: int = Query(default=DEFAULT_RUN_HISTORY_LIMIT),
    offset: int = Query(default=0),
    registry_service: TenderRegistryService = Depends(get_tender_registry_service),
) -> EVAAPIResponse:
    """List known tenders with their current lifecycle state."""

    validate_pagination(limit, offset)
    parsed_start = parse_optional_timestamp(start_at, "start_at")
    parsed_end = parse_optional_timestamp(end_at, "end_at")
    if parsed_start and parsed_end and parsed_start > parsed_end:
        raise HTTPException(
            status_code=400,
            detail="start_at must be earlier than or equal to end_at.",
        )
    parsed_status = None
    if lifecycle_status is not None:
        try:
            parsed_status = TenderLifecycleStatus(lifecycle_status)
        except ValueError as exc:
            raise HTTPException(
                status_code=400,
                detail="Invalid tender lifecycle_status filter.",
            ) from exc
    result = registry_service.list_tenders(
        lifecycle_status=parsed_status,
        start_at=parsed_start.isoformat() if parsed_start else None,
        end_at=parsed_end.isoformat() if parsed_end else None,
        search=search,
        limit=limit,
        offset=offset,
    )
    return EVAAPIResponse(status="ok", data=tender_registry_result_to_dict(result))


@router.get("/tenders/overview", response_model=EVAAPIResponse)
def list_dossiers(
    filters: DossierFilters = Depends(dossier_filters),
    sort: SortKey = Query(default="urgency"),
    descending: bool = Query(default=False),
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    overview: TenderOverviewService = Depends(get_tender_overview_service),
) -> EVAAPIResponse:
    """List tenders and interviews in progress, with exact counts by stage."""

    return EVAAPIResponse(
        status="ok",
        data=overview.list_page(
            filters, sort=sort, descending=descending, limit=limit, offset=offset
        ),
    )


@router.get("/tenders/export.csv")
def export_dossiers(
    filters: DossierFilters = Depends(dossier_filters),
    sort: SortKey = Query(default="urgency"),
    descending: bool = Query(default=False),
    overview: TenderOverviewService = Depends(get_tender_overview_service),
) -> Response:
    """Export every tender matching the filters of the list."""

    content = overview.export_csv(filters, sort=sort, descending=descending)
    # The mark at the start lets Excel read the accents.
    return Response(
        content="\ufeff" + content,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="appels-offres.csv"'},
    )


@router.get("/home", response_model=EVAAPIResponse)
def read_home(
    day_start: datetime | None = Query(default=None),
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    home: HomeService = Depends(get_home_service),
) -> EVAAPIResponse:
    """Return the home page of the signed-in person. Their session decides its content."""

    now = datetime.now(UTC)
    start = day_start or now
    if start.tzinfo is None:
        start = start.replace(tzinfo=UTC)
    if day_start is None or not now - timedelta(hours=25) <= start <= now:
        start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    permissions = principal.permissions
    return EVAAPIResponse(
        status="ok",
        data=home.build(
            HomeReader(
                user_id=principal.user_id,
                names=frozenset(
                    name
                    for name in (principal.user_id, principal.email, principal.username)
                    if name
                ),
                can_buy=Permission.ASSISTANT_USE.value in permissions,
                can_decide=Permission.VALIDATION_DECIDE.value in permissions,
                is_admin=Permission.ADMIN_ACCESS.value in permissions,
            ),
            actor_id=principal.actor_id,
            day_start=start,
        ),
    )


@router.get("/tenders/summary", response_model=EVAAPIResponse)
def get_tender_portfolio_summary(
    registry_service: TenderRegistryService = Depends(get_tender_registry_service),
) -> EVAAPIResponse:
    """Return portfolio-level tender lifecycle metrics."""

    return EVAAPIResponse(
        status="ok",
        data=tender_portfolio_summary_to_dict(
            registry_service.get_portfolio_summary()
        ),
    )


@router.get("/tenders/{tender_reference}/audit", response_model=EVAAPIResponse)
def get_tender_action_audit_by_tender(
    tender_reference: str,
    management_service: TenderActionManagementService = Depends(
        get_tender_action_management_service
    ),
    audit_service: TenderActionAuditService = Depends(get_tender_action_audit_service),
) -> EVAAPIResponse:
    """Retrieve audit timelines for all managed actions in a tender."""

    _actions, total = management_service.list_actions(
        tender_reference=tender_reference,
        limit=1,
        offset=0,
    )
    if total == 0:
        raise HTTPException(
            status_code=404,
            detail=f"Tender audit not found: {tender_reference}",
        )
    actions, _total = management_service.list_actions(
        tender_reference=tender_reference,
        limit=total,
        offset=0,
    )
    event_timelines = {}
    try:
        event_timelines = {
            timeline.action_id: timeline
            for timeline in audit_service.get_tender_timeline(tender_reference)
        }
    except TenderActionAuditNotFoundError:
        event_timelines = {}
    timelines = [
        event_timelines.get(
            action.action_id,
            TenderActionAuditTimeline(
                action_id=action.action_id,
                tender_reference=action.tender_reference,
                events=[],
            ),
        )
        for action in sorted(actions, key=lambda item: item.action_id)
    ]
    return EVAAPIResponse(
        status="ok",
        data={
            "tender_reference": tender_reference,
            "timelines": [
                tender_action_audit_timeline_to_dict(timeline)
                for timeline in timelines
            ],
        },
    )


@router.get("/tenders/{tender_reference}/lifecycle", response_model=EVAAPIResponse)
def get_tender_lifecycle(
    tender_reference: str,
    lifecycle_service: TenderLifecycleService = Depends(
        get_tender_lifecycle_service
    ),
) -> EVAAPIResponse:
    """Return the current lifecycle summary for a tender reference."""

    try:
        summary = lifecycle_service.get_lifecycle_summary(tender_reference)
    except InvalidTenderReferenceError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except TenderLifecycleNotFoundError as exc:
        raise HTTPException(
            status_code=404,
            detail=f"Tender lifecycle not found: {tender_reference}",
        ) from exc
    return EVAAPIResponse(status="ok", data=tender_lifecycle_summary_to_dict(summary))


@router.get("/tenders/{tender_reference}/trace", response_model=EVAAPIResponse)
def get_tender_lifecycle_trace(
    tender_reference: str,
    lifecycle_service: TenderLifecycleService = Depends(
        get_tender_lifecycle_service
    ),
) -> EVAAPIResponse:
    """Return the full lifecycle trace for a tender reference."""

    try:
        trace = lifecycle_service.get_lifecycle_trace(tender_reference)
    except InvalidTenderReferenceError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except TenderLifecycleNotFoundError as exc:
        raise HTTPException(
            status_code=404,
            detail=f"Tender lifecycle not found: {tender_reference}",
        ) from exc
    return EVAAPIResponse(status="ok", data=tender_lifecycle_trace_to_dict(trace))
