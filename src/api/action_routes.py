"""Actions to do on the tenders, reminders and deadlines."""

from __future__ import annotations

from datetime import date
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import JSONResponse, Response

from src.auth import (
    AuthenticatedPrincipal,
    get_current_principal,
    Permission,
    require_permission,
)
from src.persistence import (
    tender_action_audit_timeline_to_dict,
    tender_action_escalation_to_dict,
    tender_action_event_to_dict,
    tender_action_record_to_dict,
    tender_action_reminder_event_to_dict,
    tender_action_reminder_record_to_dict,
    tender_action_sla_to_dict,
)
from src.tender import (
    tender_action_analytics_result_to_dict,
    tender_action_dashboard_to_dict,
    tender_action_operational_report_to_csv,
    tender_action_operational_report_to_dict,
    tender_action_queue_result_to_dict,
    tender_action_queue_summary_to_dict,
    tender_action_reminder_sync_result_to_dict,
    tender_action_trend_result_to_dict,
    tender_sla_summary_to_dict,
    TenderActionAnalyticsError,
    TenderActionAnalyticsService,
    TenderActionAssignment,
    TenderActionAuditNotFoundError,
    TenderActionAuditService,
    TenderActionAuditTimeline,
    TenderActionConflictError,
    TenderActionDashboardService,
    TenderActionInvalidTransitionError,
    TenderActionManagementService,
    TenderActionNotFoundError,
    TenderActionPriority,
    TenderActionQueueService,
    TenderActionReminderConflictError,
    TenderActionReminderInvalidOperationError,
    TenderActionReminderNotFoundError,
    TenderActionReminderService,
    TenderActionReminderState,
    TenderActionReminderType,
    TenderActionReportService,
    TenderActionState,
    TenderActionType,
    TenderLifecycleStatus,
    TenderSLAService,
    TenderSLAStatus,
)
from src.tender.action_overview_service import (
    ActionDue,
    ActionFilters,
    ActionReader,
    ActionScope,
    ActionView,
    TenderActionOverviewService,
)

from .dependencies import (
    get_tender_action_analytics_service,
    get_tender_action_audit_service,
    get_tender_action_dashboard_service,
    get_tender_action_management_service,
    get_tender_action_overview_service,
    get_tender_action_queue_service,
    get_tender_action_reminder_service,
    get_tender_action_report_service,
    get_tender_sla_service,
)
from .route_helpers import (
    DEFAULT_RUN_HISTORY_LIMIT,
    pagination,
    parse_optional_timestamp,
    validate_pagination,
)
from .schemas import (
    EVAAPIResponse,
    TenderActionAcknowledgePayload,
    TenderActionAssignPayload,
    TenderActionReminderAcknowledgePayload,
    TenderActionReminderDismissPayload,
    TenderActionReminderSyncPayload,
    TenderActionResolutionPayload,
)

router = APIRouter()


@router.post("/tenders/actions/sync", response_model=EVAAPIResponse)
def sync_tender_actions(
    _principal: AuthenticatedPrincipal = Depends(
        require_permission(Permission.ACTION_MANAGE)
    ),
    management_service: TenderActionManagementService = Depends(
        get_tender_action_management_service
    ),
) -> EVAAPIResponse:
    """Sync generated tender actions into the managed action store."""

    records = management_service.sync_generated_actions()
    return EVAAPIResponse(
        status="ok",
        data={"actions": [tender_action_record_to_dict(record) for record in records]},
    )


@router.get("/tenders/actions/managed", response_model=EVAAPIResponse)
def list_managed_tender_actions(
    state: str | None = Query(default=None),
    priority: str | None = Query(default=None),
    action_type: str | None = Query(default=None),
    assigned_to: str | None = Query(default=None),
    assigned_role: str | None = Query(default=None),
    tender_reference: str | None = Query(default=None),
    limit: int = Query(default=DEFAULT_RUN_HISTORY_LIMIT),
    offset: int = Query(default=0),
    management_service: TenderActionManagementService = Depends(
        get_tender_action_management_service
    ),
    sla_service: TenderSLAService = Depends(get_tender_sla_service),
) -> EVAAPIResponse:
    """List managed tender action records."""

    validate_pagination(limit, offset)
    parsed_state = _parse_action_state(state)
    parsed_priority = _parse_action_priority(priority)
    parsed_action_type = _parse_action_type(action_type)
    records, total = management_service.list_actions(
        state=parsed_state,
        priority=parsed_priority,
        action_type=parsed_action_type,
        assigned_to=assigned_to,
        assigned_role=assigned_role,
        tender_reference=tender_reference,
        limit=limit,
        offset=offset,
    )
    sla_by_action_id = sla_service.get_many_slas(
        [record.action_id for record in records]
    )
    return EVAAPIResponse(
        status="ok",
        data={
            "actions": [
                _tender_action_record_with_sla_to_dict(record, sla_by_action_id)
                for record in records
            ],
            "pagination": pagination(limit, offset, len(records), total),
        },
    )


