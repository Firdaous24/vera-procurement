"""Analyses, workflows and their history."""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query

from src.auth import (
    AuthenticatedPrincipal,
    get_current_principal,
    Permission,
    require_permission,
)
from src.llm import LLMProviderError, LLMTimeoutError
from src.orchestrator import (
    CentralEVAOrchestrator,
    EVAOrchestrator,
    EVAWorkflowBusyError,
    EVAWorkflowNotFoundError,
    EVAWorkflowStageError,
    EVAWorkflowStatus,
    normalize_orchestration_operation,
    OrchestrationRequest,
)
from src.orchestrator.history import OrchestrationRunStatus
from src.persistence import (
    eva_workflow_event_to_dict,
    eva_workflow_state_to_dict,
    orchestration_event_to_dict,
    orchestration_run_to_dict,
    run_cleanup_result_to_dict,
    SQLiteEVAWorkflowRepository,
    SQLiteOrchestrationRepository,
    SQLiteTenderFactsRepository,
)
from src.services import EVAService
from src.services.models import EVAResponse
from src.workflows import (
    EVAPurchasingNeedWorkflow,
    EVARecommendationWorkflow,
    EVASpecificationGenerationWorkflow,
    EVASupplierComparisonWorkflow,
)

from .dependencies import (
    ALIGN_ACTIONS,
    get_central_eva_orchestrator,
    get_eva_orchestrator,
    get_eva_service,
    get_eva_workflow_repository,
    get_optional_need_analysis_workflow,
    get_optional_recommendation_workflow,
    get_optional_specification_workflow,
    get_optional_supplier_comparison_workflow,
    get_orchestration_history_repository,
    get_tender_facts_repository,
    use_langgraph_workflow,
    use_recommendation_workflow,
    use_specification_workflow,
    use_supplier_comparison_workflow,
)
from .route_helpers import (
    DEFAULT_RUN_HISTORY_LIMIT,
    pagination,
    parse_optional_timestamp,
    refuse_tender_of_others,
    to_jsonable,
    validate_pagination,
)
from .schemas import (
    EVAAPIResponse,
    EVACentralWorkflowResumeRequest,
    EVACentralWorkflowStartRequest,
    EVARunRequest,
    EVATextRequest,
    RunCleanupRequest,
)

logger = logging.getLogger(__name__)
router = APIRouter()


@router.post(
    "/eva/analyze-need",
    response_model=EVAAPIResponse,
    dependencies=[Depends(require_permission(Permission.ASSISTANT_USE))],
)
def analyze_need(
    request: EVATextRequest,
    service: EVAService = Depends(get_eva_service),
    workflow: EVAPurchasingNeedWorkflow | None = Depends(
        get_optional_need_analysis_workflow
    ),
) -> EVAAPIResponse:
    """Analyze a purchasing need."""

    if use_langgraph_workflow():
        logger.info("Using LangGraph workflow for /eva/analyze-need")
        if workflow is None:
            raise HTTPException(
                status_code=500,
                detail="LangGraph workflow is enabled but could not be initialized.",
            )
        return _call_service(workflow.analyze_purchasing_need, request.text)
    return _call_service(service.analyze_purchasing_need, request.text)


@router.post(
    "/eva/generate-specification",
    response_model=EVAAPIResponse,
    dependencies=[Depends(require_permission(Permission.ASSISTANT_USE))],
)
def generate_specification(
    request: EVATextRequest,
    service: EVAService = Depends(get_eva_service),
    workflow: EVASpecificationGenerationWorkflow | None = Depends(
        get_optional_specification_workflow
    ),
) -> EVAAPIResponse:
    """Generate a specification draft response."""

    if use_specification_workflow():
        logger.info("Using LangGraph workflow for /eva/generate-specification")
        if workflow is None:
            raise HTTPException(
                status_code=500,
                detail=(
                    "LangGraph specification workflow is enabled but could not be "
                    "initialized."
                ),
            )
        return _call_service(workflow.generate_specification_draft, request.text)
    return _call_service(service.generate_specification_draft, request.text)


@router.post(
    "/eva/compare-suppliers",
    response_model=EVAAPIResponse,
    dependencies=[Depends(require_permission(Permission.ASSISTANT_USE))],
)
def compare_suppliers(
    request: EVATextRequest,
    service: EVAService = Depends(get_eva_service),
    workflow: EVASupplierComparisonWorkflow | None = Depends(
        get_optional_supplier_comparison_workflow
    ),
) -> EVAAPIResponse:
    """Compare suppliers for a tender or need."""

    if use_supplier_comparison_workflow():
        logger.info("Using LangGraph workflow for /eva/compare-suppliers")
        if workflow is None:
            raise HTTPException(
                status_code=500,
                detail=(
                    "LangGraph supplier comparison workflow is enabled but could not "
                    "be initialized."
                ),
            )
        return _call_service(workflow.compare_suppliers, request.text)
    return _call_service(service.compare_suppliers, request.text)


