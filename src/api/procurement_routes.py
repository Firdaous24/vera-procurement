"""The interview behind a purchase."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query

from src.auth import (
    AuthenticatedPrincipal,
    get_current_principal,
    Permission,
    require_permission,
)
from src.persistence.approved_dossier_repository import SQLiteApprovedDossierRepository
from src.procurement import (
    procurement_generation_result_to_dict,
    procurement_result_to_dict,
    procurement_session_to_dict,
    procurement_timeline_to_dict,
    ProcurementAnswersUpdate,
    ProcurementAnswerUpdate,
    ProcurementCheckpointConfirmation,
    ProcurementRetryRequest,
    ProcurementRevisionConflictError,
    ProcurementSessionCreate,
    ProcurementSessionNotFoundError,
    ProcurementSessionService,
    ProcurementSkipRequest,
    TenderReferenceUnavailableError,
)
from src.procurement.approved_dossiers import similar_dossiers
from src.procurement.requirement_checks import check_requirements

from .dependencies import (
    get_approved_dossier_repository,
    get_procurement_session_service,
    require_session_owner,
)
from .route_helpers import pagination, validate_pagination
from .schemas import EVAAPIResponse

router = APIRouter()


@router.post(
    "/procurement/sessions",
    response_model=EVAAPIResponse,
    dependencies=[Depends(require_permission(Permission.ASSISTANT_USE))],
)
def create_procurement_session(
    request: ProcurementSessionCreate,
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    service: ProcurementSessionService = Depends(get_procurement_session_service),
) -> EVAAPIResponse:
    """Create a persistent backend procurement discovery session."""

    try:
        result = service.create_session(
            request.model_copy(
                update={"user_id": principal.user_id, "created_by": principal.actor_id}
            )
        )
    except TenderReferenceUnavailableError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return EVAAPIResponse(status="ok", data=procurement_result_to_dict(result))


@router.get("/procurement/sessions", response_model=EVAAPIResponse)
def list_procurement_sessions(
    user_id: str | None = Query(default=None),
    limit: int = Query(default=50),
    offset: int = Query(default=0),
    service: ProcurementSessionService = Depends(get_procurement_session_service),
) -> EVAAPIResponse:
    """List backend procurement sessions."""

    validate_pagination(limit, offset)
    sessions = service.list_sessions(user_id=user_id, limit=limit, offset=offset)
    return EVAAPIResponse(
        status="ok",
        data={
            "sessions": [procurement_session_to_dict(session) for session in sessions],
            "pagination": pagination(
                limit, offset, len(sessions), service.count_sessions(user_id=user_id)
            ),
        },
    )


@router.get(
    "/procurement/drafts",
    response_model=EVAAPIResponse,
    dependencies=[Depends(require_permission(Permission.ASSISTANT_USE))],
)
def list_procurement_drafts(
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    service: ProcurementSessionService = Depends(get_procurement_session_service),
) -> EVAAPIResponse:
    """List the signed-in user's own interviews that can be resumed."""

    drafts = service.list_drafts(principal.user_id)
    return EVAAPIResponse(
        status="ok", data={"drafts": [draft.model_dump(mode="json") for draft in drafts]}
    )


@router.patch(
    "/procurement/sessions/{session_id}/answers/batch",
    response_model=EVAAPIResponse,
    dependencies=[
        Depends(require_permission(Permission.ASSISTANT_USE)),
        Depends(require_session_owner),
    ],
)
def save_procurement_session_answers(
    session_id: str,
    request: ProcurementAnswersUpdate,
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    service: ProcurementSessionService = Depends(get_procurement_session_service),
) -> EVAAPIResponse:
    """Save several answers at once using optimistic revision control."""

    try:
        result = service.save_answers(session_id, _as_actor(request, principal))
    except ProcurementSessionNotFoundError as exc:
        raise HTTPException(status_code=404, detail=f"Session not found: {session_id}") from exc
    except ProcurementRevisionConflictError as exc:
        raise HTTPException(
            status_code=409,
            detail={
                "error": "stale_procurement_revision",
                "current_revision": exc.current_revision,
                "submitted_revision": exc.submitted_revision,
            },
        ) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return EVAAPIResponse(status="ok", data=procurement_result_to_dict(result))