@router.get("/tenders/actions/managed/dashboard", response_model=EVAAPIResponse)
def get_managed_tender_action_dashboard(
    dashboard_service: TenderActionDashboardService = Depends(
        get_tender_action_dashboard_service
    ),
) -> EVAAPIResponse:
    """Return operational metrics for managed tender actions."""

    return EVAAPIResponse(
        status="ok",
        data=tender_action_dashboard_to_dict(dashboard_service.get_dashboard()),
    )


@router.get("/tenders/actions/managed/report")
def get_managed_tender_action_report(
    format: str = Query(default="json"),
    report_service: TenderActionReportService = Depends(
        get_tender_action_report_service
    ),
):
    """Return an operational report for managed tender actions."""

    normalized_format = format.strip().lower()
    report = report_service.generate_report()
    if normalized_format == "json":
        return JSONResponse(
            content={
                "status": "ok",
                "data": tender_action_operational_report_to_dict(report),
            }
        )
    if normalized_format == "csv":
        return Response(
            content=tender_action_operational_report_to_csv(report),
            media_type="text/csv",
        )
    raise HTTPException(
        status_code=400,
        detail="Invalid report format. Supported formats are json and csv.",
    )


@router.get("/tenders/actions/managed/analytics", response_model=EVAAPIResponse)
def get_managed_tender_action_analytics(
    tender_reference: str | None = Query(default=None),
    state: str | None = Query(default=None),
    priority: str | None = Query(default=None),
    action_type: str | None = Query(default=None),
    assigned_to: str | None = Query(default=None),
    assigned_role: str | None = Query(default=None),
    created_from: str | None = Query(default=None),
    created_to: str | None = Query(default=None),
    upcoming_window_hours: int = Query(default=24, ge=0),
    analytics_service: TenderActionAnalyticsService = Depends(
        get_tender_action_analytics_service
    ),
) -> EVAAPIResponse:
    """Return analytics and performance metrics for managed tender actions."""

    try:
        result = analytics_service.get_analytics(
            tender_reference=tender_reference,
            state=_parse_action_state(state),
            priority=_parse_action_priority(priority),
            action_type=_parse_action_type(action_type),
            assigned_to=assigned_to,
            assigned_role=assigned_role,
            created_from=parse_optional_timestamp(created_from, "created_from"),
            created_to=parse_optional_timestamp(created_to, "created_to"),
            upcoming_window_hours=upcoming_window_hours,
        )
    except TenderActionAnalyticsError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return EVAAPIResponse(
        status="ok",
        data=tender_action_analytics_result_to_dict(result),
    )


@router.get("/tenders/actions/managed/analytics/trends", response_model=EVAAPIResponse)
def get_managed_tender_action_analytics_trends(
    start_date: date,
    end_date: date,
    interval: str = Query(default="day"),
    tender_reference: str | None = Query(default=None),
    state: str | None = Query(default=None),
    priority: str | None = Query(default=None),
    action_type: str | None = Query(default=None),
    assigned_to: str | None = Query(default=None),
    assigned_role: str | None = Query(default=None),
    analytics_service: TenderActionAnalyticsService = Depends(
        get_tender_action_analytics_service
    ),
) -> EVAAPIResponse:
    """Return daily trend metrics for managed tender actions."""

    try:
        result = analytics_service.get_trends(
            start_date=start_date,
            end_date=end_date,
            interval=interval,
            tender_reference=tender_reference,
            state=_parse_action_state(state),
            priority=_parse_action_priority(priority),
            action_type=_parse_action_type(action_type),
            assigned_to=assigned_to,
            assigned_role=assigned_role,
        )
    except TenderActionAnalyticsError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return EVAAPIResponse(status="ok", data=tender_action_trend_result_to_dict(result))