@router.post(
    "/eva/generate-recommendation",
    response_model=EVAAPIResponse,
    dependencies=[Depends(require_permission(Permission.ASSISTANT_USE))],
)
def generate_recommendation(
    request: EVATextRequest,
    service: EVAService = Depends(get_eva_service),
    workflow: EVARecommendationWorkflow | None = Depends(
        get_optional_recommendation_workflow
    ),
) -> EVAAPIResponse:
    """Generate a recommendation support response."""

    if use_recommendation_workflow():
        logger.info("Using LangGraph workflow for /eva/generate-recommendation")
        if workflow is None:
            raise HTTPException(
                status_code=500,
                detail=(
                    "LangGraph recommendation workflow is enabled but could not "
                    "be initialized."
                ),
            )
        return _call_service(workflow.generate_recommendation, request.text)
    return _call_service(service.generate_recommendation, request.text)


@router.post(
    "/eva/run",
    response_model=EVAAPIResponse,
    dependencies=[Depends(require_permission(Permission.ASSISTANT_USE))],
)
def run_eva(
    request: EVARunRequest,
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    orchestrator: EVAOrchestrator = Depends(get_eva_orchestrator),
) -> EVAAPIResponse:
    """Run VERA through the unified workflow orchestrator."""

    return _call_service(
        lambda text: orchestrator.run(
            OrchestrationRequest(
                text=text,
                operation=request.operation,
                require_validation=request.require_validation,
                validation_type=request.validation_type,
                requested_by=principal.actor_id,
                metadata={"requested_by_user_id": principal.user_id},
            )
        ),
        request.text,
    )


@router.post(
    "/eva/workflows",
    response_model=EVAAPIResponse,
    dependencies=[ALIGN_ACTIONS],
)
def start_central_eva_workflow(
    request: EVACentralWorkflowStartRequest,
    facts: SQLiteTenderFactsRepository = Depends(get_tender_facts_repository),
    principal: AuthenticatedPrincipal = Depends(
        require_permission(Permission.WORKFLOW_START)
    ),
    orchestrator: CentralEVAOrchestrator = Depends(get_central_eva_orchestrator),
) -> EVAAPIResponse:
    """Start the central shared-state VERA workflow."""

    refuse_tender_of_others([request.tender_reference], principal, facts)
    try:
        state = orchestrator.start(
            procurement_project_id=request.procurement_project_id,
            tender_reference=request.tender_reference,
            metadata={
                **request.metadata,
                "started_by": principal.actor_id,
                "started_by_user_id": principal.user_id,
            },
            run_until_checkpoint=request.run_until_checkpoint,
        )
    except EVAWorkflowStageError as exc:
        raise _workflow_stage_failed(exc) from exc
    return EVAAPIResponse(status="ok", data=eva_workflow_state_to_dict(state))


@router.get("/eva/workflows", response_model=EVAAPIResponse)
def list_central_eva_workflows(
    status: EVAWorkflowStatus | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    repository: SQLiteEVAWorkflowRepository = Depends(get_eva_workflow_repository),
) -> EVAAPIResponse:
    """List the central workflows, for example the interrupted ones."""

    states = repository.list_states(
        limit=limit, offset=offset, status=status.value if status else None
    )
    return EVAAPIResponse(
        status="ok", data={"workflows": [eva_workflow_state_to_dict(state) for state in states]}
    )


@router.get("/eva/workflows/{workflow_id}", response_model=EVAAPIResponse)
def get_central_eva_workflow(
    workflow_id: str,
    orchestrator: CentralEVAOrchestrator = Depends(get_central_eva_orchestrator),
) -> EVAAPIResponse:
    """Return current central workflow shared state."""

    try:
        state = orchestrator.get_state(workflow_id)
    except EVAWorkflowNotFoundError as exc:
        raise HTTPException(status_code=404, detail="VERA workflow not found.") from exc
    return EVAAPIResponse(status="ok", data=eva_workflow_state_to_dict(state))