@router.get("/procurement/sessions/{session_id}", response_model=EVAAPIResponse)
def get_procurement_session(
    session_id: str,
    service: ProcurementSessionService = Depends(get_procurement_session_service),
) -> EVAAPIResponse:
    """Retrieve the current backend procurement session state."""

    try:
        session = service.get_session(session_id)
    except ProcurementSessionNotFoundError as exc:
        raise HTTPException(status_code=404, detail=f"Session not found: {session_id}") from exc
    return EVAAPIResponse(status="ok", data=procurement_session_to_dict(session))


@router.get("/procurement/sessions/{session_id}/remarks", response_model=EVAAPIResponse)
def get_requirement_remarks(
    session_id: str,
    service: ProcurementSessionService = Depends(get_procurement_session_service),
) -> EVAAPIResponse:
    """Name the vague, missing or contradictory points of the answers. Nothing is changed."""

    try:
        session = service.get_session(session_id)
    except ProcurementSessionNotFoundError as exc:
        raise HTTPException(status_code=404, detail=f"Session not found: {session_id}") from exc
    remarks = check_requirements(session.answered_questions)
    return EVAAPIResponse(
        status="ok", data={"remarks": [item.model_dump(mode="json") for item in remarks]}
    )


@router.get(
    "/procurement/sessions/{session_id}/approved-dossiers",
    response_model=EVAAPIResponse,
    dependencies=[Depends(require_permission(Permission.ASSISTANT_USE))],
)
def list_similar_approved_dossiers(
    session_id: str,
    search: str | None = Query(default=None, max_length=200),
    service: ProcurementSessionService = Depends(get_procurement_session_service),
    approved: SQLiteApprovedDossierRepository = Depends(get_approved_dossier_repository),
) -> EVAAPIResponse:
    """Propose approved dossiers whose answers can be read, then taken again one by one."""

    try:
        session = service.get_session(session_id)
    except ProcurementSessionNotFoundError as exc:
        raise HTTPException(status_code=404, detail=f"Session not found: {session_id}") from exc
    found = similar_dossiers(
        session.answered_questions, approved.list(), session_id=session_id, search=search
    )
    return EVAAPIResponse(status="ok", data={"dossiers": found})


@router.patch(
    "/procurement/sessions/{session_id}/answers",
    response_model=EVAAPIResponse,
    dependencies=[
        Depends(require_permission(Permission.ASSISTANT_USE)),
        Depends(require_session_owner),
    ],
)
def update_procurement_session_answer(
    session_id: str,
    request: ProcurementAnswerUpdate,
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    service: ProcurementSessionService = Depends(get_procurement_session_service),
) -> EVAAPIResponse:
    """Submit or edit an answer using optimistic revision control."""

    try:
        result = service.submit_answer(session_id, _as_actor(request, principal))
    except ProcurementSessionNotFoundError as exc:
        raise HTTPException(status_code=404, detail=f"Session not found: {session_id}") from exc
    except ProcurementRevisionConflictError as exc:
        raise HTTPException(
            status_code=409,
            detail={
                "error": "stale_procurement_revision",
                "current_revision": exc.current_revision,
                "submitted_revision": exc.submitted_revision,
            },
        ) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return EVAAPIResponse(status="ok", data=procurement_result_to_dict(result))


@router.post(
    "/procurement/sessions/{session_id}/skip",
    response_model=EVAAPIResponse,
    dependencies=[
        Depends(require_permission(Permission.ASSISTANT_USE)),
        Depends(require_session_owner),
    ],
)
def skip_procurement_session_question(
    session_id: str,
    request: ProcurementSkipRequest,
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    service: ProcurementSessionService = Depends(get_procurement_session_service),
) -> EVAAPIResponse:
    """Skip an optional procurement discovery question."""

    try:
        result = service.skip_question(session_id, _as_actor(request, principal))
    except ProcurementSessionNotFoundError as exc:
        raise HTTPException(status_code=404, detail=f"Session not found: {session_id}") from exc
    except ProcurementRevisionConflictError as exc:
        raise HTTPException(
            status_code=409,
            detail={
                "error": "stale_procurement_revision",
                "current_revision": exc.current_revision,
                "submitted_revision": exc.submitted_revision,
            },
        ) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return EVAAPIResponse(status="ok", data=procurement_result_to_dict(result))


@router.post(
    "/procurement/sessions/{session_id}/review",
    response_model=EVAAPIResponse,
    dependencies=[
        Depends(require_permission(Permission.ASSISTANT_USE)),
        Depends(require_session_owner),
    ],
)
def review_procurement_session(
    session_id: str,
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    service: ProcurementSessionService = Depends(get_procurement_session_service),
) -> EVAAPIResponse:
    """Run the backend procurement quality review workflow."""

    try:
        result = service.review_session(session_id, user_id=principal.actor_id)
    except ProcurementSessionNotFoundError as exc:
        raise HTTPException(status_code=404, detail=f"Session not found: {session_id}") from exc
    return EVAAPIResponse(status="ok", data=procurement_result_to_dict(result))