@router.post("/tenders/actions/managed/reminders/sync", response_model=EVAAPIResponse)
def sync_managed_tender_action_reminders(
    request: TenderActionReminderSyncPayload,
    _principal: AuthenticatedPrincipal = Depends(
        require_permission(Permission.ACTION_MANAGE)
    ),
    reminder_service: TenderActionReminderService = Depends(
        get_tender_action_reminder_service
    ),
) -> EVAAPIResponse:
    """Sync internal reminders for managed action due dates."""

    try:
        result = reminder_service.sync_reminders(
            upcoming_window_hours=request.upcoming_window_hours
        )
    except TenderActionReminderInvalidOperationError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return EVAAPIResponse(
        status="ok",
        data=tender_action_reminder_sync_result_to_dict(result),
    )


@router.get("/tenders/actions/managed/reminders", response_model=EVAAPIResponse)
def list_managed_tender_action_reminders(
    state: str | None = Query(default=None),
    reminder_type: str | None = Query(default=None),
    tender_reference: str | None = Query(default=None),
    assigned_to: str | None = Query(default=None),
    assigned_role: str | None = Query(default=None),
    limit: int = Query(default=DEFAULT_RUN_HISTORY_LIMIT),
    offset: int = Query(default=0),
    reminder_service: TenderActionReminderService = Depends(
        get_tender_action_reminder_service
    ),
) -> EVAAPIResponse:
    """List internal reminders for managed actions."""

    validate_pagination(limit, offset)
    parsed_state = _parse_reminder_state(state)
    parsed_type = _parse_reminder_type(reminder_type)
    records, total = reminder_service.list_reminders(
        state=parsed_state,
        reminder_type=parsed_type,
        tender_reference=tender_reference,
        assigned_to=assigned_to,
        assigned_role=assigned_role,
        limit=limit,
        offset=offset,
    )
    return EVAAPIResponse(
        status="ok",
        data={
            "reminders": [
                tender_action_reminder_record_to_dict(record)
                for record in records
            ],
            "pagination": pagination(limit, offset, len(records), total),
        },
    )


@router.get(
    "/tenders/actions/managed/reminders/{reminder_id}",
    response_model=EVAAPIResponse,
)
def get_managed_tender_action_reminder(
    reminder_id: str,
    reminder_service: TenderActionReminderService = Depends(
        get_tender_action_reminder_service
    ),
) -> EVAAPIResponse:
    """Retrieve an internal reminder."""

    try:
        record = reminder_service.get_reminder(reminder_id)
    except TenderActionReminderNotFoundError as exc:
        _raise_reminder_not_found(reminder_id, exc)
    return EVAAPIResponse(
        status="ok",
        data=tender_action_reminder_record_to_dict(record),
    )


@router.post(
    "/tenders/actions/managed/reminders/{reminder_id}/acknowledge",
    response_model=EVAAPIResponse,
)
def acknowledge_managed_tender_action_reminder(
    reminder_id: str,
    request: TenderActionReminderAcknowledgePayload,
    principal: AuthenticatedPrincipal = Depends(
        require_permission(Permission.ACTION_MANAGE)
    ),
    reminder_service: TenderActionReminderService = Depends(
        get_tender_action_reminder_service
    ),
) -> EVAAPIResponse:
    """Acknowledge an internal reminder."""

    try:
        record = reminder_service.acknowledge_reminder(
            reminder_id,
            acknowledged_by=principal.actor_id,
        )
    except TenderActionReminderNotFoundError as exc:
        _raise_reminder_not_found(reminder_id, exc)
    except TenderActionReminderConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except TenderActionReminderInvalidOperationError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return EVAAPIResponse(
        status="ok",
        data=tender_action_reminder_record_to_dict(record),
    )


@router.post(
    "/tenders/actions/managed/reminders/{reminder_id}/dismiss",
    response_model=EVAAPIResponse,
)
def dismiss_managed_tender_action_reminder(
    reminder_id: str,
    request: TenderActionReminderDismissPayload,
    principal: AuthenticatedPrincipal = Depends(
        require_permission(Permission.ACTION_MANAGE)
    ),
    reminder_service: TenderActionReminderService = Depends(
        get_tender_action_reminder_service
    ),
) -> EVAAPIResponse:
    """Dismiss an internal reminder."""

    try:
        record = reminder_service.dismiss_reminder(
            reminder_id,
            dismissed_by=principal.actor_id,
            reason=request.reason,
        )
    except TenderActionReminderNotFoundError as exc:
        _raise_reminder_not_found(reminder_id, exc)
    except TenderActionReminderConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except TenderActionReminderInvalidOperationError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return EVAAPIResponse(
        status="ok",
        data=tender_action_reminder_record_to_dict(record),
    )