@router.post(
    "/eva/workflows/{workflow_id}/resume",
    response_model=EVAAPIResponse,
    dependencies=[ALIGN_ACTIONS],
)
def resume_central_eva_workflow(
    workflow_id: str,
    request: EVACentralWorkflowResumeRequest,
    facts: SQLiteTenderFactsRepository = Depends(get_tender_facts_repository),
    principal: AuthenticatedPrincipal = Depends(
        require_permission(Permission.WORKFLOW_RESUME)
    ),
    orchestrator: CentralEVAOrchestrator = Depends(get_central_eva_orchestrator),
) -> EVAAPIResponse:
    """Resume the central workflow after a human/configuration checkpoint."""

    updates = dict(request.updates or {})
    if updates and Permission.WORKFLOW_START.value not in principal.permissions:
        raise HTTPException(status_code=403, detail="Insufficient permission.")
    if isinstance(updates.get("metadata"), dict):
        # The author of the workflow is recorded once, when it starts.
        updates["metadata"] = {
            key: value
            for key, value in updates["metadata"].items()
            if key not in {"started_by", "started_by_user_id", "requested_by"}
        }
    if updates:
        try:
            current = orchestrator.get_state(workflow_id).tender_reference
        except EVAWorkflowNotFoundError as exc:
            raise HTTPException(status_code=404, detail="VERA workflow not found.") from exc
        refuse_tender_of_others(
            [current, str(updates.get("tender_reference") or "")], principal, facts
        )
    human_action = dict(request.human_action or {})
    if human_action:
        human_action["performed_by"] = principal.actor_id
        human_action["performed_by_user_id"] = principal.user_id
    try:
        state = orchestrator.resume(
            workflow_id,
            updates=updates,
            human_action=human_action or None,
        )
    except EVAWorkflowNotFoundError as exc:
        raise HTTPException(status_code=404, detail="VERA workflow not found.") from exc
    except EVAWorkflowBusyError as exc:
        raise HTTPException(status_code=409, detail="The workflow is already running.") from exc
    except EVAWorkflowStageError as exc:
        raise _workflow_stage_failed(exc) from exc
    return EVAAPIResponse(status="ok", data=eva_workflow_state_to_dict(state))


def _workflow_stage_failed(exc: EVAWorkflowStageError) -> HTTPException:
    logger.exception("Workflow %s failed at %s", exc.workflow_id, exc.stage.value)
    return HTTPException(
        status_code=500,
        detail=f"Workflow {exc.workflow_id} stopped at {exc.stage.value}. It can be resumed.",
    )


@router.get("/eva/workflows/{workflow_id}/events", response_model=EVAAPIResponse)
def get_central_eva_workflow_events(
    workflow_id: str,
    orchestrator: CentralEVAOrchestrator = Depends(get_central_eva_orchestrator),
) -> EVAAPIResponse:
    """Return ordered central workflow agent execution events."""

    try:
        events = orchestrator.get_events(workflow_id)
    except EVAWorkflowNotFoundError as exc:
        raise HTTPException(status_code=404, detail="VERA workflow not found.") from exc
    return EVAAPIResponse(
        status="ok",
        data={
            "workflow_id": workflow_id,
            "events": [eva_workflow_event_to_dict(event) for event in events],
        },
    )


@router.get("/eva/runs", response_model=EVAAPIResponse)
def list_eva_runs(
    status: str | None = Query(default=None),
    operation: str | None = Query(default=None),
    start_at: str | None = Query(default=None),
    end_at: str | None = Query(default=None),
    limit: int = Query(default=DEFAULT_RUN_HISTORY_LIMIT),
    offset: int = Query(default=0),
    repository: SQLiteOrchestrationRepository = Depends(
        get_orchestration_history_repository
    ),
) -> EVAAPIResponse:
    """List persisted VERA orchestration runs."""

    validate_pagination(limit, offset)
    parsed_start = parse_optional_timestamp(start_at, "start_at")
    parsed_end = parse_optional_timestamp(end_at, "end_at")
    if parsed_start and parsed_end and parsed_start > parsed_end:
        raise HTTPException(
            status_code=400,
            detail="start_at must be earlier than or equal to end_at.",
        )

    if status and operation:
        raise HTTPException(
            status_code=400,
            detail="Use either status or operation filter, not both.",
        )
    start_value = parsed_start.isoformat() if parsed_start else None
    end_value = parsed_end.isoformat() if parsed_end else None
    if status:
        try:
            parsed_status = OrchestrationRunStatus(status)
        except ValueError as exc:
            raise HTTPException(
                status_code=400,
                detail="Invalid run status. Expected started, completed, or failed.",
            ) from exc
        runs = repository.list_runs_by_status_paginated(
            parsed_status,
            limit,
            offset,
            start_at=start_value,
            end_at=end_value,
        )
        total = repository.count_runs(
            status=parsed_status,
            start_at=start_value,
            end_at=end_value,
        )
    elif operation:
        try:
            parsed_operation = normalize_orchestration_operation(operation)
        except ValueError as exc:
            raise HTTPException(
                status_code=400,
                detail="Invalid operation filter.",
            ) from exc
        runs = repository.list_runs_by_operation_paginated(
            parsed_operation.value,
            limit,
            offset,
            start_at=start_value,
            end_at=end_value,
        )
        total = repository.count_runs(
            operation=parsed_operation.value,
            start_at=start_value,
            end_at=end_value,
        )
    elif start_value or end_value:
        runs = repository.list_runs_by_date_range(
            start_value,
            end_value,
            limit,
            offset,
        )
        total = repository.count_runs(start_at=start_value, end_at=end_value)
    else:
        runs = repository.list_runs_paginated(limit, offset)
        total = repository.count_runs()
    return EVAAPIResponse(
        status="ok",
        data={
            "runs": [orchestration_run_to_dict(run) for run in runs],
            "pagination": pagination(limit, offset, len(runs), total),
        },
    )


