"""Offers sent directly to the server, and awards."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query

from src.auth import AuthenticatedPrincipal, Permission, require_permission
from src.decision import (
    award_decision_to_dict,
    AwardDecisionNotFoundError,
    AwardDecisionStatus,
    DuplicateAwardDecisionError,
    InvalidAwardDecisionError,
    PipelineValidationMismatchError,
    SupplierAwardDecision,
    SupplierAwardDecisionService,
    ValidationNotApprovedError,
)
from src.evaluation import SupplierEvaluationService
from src.mailbox import EmailAttachment, EmailMessage, ProcurementMailboxService
from src.persistence import (
    SQLiteGmailSupplierResponseRepository,
    SQLiteSupplierPipelineRepository,
    SQLiteTenderFactsRepository,
    supplier_pipeline_event_to_dict,
)
from src.ranking import SupplierRankingService
from src.supplier_pipeline import SupplierPipelineRunStatus
from src.supplier_pipeline.offer_intake import OfferIntake
from src.supplier_response import SupplierResponseExtractionService
from src.tender import TenderActionManagementService, TenderResolutionService
from src.tender.offer_scoring_service import OfferScoringService
from src.validation import (
    record_to_dict,
    ValidationRecordNotFoundError,
    ValidationRequest,
    ValidationService,
)

from .dependencies import (
    align_actions,
    get_gmail_supplier_response_extraction_service,
    get_gmail_supplier_response_repository,
    get_offer_scoring_service,
    get_procurement_mailbox_service,
    get_supplier_award_decision_service,
    get_supplier_evaluation_service,
    get_supplier_pipeline_history_repository,
    get_supplier_ranking_service,
    get_supplier_response_extraction_service,
    get_tender_action_management_service,
    get_tender_facts_repository,
    get_validation_service,
)
from .route_helpers import (
    DEFAULT_RUN_HISTORY_LIMIT,
    decision_for_pipeline_run,
    pagination,
    refuse_own_request,
    refuse_tender_of_others,
    supplier_pipeline_run_response,
    SupplierPipelineRunTracker,
    to_jsonable,
    validate_pagination,
)
from .schemas import EVAAPIResponse, SupplierAwardDecisionPayload, SupplierPipelineRequest

router = APIRouter()


@router.get("/supplier/pipeline-runs", response_model=EVAAPIResponse)
def list_supplier_pipeline_runs(
    status: str | None = Query(default=None),
    tender_reference: str | None = Query(default=None),
    limit: int = Query(default=DEFAULT_RUN_HISTORY_LIMIT),
    offset: int = Query(default=0),
    repository: SQLiteSupplierPipelineRepository = Depends(
        get_supplier_pipeline_history_repository
    ),
    decision_service: SupplierAwardDecisionService = Depends(
        get_supplier_award_decision_service
    ),
) -> EVAAPIResponse:
    """List persisted supplier pipeline runs."""

    validate_pagination(limit, offset)
    if status and tender_reference:
        raise HTTPException(
            status_code=400,
            detail="Use either status or tender_reference filter, not both.",
        )
    if status:
        try:
            parsed_status = SupplierPipelineRunStatus(status)
        except ValueError as exc:
            raise HTTPException(
                status_code=400,
                detail="Invalid pipeline run status.",
            ) from exc
        runs = repository.list_runs_by_status_paginated(parsed_status, limit, offset)
        total = repository.count_runs(status=parsed_status)
    elif tender_reference:
        runs = repository.list_runs_by_tender_reference_paginated(
            tender_reference,
            limit,
            offset,
        )
        total = repository.count_runs(tender_reference=tender_reference)
    else:
        runs = repository.list_runs_paginated(limit, offset)
        total = repository.count_runs()
    return EVAAPIResponse(
        status="ok",
        data={
            "runs": [
                supplier_pipeline_run_response(run, decision_service)
                for run in runs
            ],
            "pagination": pagination(limit, offset, len(runs), total),
        },
    )


@router.get(
    "/supplier/pipeline-runs/{pipeline_run_id}/events",
    response_model=EVAAPIResponse,
)
def get_supplier_pipeline_run_events(
    pipeline_run_id: str,
    repository: SQLiteSupplierPipelineRepository = Depends(
        get_supplier_pipeline_history_repository
    ),
) -> EVAAPIResponse:
    """Retrieve ordered audit events for a supplier pipeline run."""

    run = repository.get_run(pipeline_run_id)
    if run is None:
        raise HTTPException(
            status_code=404,
            detail=f"Supplier pipeline run not found: {pipeline_run_id}",
        )
    events = repository.get_events(pipeline_run_id)
    return EVAAPIResponse(
        status="ok",
        data={"events": [supplier_pipeline_event_to_dict(event) for event in events]},
    )


@router.get("/supplier/pipeline-runs/{pipeline_run_id}", response_model=EVAAPIResponse)
def get_supplier_pipeline_run(
    pipeline_run_id: str,
    repository: SQLiteSupplierPipelineRepository = Depends(
        get_supplier_pipeline_history_repository
    ),
    decision_service: SupplierAwardDecisionService = Depends(
        get_supplier_award_decision_service
    ),
) -> EVAAPIResponse:
    """Retrieve a persisted supplier pipeline run."""

    run = repository.get_run(pipeline_run_id)
    if run is None:
        raise HTTPException(
            status_code=404,
            detail=f"Supplier pipeline run not found: {pipeline_run_id}",
        )
    return EVAAPIResponse(
        status="ok",
        data=supplier_pipeline_run_response(run, decision_service),
    )


@router.get(
    "/supplier/pipeline-runs/{pipeline_run_id}/trace",
    response_model=EVAAPIResponse,
)
def get_supplier_pipeline_trace(
    pipeline_run_id: str,
    pipeline_repository: SQLiteSupplierPipelineRepository = Depends(
        get_supplier_pipeline_history_repository
    ),
    validation_service: ValidationService = Depends(get_validation_service),
    decision_service: SupplierAwardDecisionService = Depends(
        get_supplier_award_decision_service
    ),
) -> EVAAPIResponse:
    """Return the full supplier pipeline-to-award trace."""

    run = pipeline_repository.get_run(pipeline_run_id)
    if run is None:
        raise HTTPException(
            status_code=404,
            detail=f"Supplier pipeline run not found: {pipeline_run_id}",
        )
    validation = None
    if run.validation_id:
        try:
            validation_record = validation_service.get_validation_record(
                run.validation_id
            )
            validation = record_to_dict(validation_record)
        except ValidationRecordNotFoundError:
            validation = None
    final_decision = decision_for_pipeline_run(decision_service, pipeline_run_id)
    return EVAAPIResponse(
        status="ok",
        data={
            "supplier_pipeline_run": supplier_pipeline_run_response(
                run,
                decision_service,
            ),
            "pipeline_events": [
                supplier_pipeline_event_to_dict(event)
                for event in pipeline_repository.get_events(pipeline_run_id)
            ],
            "ranking_snapshot": run.ranking_snapshot,
            "award_recommendation_snapshot": run.award_recommendation_snapshot,
            "validation_record": validation,
            "validation_decision": (
                validation["decision"] if validation and validation["decision"] else None
            ),
            "final_award_decision": final_decision,
        },
    )


@router.post("/supplier/pipeline", response_model=EVAAPIResponse)
def run_supplier_pipeline(
    request: SupplierPipelineRequest,
    facts: SQLiteTenderFactsRepository = Depends(get_tender_facts_repository),
    principal: AuthenticatedPrincipal = Depends(
        require_permission(Permission.SUPPLIER_EVALUATE)
    ),
    mailbox_service: ProcurementMailboxService = Depends(
        get_procurement_mailbox_service
    ),
    extraction_service: SupplierResponseExtractionService = Depends(
        get_supplier_response_extraction_service
    ),
    evaluation_service: SupplierEvaluationService = Depends(
        get_supplier_evaluation_service
    ),
    ranking_service: SupplierRankingService = Depends(get_supplier_ranking_service),
    offer_repository: SQLiteGmailSupplierResponseRepository = Depends(
        get_gmail_supplier_response_repository
    ),
    offer_scoring: OfferScoringService = Depends(get_offer_scoring_service),
    validation_service: ValidationService = Depends(get_validation_service),
    history_repository: SQLiteSupplierPipelineRepository | None = Depends(
        get_supplier_pipeline_history_repository
    ),
    management_service: TenderActionManagementService = Depends(
        get_tender_action_management_service
    ),
) -> EVAAPIResponse:
    """Run rule-based mailbox intake, extraction, evaluation, and ranking."""

    emails = [_email_payload_to_model(item) for item in request.emails]
    tracker = SupplierPipelineRunTracker(
        history_repository,
        email_count=len(emails),
        validation_requested=request.require_validation,
    )
    tracker.event("pipeline_received", {"email_count": len(emails)})
    try:
        scan_result = mailbox_service.scan(emails)
        refuse_tender_of_others(
            (item.tender_reference for item in scan_result.detected_supplier_submissions),
            principal,
            facts,
        )
        tracker.mark_mailbox_scan(
            procurement_email_count=len(scan_result.procurement_emails),
            detected_submission_count=len(scan_result.detected_supplier_submissions),
            ignored_email_count=len(scan_result.ignored_emails),
        )
        emails_by_id = {
            email.message_id: email for email in scan_result.procurement_emails
        }

        items: list[dict[str, Any]] = []
        evaluations = []
        for submission in scan_result.detected_supplier_submissions:
            tracker.event(
                "submission_detected",
                {
                    "message_id": submission.message_id,
                    "supplier_name": submission.supplier_name,
                    "supplier_email": submission.supplier_email,
                    "tender_reference": submission.tender_reference,
                },
            )
            extraction = extraction_service.extract(
                submission,
                email=emails_by_id.get(submission.message_id),
            )
            tracker.event(
                "extraction_completed",
                {
                    "message_id": extraction.draft.message_id,
                    "supplier_name": extraction.draft.supplier_name,
                    "missing_information": list(extraction.draft.missing_information),
                    "confidence_score": extraction.draft.confidence_score,
                },
            )
            evaluation = evaluation_service.evaluate(extraction.draft)
            evaluations.append(evaluation)
            tracker.event(
                "evaluation_completed",
                {
                    "message_id": evaluation.message_id,
                    "supplier_name": evaluation.supplier_name,
                    "overall_score": evaluation.overall_score,
                },
            )
            items.append(
                {
                    "submission": to_jsonable(submission),
                    "response_draft": to_jsonable(extraction.draft),
                    "evaluation": to_jsonable(evaluation),
                }
            )

        ranking_result = ranking_service.rank(evaluations)
        ranking_snapshot = to_jsonable(ranking_result)
        award_recommendation_snapshot = to_jsonable(ranking_result.recommendation)
        tracker.mark_ranking(
            supplier_count=len(evaluations),
            ranking_snapshot=ranking_snapshot,
            award_recommendation_snapshot=award_recommendation_snapshot,
            best_supplier_name=(
                ranking_result.best_supplier.supplier_name
                if ranking_result.best_supplier
                else None
            ),
            best_supplier_email=(
                ranking_result.best_supplier.supplier_email
                if ranking_result.best_supplier
                else None
            ),
            tender_reference=_supplier_pipeline_tender_reference(ranking_result),
        )
        if history_repository is not None:
            # The run now exists: its tender can be found by reference.
            intake = OfferIntake(
                extractor=get_gmail_supplier_response_extraction_service(),
                repository=offer_repository,
                resolver=TenderResolutionService(history_repository),
            )
            for submission in scan_result.detected_supplier_submissions:
                email = emails_by_id.get(submission.message_id)
                if email is not None:
                    intake.store(email, submission, tracker.pipeline_run_id)
        response_data: dict[str, Any] = {
            "pipeline_run_id": tracker.pipeline_run_id,
            "mailbox_intake": {
                "procurement_email_count": len(scan_result.procurement_emails),
                "detected_submission_count": len(
                    scan_result.detected_supplier_submissions
                ),
                "ignored_email_count": len(scan_result.ignored_emails),
                "procurement_emails": to_jsonable(scan_result.procurement_emails),
                "ignored_emails": to_jsonable(scan_result.ignored_emails),
            },
            "supplier_pipeline": items,
            "ranking_result": ranking_snapshot,
            "award_recommendation": award_recommendation_snapshot,
        }

        if request.require_validation:
            tender_reference = _supplier_pipeline_tender_reference(ranking_result)
            sheet = offer_scoring.sheet(tender_reference) if tender_reference else None
            validation_record = validation_service.create_validation_record(
                ValidationRequest(
                    target_id=_supplier_pipeline_validation_target(ranking_result),
                    validation_type=(
                        request.validation_type or "supplier_award_recommendation"
                    ),
                    requested_by=principal.actor_id,
                    summary="Validate supplier ranking and award recommendation.",
                    eva_response={
                        "ranking_result": response_data["ranking_result"],
                        "award_recommendation": response_data["award_recommendation"],
                        # With points in the document, only they propose a supplier.
                        **(
                            {"offer_scoring": sheet}
                            if sheet and sheet["state"] == "ready"
                            else {}
                        ),
                    },
                    metadata={
                        "source": "supplier_pipeline",
                        "tender_reference": tender_reference,
                        "pipeline_run_id": tracker.pipeline_run_id,
                        "requested_by_user_id": principal.user_id,
                        "request_body_requested_by": request.requested_by,
                        "detected_submission_count": len(
                            scan_result.detected_supplier_submissions
                        ),
                    },
                )
            )
            response_data["validation"] = record_to_dict(validation_record)
            tracker.mark_validation_created(validation_record.validation_id)

        tracker.complete()
        align_actions(management_service)
        return EVAAPIResponse(
            status="ok",
            data=response_data,
        )
    except Exception as exc:
        tracker.fail(exc)
        raise


@router.post("/supplier/award-decision", response_model=EVAAPIResponse)
def create_supplier_award_decision(
    request: SupplierAwardDecisionPayload,
    principal: AuthenticatedPrincipal = Depends(
        require_permission(Permission.VALIDATION_DECIDE)
    ),
    decision_service: SupplierAwardDecisionService = Depends(
        get_supplier_award_decision_service
    ),
    validation_service: ValidationService = Depends(get_validation_service),
    management_service: TenderActionManagementService = Depends(
        get_tender_action_management_service
    ),
) -> EVAAPIResponse:
    """Record a final supplier award decision after approved validation."""

    try:
        decision_status = AwardDecisionStatus(request.decision_status)
    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail=(
                "Invalid decision_status. Expected one of: awarded, "
                "negotiation_required, rejected, tender_relaunched, cancelled."
            ),
        ) from exc

    try:
        refuse_own_request(validation_service, request.validation_id, principal)
        record = decision_service.create_decision(
            SupplierAwardDecision(
                validation_id=request.validation_id,
                pipeline_run_id=request.pipeline_run_id,
                selected_supplier_name=request.selected_supplier_name,
                selected_supplier_email=request.selected_supplier_email,
                tender_reference=request.tender_reference,
                decided_by=principal.actor_id,
                decision_status=decision_status,
                comments=request.comments,
                metadata={
                    **request.metadata,
                    "decided_by_user_id": principal.user_id,
                    "decided_by_name": principal.username or principal.actor_id,
                    "request_body_decided_by": request.decided_by,
                },
            )
        )
    except ValidationRecordNotFoundError as exc:
        raise HTTPException(
            status_code=404,
            detail=f"Validation record not found: {request.validation_id}",
        ) from exc
    except ValidationNotApprovedError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except DuplicateAwardDecisionError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except PipelineValidationMismatchError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except InvalidAwardDecisionError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    align_actions(management_service, principal)
    return EVAAPIResponse(status="ok", data=award_decision_to_dict(record))


@router.get("/supplier/award-decisions", response_model=EVAAPIResponse)
def list_supplier_award_decisions(
    tender_reference: str | None = Query(default=None),
    decision_service: SupplierAwardDecisionService = Depends(
        get_supplier_award_decision_service
    ),
) -> EVAAPIResponse:
    """List final supplier award decisions stored in memory."""

    decisions = (
        decision_service.get_decisions_by_tender_reference(tender_reference)
        if tender_reference
        else decision_service.list_decisions()
    )
    return EVAAPIResponse(
        status="ok",
        data={
            "decisions": [award_decision_to_dict(record) for record in decisions]
        },
    )


@router.get(
    "/supplier/award-decisions/by-validation/{validation_id}",
    response_model=EVAAPIResponse,
)
def get_supplier_award_decision_by_validation(
    validation_id: str,
    decision_service: SupplierAwardDecisionService = Depends(
        get_supplier_award_decision_service
    ),
) -> EVAAPIResponse:
    """Retrieve a final supplier award decision by validation ID."""

    try:
        record = decision_service.get_decision_by_validation_id(validation_id)
    except AwardDecisionNotFoundError as exc:
        raise HTTPException(
            status_code=404,
            detail=f"Award decision not found for validation: {validation_id}",
        ) from exc
    return EVAAPIResponse(status="ok", data=award_decision_to_dict(record))


@router.get(
    "/supplier/award-decisions/by-pipeline-run/{pipeline_run_id}",
    response_model=EVAAPIResponse,
)
def get_supplier_award_decision_by_pipeline_run(
    pipeline_run_id: str,
    decision_service: SupplierAwardDecisionService = Depends(
        get_supplier_award_decision_service
    ),
) -> EVAAPIResponse:
    """Retrieve a final supplier award decision by supplier pipeline run ID."""

    try:
        record = decision_service.get_decision_by_pipeline_run_id(pipeline_run_id)
    except AwardDecisionNotFoundError as exc:
        raise HTTPException(
            status_code=404,
            detail=f"Award decision not found for pipeline run: {pipeline_run_id}",
        ) from exc
    return EVAAPIResponse(status="ok", data=award_decision_to_dict(record))


@router.get("/supplier/award-decisions/{decision_id}", response_model=EVAAPIResponse)
def get_supplier_award_decision(
    decision_id: str,
    decision_service: SupplierAwardDecisionService = Depends(
        get_supplier_award_decision_service
    ),
) -> EVAAPIResponse:
    """Retrieve a final supplier award decision by ID."""

    try:
        record = decision_service.get_decision(decision_id)
    except AwardDecisionNotFoundError as exc:
        raise HTTPException(
            status_code=404,
            detail=f"Award decision not found: {decision_id}",
        ) from exc
    return EVAAPIResponse(status="ok", data=award_decision_to_dict(record))


def _email_payload_to_model(payload: Any) -> EmailMessage:
    return EmailMessage(
        message_id=payload.message_id,
        sender=payload.sender,
        recipients=list(payload.recipients),
        subject=payload.subject,
        body=payload.body,
        received_at=payload.received_at,
        attachments=[
            EmailAttachment(
                filename=item.filename,
                content_type=item.content_type,
                size_bytes=item.size_bytes,
            )
            for item in payload.attachments
        ],
        headers=dict(payload.headers),
    )


def _supplier_pipeline_validation_target(ranking_result: Any) -> str:
    best_supplier = ranking_result.best_supplier
    if best_supplier is not None:
        if best_supplier.supplier_name:
            return f"supplier:{best_supplier.supplier_name}"
        if best_supplier.supplier_email:
            return f"supplier:{best_supplier.supplier_email}"
    for item in ranking_result.ranking:
        if item.tender_reference:
            return f"tender:{item.tender_reference}"
    return "supplier_pipeline:no_detected_submissions"


def _supplier_pipeline_tender_reference(ranking_result: Any) -> str | None:
    best_supplier = ranking_result.best_supplier
    if best_supplier is not None and best_supplier.tender_reference:
        return best_supplier.tender_reference
    for item in ranking_result.ranking:
        if item.tender_reference:
            return item.tender_reference
    return None