@router.get(
    "/tenders/actions/managed/reminders/{reminder_id}/events",
    response_model=EVAAPIResponse,
)
def get_managed_tender_action_reminder_events(
    reminder_id: str,
    reminder_service: TenderActionReminderService = Depends(
        get_tender_action_reminder_service
    ),
) -> EVAAPIResponse:
    """Retrieve ordered reminder history events."""

    try:
        events = reminder_service.list_reminder_events(reminder_id)
    except TenderActionReminderNotFoundError as exc:
        _raise_reminder_not_found(reminder_id, exc)
    return EVAAPIResponse(
        status="ok",
        data={
            "events": [
                tender_action_reminder_event_to_dict(event)
                for event in events
            ]
        },
    )


@router.get("/tenders/actions/managed/sla", response_model=EVAAPIResponse)
def list_managed_tender_action_slas(
    tender_reference: str | None = Query(default=None),
    priority: str | None = Query(default=None),
    status: str | None = Query(default=None),
    overdue_only: bool = Query(default=False),
    warning_only: bool = Query(default=False),
    assigned_to: str | None = Query(default=None),
    assigned_role: str | None = Query(default=None),
    limit: int = Query(default=DEFAULT_RUN_HISTORY_LIMIT),
    offset: int = Query(default=0),
    sla_service: TenderSLAService = Depends(get_tender_sla_service),
) -> EVAAPIResponse:
    """List managed action SLA records."""

    validate_pagination(limit, offset)
    parsed_status = _parse_sla_status(status)
    if overdue_only and warning_only:
        raise HTTPException(
            status_code=400,
            detail="overdue_only and warning_only cannot both be true.",
        )
    records, total = sla_service.list_slas(
        tender_reference=tender_reference,
        priority=_parse_action_priority(priority),
        status=parsed_status,
        overdue_only=overdue_only,
        warning_only=warning_only,
        assigned_to=assigned_to,
        assigned_role=assigned_role,
        limit=limit,
        offset=offset,
    )
    return EVAAPIResponse(
        status="ok",
        data={
            "slas": [tender_action_sla_to_dict(record) for record in records],
            "summary": tender_sla_summary_to_dict(
                sla_service.get_summary(
                    tender_reference=tender_reference,
                    priority=_parse_action_priority(priority),
                    status=parsed_status,
                    overdue_only=overdue_only,
                    warning_only=warning_only,
                    assigned_to=assigned_to,
                    assigned_role=assigned_role,
                )
            ),
            "pagination": pagination(limit, offset, len(records), total),
        },
    )


@router.get(
    "/tenders/actions/managed/{action_id}/sla",
    response_model=EVAAPIResponse,
)
def get_managed_tender_action_sla(
    action_id: str,
    management_service: TenderActionManagementService = Depends(
        get_tender_action_management_service
    ),
    sla_service: TenderSLAService = Depends(get_tender_sla_service),
) -> EVAAPIResponse:
    """Retrieve one managed action SLA record."""

    try:
        management_service.get_action(action_id)
    except TenderActionNotFoundError as exc:
        _raise_action_not_found(action_id, exc)
    record = sla_service.get_sla(action_id)
    if record is None:
        raise HTTPException(status_code=404, detail=f"SLA not found: {action_id}")
    return EVAAPIResponse(status="ok", data=tender_action_sla_to_dict(record))


@router.get(
    "/tenders/actions/managed/{action_id}/sla/escalations",
    response_model=EVAAPIResponse,
)
def get_managed_tender_action_sla_escalations(
    action_id: str,
    management_service: TenderActionManagementService = Depends(
        get_tender_action_management_service
    ),
    sla_service: TenderSLAService = Depends(get_tender_sla_service),
) -> EVAAPIResponse:
    """Retrieve SLA escalation events for one managed action."""

    try:
        management_service.get_action(action_id)
    except TenderActionNotFoundError as exc:
        _raise_action_not_found(action_id, exc)
    return EVAAPIResponse(
        status="ok",
        data={
            "escalations": [
                tender_action_escalation_to_dict(event)
                for event in sla_service.list_escalations(action_id)
            ]
        },
    )