@router.post("/eva/runs/cleanup", response_model=EVAAPIResponse)
def cleanup_eva_runs(
    request: RunCleanupRequest,
    _principal: AuthenticatedPrincipal = Depends(
        require_permission(Permission.ADMIN_ACCESS)
    ),
    repository: SQLiteOrchestrationRepository = Depends(
        get_orchestration_history_repository
    ),
) -> EVAAPIResponse:
    """Internal-only explicit cleanup for old orchestration history."""

    if request.older_than_days < 1:
        raise HTTPException(
            status_code=400,
            detail="older_than_days must be greater than or equal to 1.",
        )
    try:
        statuses = [OrchestrationRunStatus(status) for status in request.statuses]
    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail="Invalid cleanup status. Expected completed or failed.",
        ) from exc
    if OrchestrationRunStatus.STARTED in statuses:
        raise HTTPException(
            status_code=400,
            detail="Cleanup cannot delete started orchestration runs.",
        )

    cutoff = datetime.now(UTC) - timedelta(days=request.older_than_days)
    cutoff_timestamp = cutoff.isoformat()
    try:
        result = (
            repository.count_runs_older_than(cutoff_timestamp, statuses)
            if request.dry_run
            else repository.delete_runs_older_than(cutoff_timestamp, statuses)
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return EVAAPIResponse(status="ok", data=run_cleanup_result_to_dict(result))


@router.get("/eva/runs/{run_id}", response_model=EVAAPIResponse)
def get_eva_run(
    run_id: str,
    repository: SQLiteOrchestrationRepository = Depends(
        get_orchestration_history_repository
    ),
) -> EVAAPIResponse:
    """Retrieve a persisted VERA orchestration run."""

    run = repository.get_run(run_id)
    if run is None:
        raise HTTPException(status_code=404, detail=f"Run not found: {run_id}")
    return EVAAPIResponse(status="ok", data=orchestration_run_to_dict(run))


@router.get("/eva/runs/{run_id}/events", response_model=EVAAPIResponse)
def get_eva_run_events(
    run_id: str,
    repository: SQLiteOrchestrationRepository = Depends(
        get_orchestration_history_repository
    ),
) -> EVAAPIResponse:
    """Retrieve ordered audit events for a persisted VERA orchestration run."""

    run = repository.get_run(run_id)
    if run is None:
        raise HTTPException(status_code=404, detail=f"Run not found: {run_id}")
    events = repository.get_events(run_id)
    return EVAAPIResponse(
        status="ok",
        data={"events": [orchestration_event_to_dict(event) for event in events]},
    )


def _call_service(method: Any, text: str) -> EVAAPIResponse:
    try:
        response = method(text)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except LLMTimeoutError as exc:
        raise HTTPException(
            status_code=504,
            detail=(
                "The NVIDIA LLM request timed out. Increase "
                "LLM_TIMEOUT_SECONDS or try again later."
            ),
        ) from exc
    except LLMProviderError as exc:
        raise HTTPException(
            status_code=502,
            detail="The configured LLM provider could not complete the request.",
        ) from exc
    return EVAAPIResponse(status="ok", data=_serialize_response(response))


def _serialize_response(response: EVAResponse) -> dict[str, Any]:
    return to_jsonable(response)