@router.post(
    "/procurement/sessions/{session_id}/confirm-checkpoint",
    response_model=EVAAPIResponse,
    dependencies=[
        Depends(require_permission(Permission.ASSISTANT_USE)),
        Depends(require_session_owner),
    ],
)
def confirm_procurement_checkpoint(
    session_id: str,
    request: ProcurementCheckpointConfirmation,
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    service: ProcurementSessionService = Depends(get_procurement_session_service),
) -> EVAAPIResponse:
    """Confirm a backend-managed human validation checkpoint."""

    try:
        result = service.confirm_checkpoint(
            session_id,
            request.model_copy(update={"confirmed_by": principal.actor_id}),
        )
    except ProcurementSessionNotFoundError as exc:
        raise HTTPException(status_code=404, detail=f"Session not found: {session_id}") from exc
    except ProcurementRevisionConflictError as exc:
        raise HTTPException(
            status_code=409,
            detail={
                "error": "stale_procurement_revision",
                "current_revision": exc.current_revision,
                "submitted_revision": exc.submitted_revision,
            },
        ) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return EVAAPIResponse(status="ok", data=procurement_result_to_dict(result))


@router.post(
    "/procurement/sessions/{session_id}/generate",
    response_model=EVAAPIResponse,
    dependencies=[
        Depends(require_permission(Permission.ASSISTANT_USE)),
        Depends(require_session_owner),
    ],
)
def generate_procurement_session_specification(
    session_id: str,
    request: ProcurementRetryRequest,
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    service: ProcurementSessionService = Depends(get_procurement_session_service),
) -> EVAAPIResponse:
    """Generate a backend-owned specification only when the generation gate passes."""

    try:
        result = service.generate_specification(session_id, _as_actor(request, principal))
    except ProcurementSessionNotFoundError as exc:
        raise HTTPException(status_code=404, detail=f"Session not found: {session_id}") from exc
    except ProcurementRevisionConflictError as exc:
        raise HTTPException(
            status_code=409,
            detail={
                "error": "stale_procurement_revision",
                "current_revision": exc.current_revision,
                "submitted_revision": exc.submitted_revision,
            },
        ) from exc
    return EVAAPIResponse(status="ok", data=procurement_generation_result_to_dict(result))


@router.post(
    "/procurement/sessions/{session_id}/retry",
    response_model=EVAAPIResponse,
    dependencies=[
        Depends(require_permission(Permission.ASSISTANT_USE)),
        Depends(require_session_owner),
    ],
)
def retry_procurement_session(
    session_id: str,
    request: ProcurementRetryRequest,
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    service: ProcurementSessionService = Depends(get_procurement_session_service),
) -> EVAAPIResponse:
    """Retry backend procurement review operations from the last valid state."""

    try:
        result = service.retry(session_id, _as_actor(request, principal))
    except ProcurementSessionNotFoundError as exc:
        raise HTTPException(status_code=404, detail=f"Session not found: {session_id}") from exc
    except ProcurementRevisionConflictError as exc:
        raise HTTPException(
            status_code=409,
            detail={
                "error": "stale_procurement_revision",
                "current_revision": exc.current_revision,
                "submitted_revision": exc.submitted_revision,
            },
        ) from exc
    return EVAAPIResponse(status="ok", data=procurement_result_to_dict(result))


@router.get("/procurement/sessions/{session_id}/timeline", response_model=EVAAPIResponse)
def get_procurement_session_timeline(
    session_id: str,
    service: ProcurementSessionService = Depends(get_procurement_session_service),
) -> EVAAPIResponse:
    """Retrieve the immutable procurement session audit timeline."""

    try:
        timeline = service.timeline(session_id)
    except ProcurementSessionNotFoundError as exc:
        raise HTTPException(status_code=404, detail=f"Session not found: {session_id}") from exc
    return EVAAPIResponse(status="ok", data=procurement_timeline_to_dict(timeline))


def _as_actor(request: Any, principal: AuthenticatedPrincipal) -> Any:
    """Attribute a procurement request to the signed-in user."""

    return request.model_copy(update={"user_id": principal.actor_id})