@router.get("/tenders/actions/managed/{action_id}/audit", response_model=EVAAPIResponse)
def get_managed_tender_action_audit(
    action_id: str,
    management_service: TenderActionManagementService = Depends(
        get_tender_action_management_service
    ),
    audit_service: TenderActionAuditService = Depends(get_tender_action_audit_service),
) -> EVAAPIResponse:
    """Retrieve the complete audit timeline for a managed action."""

    try:
        action = management_service.get_action(action_id)
    except TenderActionNotFoundError as exc:
        _raise_action_not_found(action_id, exc)
    try:
        timeline = audit_service.get_action_timeline(action_id)
    except TenderActionAuditNotFoundError:
        timeline = TenderActionAuditTimeline(
            action_id=action.action_id,
            tender_reference=action.tender_reference,
            events=[],
        )
    return EVAAPIResponse(
        status="ok",
        data=tender_action_audit_timeline_to_dict(timeline),
    )


@router.get("/tenders/actions/managed/{action_id}", response_model=EVAAPIResponse)
def get_managed_tender_action(
    action_id: str,
    management_service: TenderActionManagementService = Depends(
        get_tender_action_management_service
    ),
) -> EVAAPIResponse:
    """Retrieve a managed tender action record."""

    try:
        record = management_service.get_action(action_id)
    except TenderActionNotFoundError as exc:
        _raise_action_not_found(action_id, exc)
    return EVAAPIResponse(status="ok", data=tender_action_record_to_dict(record))


@router.get(
    "/tenders/actions/managed/{action_id}/events",
    response_model=EVAAPIResponse,
)
def get_managed_tender_action_events(
    action_id: str,
    management_service: TenderActionManagementService = Depends(
        get_tender_action_management_service
    ),
) -> EVAAPIResponse:
    """Retrieve ordered managed tender action history events."""

    try:
        events = management_service.get_action_events(action_id)
    except TenderActionNotFoundError as exc:
        _raise_action_not_found(action_id, exc)
    return EVAAPIResponse(
        status="ok",
        data={"events": [tender_action_event_to_dict(event) for event in events]},
    )


@router.post(
    "/tenders/actions/managed/{action_id}/assign",
    response_model=EVAAPIResponse,
)
def assign_managed_tender_action(
    action_id: str,
    request: TenderActionAssignPayload,
    principal: AuthenticatedPrincipal = Depends(
        require_permission(Permission.ACTION_MANAGE)
    ),
    management_service: TenderActionManagementService = Depends(
        get_tender_action_management_service
    ),
) -> EVAAPIResponse:
    """Assign or reassign a managed tender action."""

    try:
        record = management_service.assign_action(
            action_id,
            TenderActionAssignment(
                assigned_to=request.assigned_to,
                assigned_role=request.assigned_role,
            ),
            assigned_by=principal.actor_id,
        )
    except TenderActionNotFoundError as exc:
        _raise_action_not_found(action_id, exc)
    except TenderActionInvalidTransitionError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return EVAAPIResponse(status="ok", data=tender_action_record_to_dict(record))


@router.post(
    "/tenders/actions/managed/{action_id}/acknowledge",
    response_model=EVAAPIResponse,
)
def acknowledge_managed_tender_action(
    action_id: str,
    request: TenderActionAcknowledgePayload,
    principal: AuthenticatedPrincipal = Depends(
        require_permission(Permission.ACTION_MANAGE)
    ),
    management_service: TenderActionManagementService = Depends(
        get_tender_action_management_service
    ),
) -> EVAAPIResponse:
    """Acknowledge a managed tender action."""

    try:
        record = management_service.acknowledge_action(
            action_id,
            acknowledged_by=principal.actor_id,
        )
    except TenderActionNotFoundError as exc:
        _raise_action_not_found(action_id, exc)
    except TenderActionConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except TenderActionInvalidTransitionError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return EVAAPIResponse(status="ok", data=tender_action_record_to_dict(record))


