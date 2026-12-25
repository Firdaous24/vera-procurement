"""Writing, versions and approval of the specification."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException, Query

from src.ai_brain import (
    AIGenerationBlockedError,
    AIGenerationInvalidStateError,
    AIGenerationJob,
    enterprise_report_to_dict,
    EnterpriseAIBrainService,
    explanation_result_to_dict,
    multi_pass_specification_to_dict,
    quality_dashboard_to_dict,
    SectionReviewDecision,
    SpecificationNotReadyError,
    SpecificationVersionConflictError,
)
from src.auth import (
    AuthenticatedPrincipal,
    get_current_principal,
    Permission,
    require_permission,
)
from src.persistence import (
    ai_generation_job_to_dict,
    ai_section_review_to_dict,
    ai_specification_run_summary,
    ai_specification_run_to_dict,
    SQLiteAISpecificationRepository,
    SQLiteProcurementLearningRepository,
)
from src.procurement import (
    ProcurementSession,
    ProcurementSessionNotFoundError,
    ProcurementSessionService,
)
from src.validation import (
    SPECIFICATION_VALIDATION,
    ValidationRecord,
    ValidationRequest,
    ValidationService,
    ValidationStatus,
)

from .dependencies import (
    ALIGN_ACTIONS,
    get_ai_specification_repository,
    get_enterprise_ai_brain_service,
    get_procurement_learning_repository,
    get_procurement_session_service,
    get_validation_service,
    require_session_owner,
)
from .route_helpers import OWN_REQUEST_DETAIL, record_decision
from .schemas import (
    AISectionReviewPayload,
    EVAAPIResponse,
    LearningRejectionPayload,
    SpecificationRevisionPayload,
)

router = APIRouter()


@router.post(
    "/procurement/sessions/{session_id}/ai/generate-specification",
    response_model=EVAAPIResponse,
    dependencies=[
        Depends(require_permission(Permission.ASSISTANT_USE)),
        Depends(require_session_owner),
    ],
)
def generate_procurement_session_ai_specification(
    session_id: str,
    service: ProcurementSessionService = Depends(get_procurement_session_service),
    ai_brain: EnterpriseAIBrainService = Depends(get_enterprise_ai_brain_service),
) -> EVAAPIResponse:
    """Generate an evidence-aware multi-pass specification draft."""

    try:
        session = service.get_session(session_id)
    except ProcurementSessionNotFoundError as exc:
        raise HTTPException(status_code=404, detail=f"Session not found: {session_id}") from exc
    try:
        specification = ai_brain.generate_specification(session)
    except AIGenerationBlockedError as exc:
        return _generation_blocked(exc)
    return EVAAPIResponse(
        status="ok",
        data={
            "generation_allowed": True,
            **multi_pass_specification_to_dict(specification),
        },
    )


@router.post(
    "/procurement/sessions/{session_id}/ai/generations",
    response_model=EVAAPIResponse,
    dependencies=[
        Depends(require_permission(Permission.ASSISTANT_USE)),
        Depends(require_session_owner),
        ALIGN_ACTIONS,
    ],
)
def start_procurement_session_ai_generation_job(
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    session: ProcurementSession = Depends(require_session_owner),
    ai_brain: EnterpriseAIBrainService = Depends(get_enterprise_ai_brain_service),
) -> EVAAPIResponse:
    """Start writing a new version in the background."""

    try:
        job = ai_brain.start_generation_job(session, actor=principal.actor_id)
    except AIGenerationBlockedError as exc:
        return _generation_blocked(exc)
    return EVAAPIResponse(status="ok", data=ai_generation_job_to_dict(job))


@router.get(
    "/procurement/sessions/{session_id}/ai/generations",
    response_model=EVAAPIResponse,
)
def get_latest_procurement_session_ai_generation_job(
    session_id: str,
    repository: SQLiteAISpecificationRepository = Depends(
        get_ai_specification_repository
    ),
) -> EVAAPIResponse:
    """Return the latest generation job, so that a reloaded page can follow it."""

    job = repository.latest_job(session_id)
    return EVAAPIResponse(
        status="ok", data={"job": ai_generation_job_to_dict(job) if job else None}
    )


@router.get(
    "/procurement/sessions/{session_id}/ai/generations/{job_id}",
    response_model=EVAAPIResponse,
)
def get_procurement_session_ai_generation_job(
    session_id: str,
    job_id: str,
    repository: SQLiteAISpecificationRepository = Depends(
        get_ai_specification_repository
    ),
) -> EVAAPIResponse:
    """Retrieve AI generation job progress."""

    job = _generation_job_of_session(repository, session_id, job_id)
    return EVAAPIResponse(status="ok", data=ai_generation_job_to_dict(job))


@router.post(
    "/procurement/sessions/{session_id}/ai/generations/{job_id}/cancel",
    response_model=EVAAPIResponse,
    dependencies=[
        Depends(require_permission(Permission.ASSISTANT_USE)),
        Depends(require_session_owner),
    ],
)
def cancel_procurement_session_ai_generation_job(
    session_id: str,
    job_id: str,
    ai_brain: EnterpriseAIBrainService = Depends(get_enterprise_ai_brain_service),
    repository: SQLiteAISpecificationRepository = Depends(
        get_ai_specification_repository
    ),
) -> EVAAPIResponse:
    """Cancel a generation job. The section being written is dropped."""

    _generation_job_of_session(repository, session_id, job_id)
    try:
        job = ai_brain.cancel_generation_job(job_id)
    except AIGenerationInvalidStateError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return EVAAPIResponse(status="ok", data=ai_generation_job_to_dict(job))


@router.post(
    "/procurement/sessions/{session_id}/ai/generations/{job_id}/retry",
    response_model=EVAAPIResponse,
    dependencies=[
        Depends(require_permission(Permission.ASSISTANT_USE)),
        Depends(require_session_owner),
    ],
)
def retry_procurement_session_ai_generation_job(
    session_id: str,
    job_id: str,
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    session: ProcurementSession = Depends(require_session_owner),
    ai_brain: EnterpriseAIBrainService = Depends(get_enterprise_ai_brain_service),
    repository: SQLiteAISpecificationRepository = Depends(
        get_ai_specification_repository
    ),
) -> EVAAPIResponse:
    """Continue a failed, cancelled or interrupted generation job."""

    _generation_job_of_session(repository, session_id, job_id)
    try:
        job = ai_brain.retry_generation_job(session, job_id, actor=principal.actor_id)
    except AIGenerationBlockedError as exc:
        return _generation_blocked(exc)
    except AIGenerationInvalidStateError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return EVAAPIResponse(status="ok", data=ai_generation_job_to_dict(job))


@router.post(
    "/procurement/sessions/{session_id}/ai/generations/{job_id}/resume",
    response_model=EVAAPIResponse,
    dependencies=[
        Depends(require_permission(Permission.ASSISTANT_USE)),
        Depends(require_session_owner),
    ],
)
def resume_procurement_session_ai_generation_job(
    session_id: str,
    job_id: str,
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    session: ProcurementSession = Depends(require_session_owner),
    ai_brain: EnterpriseAIBrainService = Depends(get_enterprise_ai_brain_service),
    repository: SQLiteAISpecificationRepository = Depends(
        get_ai_specification_repository
    ),
) -> EVAAPIResponse:
    """Same as retry: finished sections are kept."""

    _generation_job_of_session(repository, session_id, job_id)
    try:
        job = ai_brain.resume_generation_job(session, job_id, actor=principal.actor_id)
    except AIGenerationBlockedError as exc:
        return _generation_blocked(exc)
    except AIGenerationInvalidStateError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return EVAAPIResponse(status="ok", data=ai_generation_job_to_dict(job))


@router.get(
    "/procurement/sessions/{session_id}/ai/specifications",
    response_model=EVAAPIResponse,
)
def list_procurement_session_ai_specifications(
    session_id: str,
    include_text: bool = Query(default=True),
    repository: SQLiteAISpecificationRepository = Depends(
        get_ai_specification_repository
    ),
    service: ProcurementSessionService = Depends(get_procurement_session_service),
) -> EVAAPIResponse:
    """List persisted AI specification versions for a session."""

    try:
        service.get_session(session_id)
    except ProcurementSessionNotFoundError as exc:
        raise HTTPException(status_code=404, detail=f"Session not found: {session_id}") from exc
    runs = repository.list_runs(session_id)
    return EVAAPIResponse(
        status="ok",
        data={
            "specifications": [
                ai_specification_run_to_dict(run)
                if include_text
                else ai_specification_run_summary(run)
                for run in runs
            ]
        },
    )


@router.get(
    "/procurement/sessions/{session_id}/ai/specifications/{generation_id}",
    response_model=EVAAPIResponse,
)
def get_procurement_session_ai_specification(
    session_id: str,
    generation_id: str,
    repository: SQLiteAISpecificationRepository = Depends(
        get_ai_specification_repository
    ),
) -> EVAAPIResponse:
    """Retrieve a persisted AI specification generation by ID."""

    run = repository.get_run(generation_id)
    if run is None or run.session_id != session_id:
        raise HTTPException(status_code=404, detail=f"Specification not found: {generation_id}")
    return EVAAPIResponse(status="ok", data=ai_specification_run_to_dict(run))


@router.post(
    "/procurement/sessions/{session_id}/ai/specifications/{generation_id}/revisions",
    response_model=EVAAPIResponse,
    dependencies=[
        Depends(require_permission(Permission.ASSISTANT_USE)),
        Depends(require_session_owner),
        ALIGN_ACTIONS,
    ],
)
def revise_procurement_session_ai_specification(
    session_id: str,
    generation_id: str,
    request: SpecificationRevisionPayload,
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    repository: SQLiteAISpecificationRepository = Depends(
        get_ai_specification_repository
    ),
    ai_brain: EnterpriseAIBrainService = Depends(get_enterprise_ai_brain_service),
) -> EVAAPIResponse:
    """Keep, correct or remove passages. The result is a new version."""

    run = repository.get_run(generation_id)
    if run is None or run.session_id != session_id:
        raise HTTPException(status_code=404, detail=f"Specification not found: {generation_id}")
    try:
        revised = ai_brain.revise_specification(
            run, request.changes, actor=principal.actor_id
        )
    except SpecificationVersionConflictError as exc:
        raise HTTPException(
            status_code=409, detail="A newer version of this specification exists."
        ) from exc
    except AIGenerationInvalidStateError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return EVAAPIResponse(status="ok", data=ai_specification_run_to_dict(revised))


@router.post(
    "/procurement/sessions/{session_id}/ai/specifications/{generation_id}/submit",
    response_model=EVAAPIResponse,
    dependencies=[
        Depends(require_permission(Permission.VALIDATION_REQUEST)),
        ALIGN_ACTIONS,
    ],
)
def submit_procurement_session_ai_specification(
    session_id: str,
    generation_id: str,
    session: ProcurementSession = Depends(require_session_owner),
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    repository: SQLiteAISpecificationRepository = Depends(
        get_ai_specification_repository
    ),
) -> EVAAPIResponse:
    """Ask any validator to decide on this exact version, which is then frozen."""

    run = repository.get_run(generation_id)
    if run is None or run.session_id != session_id:
        raise HTTPException(status_code=404, detail=f"Specification not found: {generation_id}")
    now = datetime.now(UTC).isoformat()
    request = ValidationRecord(
        validation_id=str(uuid.uuid4()),
        request=ValidationRequest(
            target_id=generation_id,
            validation_type=SPECIFICATION_VALIDATION,
            requested_by=principal.actor_id,
            summary=run.specification.title if run.specification else "",
            metadata={
                "requested_by_user_id": principal.user_id,
                "requested_by_name": principal.username or principal.actor_id,
                "session_id": session.session_id,
                "tender_reference": run.tender_reference,
                "version_number": run.version_number,
            },
        ),
        status=ValidationStatus.PENDING,
        created_at=now,
        updated_at=now,
    )
    try:
        submitted = repository.submit_run(
            run, request, submitted_by=principal.username or principal.actor_id
        )
    except SpecificationNotReadyError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return EVAAPIResponse(status="ok", data=ai_specification_run_to_dict(submitted))


@router.post(
    "/procurement/sessions/{session_id}/ai/specifications/{generation_id}/approve",
    response_model=EVAAPIResponse,
    dependencies=[
        Depends(require_permission(Permission.VALIDATION_DECIDE)),
        ALIGN_ACTIONS,
    ],
)
def approve_procurement_session_ai_specification(
    session_id: str,
    generation_id: str,
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    repository: SQLiteAISpecificationRepository = Depends(
        get_ai_specification_repository
    ),
    service: ProcurementSessionService = Depends(get_procurement_session_service),
    validation_service: ValidationService = Depends(get_validation_service),
) -> EVAAPIResponse:
    """Approve a submitted version. Same rules and same record as a decision."""

    run = repository.get_run(generation_id)
    if run is None or run.session_id != session_id:
        raise HTTPException(status_code=404, detail=f"Specification not found: {generation_id}")
    if run.validation_id is None:
        session = service.get_session(session_id)
        if principal.user_id == session.user_id:
            raise HTTPException(status_code=403, detail=OWN_REQUEST_DETAIL)
        raise HTTPException(
            status_code=409, detail="La validation de cette version n'a pas été demandée."
        )
    record_decision(
        validation_service, run.validation_id, ValidationStatus.APPROVED, principal
    )
    return EVAAPIResponse(
        status="ok", data=ai_specification_run_to_dict(repository.get_run(generation_id))
    )


@router.post(
    "/procurement/sessions/{session_id}/ai/specifications/{generation_id}/sections/{section_id}/review",
    response_model=EVAAPIResponse,
    dependencies=[Depends(require_permission(Permission.ASSISTANT_USE, Permission.VALIDATION_DECIDE))],
)
def review_procurement_session_ai_specification_section(
    session_id: str,
    generation_id: str,
    section_id: str,
    request: AISectionReviewPayload,
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    repository: SQLiteAISpecificationRepository = Depends(
        get_ai_specification_repository
    ),
    service: ProcurementSessionService = Depends(get_procurement_session_service),
    ai_brain: EnterpriseAIBrainService = Depends(get_enterprise_ai_brain_service),
) -> EVAAPIResponse:
    """Record a section-level review decision."""

    if Permission.VALIDATION_DECIDE.value not in principal.permissions:
        require_session_owner(session_id, principal, service)
    run = repository.get_run(generation_id)
    if run is None or run.session_id != session_id or run.specification is None:
        raise HTTPException(status_code=404, detail=f"Specification not found: {generation_id}")
    if not any(section.section_id == section_id for section in run.specification.sections):
        raise HTTPException(status_code=404, detail=f"Section not found: {section_id}")
    try:
        decision = SectionReviewDecision(request.decision)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Invalid section review decision.") from exc
    record = ai_brain.record_section_review(
        generation_id=generation_id,
        section_id=section_id,
        reviewer_id=principal.actor_id,
        decision=decision,
        comments=request.comments,
        specification_version=run.version_number,
    )
    return EVAAPIResponse(status="ok", data=ai_section_review_to_dict(record))


@router.get(
    "/procurement/sessions/{session_id}/ai/specifications/{generation_id}/section-reviews",
    response_model=EVAAPIResponse,
)
def list_procurement_session_ai_specification_section_reviews(
    session_id: str,
    generation_id: str,
    repository: SQLiteAISpecificationRepository = Depends(
        get_ai_specification_repository
    ),
) -> EVAAPIResponse:
    """List section-level review decisions for a specification."""

    run = repository.get_run(generation_id)
    if run is None or run.session_id != session_id:
        raise HTTPException(status_code=404, detail=f"Specification not found: {generation_id}")
    reviews = repository.list_section_reviews(generation_id)
    return EVAAPIResponse(
        status="ok",
        data={"section_reviews": [ai_section_review_to_dict(review) for review in reviews]},
    )


@router.get(
    "/procurement/sessions/{session_id}/ai/quality-dashboard",
    response_model=EVAAPIResponse,
)
def get_procurement_session_ai_quality_dashboard(
    session_id: str,
    service: ProcurementSessionService = Depends(get_procurement_session_service),
    ai_brain: EnterpriseAIBrainService = Depends(get_enterprise_ai_brain_service),
) -> EVAAPIResponse:
    """Return AI quality scores for the current procurement session memory."""

    try:
        session = service.get_session(session_id)
    except ProcurementSessionNotFoundError as exc:
        raise HTTPException(status_code=404, detail=f"Session not found: {session_id}") from exc
    dashboard = ai_brain.build_quality_dashboard(session)
    return EVAAPIResponse(status="ok", data=quality_dashboard_to_dict(dashboard))


@router.get("/procurement/sessions/{session_id}/ai/explain", response_model=EVAAPIResponse)
def explain_procurement_session_ai_object(
    session_id: str,
    object_type: str = Query(..., min_length=1),
    object_id: str = Query(..., min_length=1),
    service: ProcurementSessionService = Depends(get_procurement_session_service),
    ai_brain: EnterpriseAIBrainService = Depends(get_enterprise_ai_brain_service),
) -> EVAAPIResponse:
    """Explain why an AI Brain object was generated or recommended."""

    try:
        session = service.get_session(session_id)
    except ProcurementSessionNotFoundError as exc:
        raise HTTPException(status_code=404, detail=f"Session not found: {session_id}") from exc
    explanation = ai_brain.explain_object(
        session,
        object_type=object_type,
        object_id=object_id,
    )
    return EVAAPIResponse(status="ok", data=explanation_result_to_dict(explanation))


@router.post(
    "/procurement/sessions/{session_id}/ai/learn",
    response_model=EVAAPIResponse,
    dependencies=[
        Depends(require_permission(Permission.ASSISTANT_USE)),
        Depends(require_session_owner),
    ],
)
def learn_from_procurement_session(
    session_id: str,
    service: ProcurementSessionService = Depends(get_procurement_session_service),
    ai_brain: EnterpriseAIBrainService = Depends(get_enterprise_ai_brain_service),
) -> EVAAPIResponse:
    """Persist reusable learning objects from a procurement session.

    Learning objects are stored in SQLite and never written into the Knowledge Base.
    """

    try:
        session = service.get_session(session_id)
    except ProcurementSessionNotFoundError as exc:
        raise HTTPException(status_code=404, detail=f"Session not found: {session_id}") from exc
    learnings = ai_brain.learn_from_session(session)
    return EVAAPIResponse(
        status="ok",
        data={
            "learning_objects": [learning.model_dump(mode="json") for learning in learnings]
        },
    )


@router.get("/procurement/enterprise/report", response_model=EVAAPIResponse)
def get_procurement_enterprise_report(
    service: ProcurementSessionService = Depends(get_procurement_session_service),
    ai_brain: EnterpriseAIBrainService = Depends(get_enterprise_ai_brain_service),
) -> EVAAPIResponse:
    """Return an aggregate enterprise procurement AI report."""

    sessions = service.list_sessions(limit=1000, offset=0)
    report = ai_brain.enterprise_report(sessions)
    return EVAAPIResponse(status="ok", data=enterprise_report_to_dict(report))


@router.get("/procurement/enterprise/metrics", response_model=EVAAPIResponse)
def get_procurement_enterprise_ai_metrics(
    session_id: str | None = Query(default=None),
    agent_name: str | None = Query(default=None),
    provider: str | None = Query(default=None),
    model: str | None = Query(default=None),
    fallback_used: bool | None = Query(default=None),
    status: str | None = Query(default=None),
    start_at: str | None = Query(default=None),
    end_at: str | None = Query(default=None),
    ai_brain: EnterpriseAIBrainService = Depends(get_enterprise_ai_brain_service),
    repository: SQLiteAISpecificationRepository = Depends(
        get_ai_specification_repository
    ),
) -> EVAAPIResponse:
    """Return persistent AI Brain execution metrics."""

    metrics = repository.list_metrics(
        session_id=session_id,
        agent_name=agent_name,
        provider=provider,
        model=model,
        fallback_used=fallback_used,
        status=status,
        start_at=start_at,
        end_at=end_at,
    )
    if not metrics and not any([session_id, agent_name, provider, model, fallback_used, status, start_at, end_at]):
        metrics = [metric.model_dump(mode="json") for metric in ai_brain.metrics]
    return EVAAPIResponse(
        status="ok",
        data={"metrics": metrics},
    )


@router.get("/procurement/learning-objects", response_model=EVAAPIResponse)
def list_procurement_learning_objects(
    session_id: str | None = Query(default=None),
    repository: SQLiteProcurementLearningRepository = Depends(
        get_procurement_learning_repository
    ),
) -> EVAAPIResponse:
    """List governed procurement learning objects."""

    return EVAAPIResponse(
        status="ok",
        data={
            "learning_objects": [
                learning.model_dump(mode="json")
                for learning in repository.list(session_id=session_id)
            ]
        },
    )


@router.get("/procurement/learning-objects/{learning_id}", response_model=EVAAPIResponse)
def get_procurement_learning_object(
    learning_id: str,
    repository: SQLiteProcurementLearningRepository = Depends(
        get_procurement_learning_repository
    ),
) -> EVAAPIResponse:
    """Retrieve one governed learning object."""

    learning = repository.get(learning_id)
    if learning is None:
        raise HTTPException(status_code=404, detail=f"Learning object not found: {learning_id}")
    return EVAAPIResponse(status="ok", data=learning.model_dump(mode="json"))


@router.post(
    "/procurement/learning-objects/{learning_id}/approve",
    response_model=EVAAPIResponse,
    dependencies=[Depends(require_permission(Permission.VALIDATION_DECIDE))],
)
def approve_procurement_learning_object(
    learning_id: str,
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    repository: SQLiteProcurementLearningRepository = Depends(
        get_procurement_learning_repository
    ),
) -> EVAAPIResponse:
    """Approve a learning object for future retrieval enrichment."""

    learning = repository.update_governance(
        learning_id,
        status="approved",
        approved_by=principal.actor_id,
        approved_at=datetime.now(UTC).isoformat(),
        rejection_reason=None,
        allowed_for_retrieval=True,
    )
    if learning is None:
        raise HTTPException(status_code=404, detail=f"Learning object not found: {learning_id}")
    return EVAAPIResponse(status="ok", data=learning.model_dump(mode="json"))


@router.post(
    "/procurement/learning-objects/{learning_id}/reject",
    response_model=EVAAPIResponse,
    dependencies=[Depends(require_permission(Permission.VALIDATION_DECIDE))],
)
def reject_procurement_learning_object(
    learning_id: str,
    request: LearningRejectionPayload,
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    repository: SQLiteProcurementLearningRepository = Depends(
        get_procurement_learning_repository
    ),
) -> EVAAPIResponse:
    """Reject a learning object so it is not eligible for retrieval."""

    learning = repository.update_governance(
        learning_id,
        status="rejected",
        approved_by=principal.actor_id,
        approved_at=None,
        rejection_reason=request.rejection_reason,
        allowed_for_retrieval=False,
    )
    if learning is None:
        raise HTTPException(status_code=404, detail=f"Learning object not found: {learning_id}")
    return EVAAPIResponse(status="ok", data=learning.model_dump(mode="json"))


@router.post(
    "/procurement/learning-objects/{learning_id}/archive",
    response_model=EVAAPIResponse,
    dependencies=[Depends(require_permission(Permission.VALIDATION_DECIDE))],
)
def archive_procurement_learning_object(
    learning_id: str,
    repository: SQLiteProcurementLearningRepository = Depends(
        get_procurement_learning_repository
    ),
) -> EVAAPIResponse:
    """Archive a learning object."""

    learning = repository.update_governance(
        learning_id,
        status="archived",
        allowed_for_retrieval=False,
    )
    if learning is None:
        raise HTTPException(status_code=404, detail=f"Learning object not found: {learning_id}")
    return EVAAPIResponse(status="ok", data=learning.model_dump(mode="json"))


def _generation_job_of_session(
    repository: SQLiteAISpecificationRepository, session_id: str, job_id: str
) -> AIGenerationJob:
    job = repository.get_job(job_id)
    if job is None or job.session_id != session_id:
        raise HTTPException(status_code=404, detail=f"Generation job not found: {job_id}")
    return job


def _generation_blocked(error: AIGenerationBlockedError) -> EVAAPIResponse:
    return EVAAPIResponse(
        status="ok",
        data={
            "generation_allowed": False,
            "blocking_reasons": [
                blocker.model_dump(mode="json") for blocker in error.gate.blocking_reasons
            ],
        },
    )