@router.post("/tenders/actions/managed/{action_id}/start", response_model=EVAAPIResponse)
def start_managed_tender_action(
    action_id: str,
    principal: AuthenticatedPrincipal = Depends(
        require_permission(Permission.ACTION_MANAGE)
    ),
    management_service: TenderActionManagementService = Depends(
        get_tender_action_management_service
    ),
) -> EVAAPIResponse:
    """Start work on a managed tender action."""

    return _managed_action_transition(
        lambda item_id: management_service.start_action(
            item_id,
            performed_by=principal.actor_id,
        ),
        action_id,
    )


@router.post(
    "/tenders/actions/managed/{action_id}/resolve",
    response_model=EVAAPIResponse,
)
def resolve_managed_tender_action(
    action_id: str,
    request: TenderActionResolutionPayload,
    principal: AuthenticatedPrincipal = Depends(
        require_permission(Permission.ACTION_MANAGE)
    ),
    management_service: TenderActionManagementService = Depends(
        get_tender_action_management_service
    ),
) -> EVAAPIResponse:
    """Resolve a managed tender action."""

    return _managed_action_transition(
        lambda item_id: management_service.resolve_action(
            item_id,
            resolution_note=request.resolution_note,
            performed_by=principal.actor_id,
        ),
        action_id,
    )


@router.post(
    "/tenders/actions/managed/{action_id}/dismiss",
    response_model=EVAAPIResponse,
)
def dismiss_managed_tender_action(
    action_id: str,
    request: TenderActionResolutionPayload,
    principal: AuthenticatedPrincipal = Depends(
        require_permission(Permission.ACTION_MANAGE)
    ),
    management_service: TenderActionManagementService = Depends(
        get_tender_action_management_service
    ),
) -> EVAAPIResponse:
    """Dismiss a managed tender action."""

    return _managed_action_transition(
        lambda item_id: management_service.dismiss_action(
            item_id,
            resolution_note=request.resolution_note,
            performed_by=principal.actor_id,
        ),
        action_id,
    )


@router.post("/tenders/actions/managed/{action_id}/reopen", response_model=EVAAPIResponse)
def reopen_managed_tender_action(
    action_id: str,
    principal: AuthenticatedPrincipal = Depends(
        require_permission(Permission.ACTION_MANAGE)
    ),
    management_service: TenderActionManagementService = Depends(
        get_tender_action_management_service
    ),
) -> EVAAPIResponse:
    """Reopen a resolved or dismissed managed tender action."""

    return _managed_action_transition(
        lambda item_id: management_service.reopen_action(
            item_id,
            performed_by=principal.actor_id,
        ),
        action_id,
    )


@router.get("/tenders/actions/summary", response_model=EVAAPIResponse)
def get_tender_action_queue_summary(
    action_queue_service: TenderActionQueueService = Depends(
        get_tender_action_queue_service
    ),
) -> EVAAPIResponse:
    """Return aggregate counts for tenders requiring action."""

    return EVAAPIResponse(
        status="ok",
        data=tender_action_queue_summary_to_dict(
            action_queue_service.get_summary()
        ),
    )


@router.get("/tenders/actions", response_model=EVAAPIResponse)
def list_tender_actions(
    action_type: str | None = Query(default=None),
    priority: str | None = Query(default=None),
    lifecycle_status: str | None = Query(default=None),
    search: str | None = Query(default=None),
    limit: int = Query(default=DEFAULT_RUN_HISTORY_LIMIT),
    offset: int = Query(default=0),
    action_queue_service: TenderActionQueueService = Depends(
        get_tender_action_queue_service
    ),
) -> EVAAPIResponse:
    """List tenders that require operational attention."""

    validate_pagination(limit, offset)
    parsed_action_type = None
    if action_type is not None:
        try:
            parsed_action_type = TenderActionType(action_type)
        except ValueError as exc:
            raise HTTPException(
                status_code=400,
                detail="Invalid tender action_type filter.",
            ) from exc
    parsed_priority = None
    if priority is not None:
        try:
            parsed_priority = TenderActionPriority(priority)
        except ValueError as exc:
            raise HTTPException(
                status_code=400,
                detail="Invalid tender action priority filter.",
            ) from exc
    parsed_lifecycle_status = None
    if lifecycle_status is not None:
        try:
            parsed_lifecycle_status = TenderLifecycleStatus(lifecycle_status)
        except ValueError as exc:
            raise HTTPException(
                status_code=400,
                detail="Invalid tender lifecycle_status filter.",
            ) from exc
    result = action_queue_service.list_actions(
        action_type=parsed_action_type,
        priority=parsed_priority,
        lifecycle_status=parsed_lifecycle_status,
        search=search,
        limit=limit,
        offset=offset,
    )
    return EVAAPIResponse(status="ok", data=tender_action_queue_result_to_dict(result))


def _action_reader(principal: AuthenticatedPrincipal) -> ActionReader:
    return ActionReader(
        user_id=principal.user_id,
        names=frozenset(
            name for name in (principal.user_id, principal.email, principal.username) if name
        ),
        roles=frozenset(role.value for role in principal.roles),
    )


@router.get("/tenders/actions/reminders", response_model=EVAAPIResponse)
def list_my_reminders(
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    actions: TenderActionOverviewService = Depends(get_tender_action_overview_service),
) -> EVAAPIResponse:
    """Remind the signed-in person of what is due within a day, or late. Nothing is sent."""

    return EVAAPIResponse(status="ok", data=actions.reminders(_action_reader(principal)))


@router.get("/tenders/actions/overview", response_model=EVAAPIResponse)
def list_actions_overview(
    scope: ActionScope = Query(default="mine"),
    view: ActionView = Query(default="todo"),
    search: str | None = Query(default=None, max_length=200),
    priority: TenderActionPriority | None = Query(default=None),
    due: ActionDue | None = Query(default=None),
    action_id: str | None = Query(default=None, max_length=300),
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    actions: TenderActionOverviewService = Depends(get_tender_action_overview_service),
) -> EVAAPIResponse:
    """List the actions of the signed-in person, or of the team."""

    reader = _action_reader(principal)
    filters = ActionFilters(scope, view, search, priority, due, action_id)
    return EVAAPIResponse(
        status="ok", data=actions.list_page(reader, filters, limit=limit, offset=offset)
    )


def _parse_action_state(value: str | None) -> TenderActionState | None:
    if value is None:
        return None
    try:
        return TenderActionState(value)
    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail="Invalid tender action state filter.",
        ) from exc


def _parse_action_priority(value: str | None) -> TenderActionPriority | None:
    if value is None:
        return None
    try:
        return TenderActionPriority(value)
    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail="Invalid tender action priority filter.",
        ) from exc


def _parse_action_type(value: str | None) -> TenderActionType | None:
    if value is None:
        return None
    try:
        return TenderActionType(value)
    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail="Invalid tender action_type filter.",
        ) from exc


def _parse_reminder_state(value: str | None) -> TenderActionReminderState | None:
    if value is None:
        return None
    try:
        return TenderActionReminderState(value)
    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail="Invalid tender action reminder state filter.",
        ) from exc


def _parse_reminder_type(value: str | None) -> TenderActionReminderType | None:
    if value is None:
        return None
    try:
        return TenderActionReminderType(value)
    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail="Invalid tender action reminder_type filter.",
        ) from exc


def _parse_sla_status(value: str | None) -> TenderSLAStatus | None:
    if value is None:
        return None
    try:
        return TenderSLAStatus(value)
    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail="Invalid tender action SLA status filter.",
        ) from exc


def _managed_action_transition(method: Any, action_id: str) -> EVAAPIResponse:
    try:
        record = method(action_id)
    except TenderActionNotFoundError as exc:
        _raise_action_not_found(action_id, exc)
    except TenderActionConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except TenderActionInvalidTransitionError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return EVAAPIResponse(status="ok", data=tender_action_record_to_dict(record))


def _tender_action_record_with_sla_to_dict(
    record: Any,
    sla_by_action_id: dict[str, Any],
) -> dict[str, Any]:
    data = tender_action_record_to_dict(record)
    sla = sla_by_action_id.get(record.action_id)
    data["sla_status"] = sla.status.value if sla is not None else None
    data["escalation_level"] = sla.escalation_level if sla is not None else None
    data["due_at"] = sla.due_at if sla is not None else record.metadata.get("due_at")
    return data


def _raise_action_not_found(action_id: str, exc: Exception) -> None:
    raise HTTPException(status_code=404, detail=f"Action not found: {action_id}") from exc


def _raise_reminder_not_found(reminder_id: str, exc: Exception) -> None:
    raise HTTPException(
        status_code=404,
        detail=f"Reminder not found: {reminder_id}",
    ) from exc
