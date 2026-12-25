"""Offers received by email: reading, link to a tender, scoring."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query

from src.auth import AuthenticatedPrincipal, Permission, require_permission
from src.integrations.gmail import (
    SUPPORTED_EVALUATION_STATUSES,
    SUPPORTED_RECOMMENDATION_STATUSES,
    AwardRecommendationService as GmailAwardRecommendationService,
    gmail_award_recommendation_to_dict,
    gmail_supplier_comparison_to_dict,
    gmail_supplier_response_evaluation_to_dict,
    gmail_supplier_response_extraction_to_dict,
    GmailAwardRecommendationValidationError,
    GmailSupplierComparisonValidationError,
    GmailSupplierEvaluationConfigurationError,
    SupplierComparisonService as GmailSupplierComparisonService,
    SupplierResponseEvaluationService as GmailSupplierResponseEvaluationService,
)
from src.persistence import (
    SQLiteGmailAwardRecommendationRepository,
    SQLiteGmailSupplierComparisonRepository,
    SQLiteGmailSupplierEvaluationRepository,
    SQLiteGmailSupplierResponseRepository,
    SQLiteTenderFactsRepository,
)
from src.tender import (
    tender_resolution_result_to_dict,
    TenderActionManagementService,
    TenderResolutionError,
    TenderResolutionService,
)
from src.tender.offer_scoring_service import (
    OfferScoringError,
    OfferScoringLockedError,
    OfferScoringService,
)

from .dependencies import (
    align_actions,
    get_gmail_award_recommendation_repository,
    get_gmail_award_recommendation_service,
    get_gmail_supplier_comparison_repository,
    get_gmail_supplier_comparison_service,
    get_gmail_supplier_evaluation_repository,
    get_gmail_supplier_response_evaluation_service,
    get_gmail_supplier_response_repository,
    get_offer_scoring_service,
    get_tender_action_management_service,
    get_tender_facts_repository,
    get_tender_resolution_service,
)
from .route_helpers import refuse_tender_of_others
from .schemas import (
    EVAAPIResponse,
    GmailAwardRecommendationRequest,
    GmailSupplierComparisonRequest,
    GmailSupplierEvaluationRequest,
    GmailSupplierResponseTenderAssignmentRequest,
    OfferScoreEntryPayload,
)

router = APIRouter()


def _offer_reference(response: Any) -> str | None:
    """Return the tender an offer is filed under, or the one it mentions."""

    mentioned = next(
        (
            field.value
            for field in response.extracted_fields
            if field.field == "tender_reference"
        ),
        None,
    )
    return response.resolved_tender_reference or (str(mentioned) if mentioned else None)


@router.get("/integrations/gmail/supplier-responses", response_model=EVAAPIResponse)
def list_gmail_supplier_responses(
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    supplier_email: str | None = Query(default=None),
    tender_reference: str | None = Query(default=None),
    extraction_status: str | None = Query(default=None),
    repository: SQLiteGmailSupplierResponseRepository = Depends(
        get_gmail_supplier_response_repository
    ),
) -> EVAAPIResponse:
    """List persisted deterministic Gmail supplier responses."""

    responses = repository.list_responses(
        limit=limit,
        offset=offset,
        supplier_email=supplier_email,
        tender_reference=tender_reference,
        extraction_status=extraction_status,
    )
    total = repository.count_responses(
        supplier_email=supplier_email,
        tender_reference=tender_reference,
        extraction_status=extraction_status,
    )
    return EVAAPIResponse(
        status="ok",
        data={
            "responses": [
                gmail_supplier_response_extraction_to_dict(response)
                for response in responses
            ],
            "pagination": {
                "limit": limit,
                "offset": offset,
                "returned": len(responses),
                "total": total,
                "has_more": offset + len(responses) < total,
            },
        },
    )


@router.post(
    "/integrations/gmail/supplier-responses/{response_id}/evaluate",
    response_model=EVAAPIResponse,
)
def evaluate_gmail_supplier_response(
    response_id: str,
    request: GmailSupplierEvaluationRequest | None = None,
    facts: SQLiteTenderFactsRepository = Depends(get_tender_facts_repository),
    principal: AuthenticatedPrincipal = Depends(
        require_permission(Permission.SUPPLIER_EVALUATE)
    ),
    response_repository: SQLiteGmailSupplierResponseRepository = Depends(
        get_gmail_supplier_response_repository
    ),
    evaluation_service: GmailSupplierResponseEvaluationService = Depends(
        get_gmail_supplier_response_evaluation_service
    ),
    evaluation_repository: SQLiteGmailSupplierEvaluationRepository = Depends(
        get_gmail_supplier_evaluation_repository
    ),
) -> EVAAPIResponse:
    """Evaluate one persisted Gmail supplier response deterministically."""

    response = response_repository.get_response(response_id)
    if response is None:
        raise HTTPException(status_code=404, detail="Gmail supplier response not found.")
    refuse_tender_of_others([_offer_reference(response)], principal, facts)
    try:
        parameters = request.model_dump(exclude_none=True) if request else {}
        evaluation = evaluation_service.evaluate(response, parameters)
        evaluation = evaluation_repository.save_evaluation(evaluation)
    except GmailSupplierEvaluationConfigurationError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return EVAAPIResponse(
        status="ok",
        data=gmail_supplier_response_evaluation_to_dict(evaluation),
    )


@router.get("/integrations/gmail/supplier-evaluations", response_model=EVAAPIResponse)
def list_gmail_supplier_evaluations(
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    response_id: str | None = Query(default=None),
    supplier_email: str | None = Query(default=None),
    tender_reference: str | None = Query(default=None),
    evaluation_status: str | None = Query(default=None),
    minimum_normalized_score: float | None = Query(default=None, ge=0, le=100),
    repository: SQLiteGmailSupplierEvaluationRepository = Depends(
        get_gmail_supplier_evaluation_repository
    ),
) -> EVAAPIResponse:
    """List persisted deterministic Gmail supplier-response evaluations."""

    if evaluation_status and evaluation_status not in SUPPORTED_EVALUATION_STATUSES:
        raise HTTPException(status_code=400, detail="Invalid evaluation_status filter.")
    evaluations = repository.list_evaluations(
        limit=limit,
        offset=offset,
        response_id=response_id,
        supplier_email=supplier_email,
        tender_reference=tender_reference,
        evaluation_status=evaluation_status,
        minimum_normalized_score=minimum_normalized_score,
    )
    total = repository.count_evaluations(
        response_id=response_id,
        supplier_email=supplier_email,
        tender_reference=tender_reference,
        evaluation_status=evaluation_status,
        minimum_normalized_score=minimum_normalized_score,
    )
    return EVAAPIResponse(
        status="ok",
        data={
            "evaluations": [
                gmail_supplier_response_evaluation_to_dict(evaluation)
                for evaluation in evaluations
            ],
            "pagination": {
                "limit": limit,
                "offset": offset,
                "returned": len(evaluations),
                "total": total,
                "has_more": offset + len(evaluations) < total,
            },
        },
    )


@router.get(
    "/integrations/gmail/supplier-evaluations/{evaluation_id}",
    response_model=EVAAPIResponse,
)
def get_gmail_supplier_evaluation(
    evaluation_id: str,
    repository: SQLiteGmailSupplierEvaluationRepository = Depends(
        get_gmail_supplier_evaluation_repository
    ),
) -> EVAAPIResponse:
    """Return one persisted deterministic Gmail supplier-response evaluation."""

    evaluation = repository.get_evaluation(evaluation_id)
    if evaluation is None:
        raise HTTPException(status_code=404, detail="Gmail supplier evaluation not found.")
    return EVAAPIResponse(
        status="ok",
        data=gmail_supplier_response_evaluation_to_dict(evaluation),
    )


@router.get(
    "/integrations/gmail/supplier-responses/{response_id}/evaluation",
    response_model=EVAAPIResponse,
)
def get_latest_gmail_supplier_response_evaluation(
    response_id: str,
    repository: SQLiteGmailSupplierEvaluationRepository = Depends(
        get_gmail_supplier_evaluation_repository
    ),
) -> EVAAPIResponse:
    """Return the latest persisted evaluation for one Gmail supplier response."""

    evaluation = repository.get_latest_for_response(response_id)
    if evaluation is None:
        raise HTTPException(status_code=404, detail="Gmail supplier evaluation not found.")
    return EVAAPIResponse(
        status="ok",
        data=gmail_supplier_response_evaluation_to_dict(evaluation),
    )


@router.post("/integrations/gmail/supplier-comparisons", response_model=EVAAPIResponse)
def create_gmail_supplier_comparison(
    request: GmailSupplierComparisonRequest,
    facts: SQLiteTenderFactsRepository = Depends(get_tender_facts_repository),
    principal: AuthenticatedPrincipal = Depends(
        require_permission(Permission.SUPPLIER_EVALUATE)
    ),
    evaluation_repository: SQLiteGmailSupplierEvaluationRepository = Depends(
        get_gmail_supplier_evaluation_repository
    ),
    comparison_service: GmailSupplierComparisonService = Depends(
        get_gmail_supplier_comparison_service
    ),
    comparison_repository: SQLiteGmailSupplierComparisonRepository = Depends(
        get_gmail_supplier_comparison_repository
    ),
) -> EVAAPIResponse:
    """Compare persisted Gmail supplier evaluations deterministically."""

    try:
        if not request.tender_reference and not request.evaluation_ids:
            raise GmailSupplierComparisonValidationError(
                "Either tender_reference or evaluation_ids is required."
            )
        if request.evaluation_ids:
            if len(request.evaluation_ids) != len(set(request.evaluation_ids)):
                raise GmailSupplierComparisonValidationError(
                    "Duplicate evaluation IDs are not allowed."
                )
            evaluations = []
            for evaluation_id in request.evaluation_ids:
                evaluation = evaluation_repository.get_evaluation(evaluation_id)
                if evaluation is None:
                    raise HTTPException(
                        status_code=404,
                        detail=f"Gmail supplier evaluation not found: {evaluation_id}",
                    )
                evaluations.append(evaluation)
        else:
            evaluations = evaluation_repository.list_evaluations(
                limit=1000,
                offset=0,
                tender_reference=request.tender_reference,
            )
        refuse_tender_of_others(
            [request.tender_reference, *(item.tender_reference for item in evaluations)],
            principal,
            facts,
        )
        comparison = comparison_service.compare(
            evaluations,
            tender_reference=request.tender_reference,
            requested_evaluation_ids=request.evaluation_ids,
        )
        comparison = comparison_repository.save_comparison(comparison)
    except GmailSupplierComparisonValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return EVAAPIResponse(
        status="ok",
        data=gmail_supplier_comparison_to_dict(comparison),
    )


@router.get("/integrations/gmail/supplier-comparisons", response_model=EVAAPIResponse)
def list_gmail_supplier_comparisons(
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    tender_reference: str | None = Query(default=None),
    repository: SQLiteGmailSupplierComparisonRepository = Depends(
        get_gmail_supplier_comparison_repository
    ),
) -> EVAAPIResponse:
    """List persisted deterministic Gmail supplier comparisons."""

    comparisons = repository.list_comparisons(
        limit=limit,
        offset=offset,
        tender_reference=tender_reference,
    )
    total = repository.count_comparisons(tender_reference=tender_reference)
    return EVAAPIResponse(
        status="ok",
        data={
            "comparisons": [
                gmail_supplier_comparison_to_dict(comparison)
                for comparison in comparisons
            ],
            "pagination": {
                "limit": limit,
                "offset": offset,
                "returned": len(comparisons),
                "total": total,
                "has_more": offset + len(comparisons) < total,
            },
        },
    )


@router.get(
    "/integrations/gmail/supplier-comparisons/{comparison_id}",
    response_model=EVAAPIResponse,
)
def get_gmail_supplier_comparison(
    comparison_id: str,
    repository: SQLiteGmailSupplierComparisonRepository = Depends(
        get_gmail_supplier_comparison_repository
    ),
) -> EVAAPIResponse:
    """Return one persisted deterministic Gmail supplier comparison."""

    comparison = repository.get_comparison(comparison_id)
    if comparison is None:
        raise HTTPException(status_code=404, detail="Gmail supplier comparison not found.")
    return EVAAPIResponse(
        status="ok",
        data=gmail_supplier_comparison_to_dict(comparison),
    )


@router.post("/integrations/gmail/award-recommendations", response_model=EVAAPIResponse)
def create_gmail_award_recommendation(
    request: GmailAwardRecommendationRequest,
    facts: SQLiteTenderFactsRepository = Depends(get_tender_facts_repository),
    principal: AuthenticatedPrincipal = Depends(
        require_permission(Permission.SUPPLIER_EVALUATE)
    ),
    comparison_repository: SQLiteGmailSupplierComparisonRepository = Depends(
        get_gmail_supplier_comparison_repository
    ),
    evaluation_repository: SQLiteGmailSupplierEvaluationRepository = Depends(
        get_gmail_supplier_evaluation_repository
    ),
    recommendation_service: GmailAwardRecommendationService = Depends(
        get_gmail_award_recommendation_service
    ),
    recommendation_repository: SQLiteGmailAwardRecommendationRepository = Depends(
        get_gmail_award_recommendation_repository
    ),
) -> EVAAPIResponse:
    """Create a deterministic Gmail award recommendation from persisted comparison data."""

    comparison = comparison_repository.get_comparison(request.comparison_id)
    if comparison is None:
        raise HTTPException(status_code=404, detail="Gmail supplier comparison not found.")
    refuse_tender_of_others([comparison.tender_reference], principal, facts)
    evaluations = [
        evaluation
        for evaluation in (
            evaluation_repository.get_evaluation(evaluation_id)
            for evaluation_id in comparison.evaluation_ids
        )
        if evaluation is not None
    ]
    try:
        recommendation = recommendation_service.recommend(comparison, evaluations)
        recommendation = recommendation_repository.save_recommendation(recommendation)
    except GmailAwardRecommendationValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return EVAAPIResponse(
        status="ok",
        data=gmail_award_recommendation_to_dict(recommendation),
    )


@router.get("/integrations/gmail/award-recommendations", response_model=EVAAPIResponse)
def list_gmail_award_recommendations(
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    tender_reference: str | None = Query(default=None),
    comparison_id: str | None = Query(default=None),
    recommendation_status: str | None = Query(default=None),
    repository: SQLiteGmailAwardRecommendationRepository = Depends(
        get_gmail_award_recommendation_repository
    ),
) -> EVAAPIResponse:
    """List persisted deterministic Gmail award recommendations."""

    if (
        recommendation_status is not None
        and recommendation_status not in SUPPORTED_RECOMMENDATION_STATUSES
    ):
        raise HTTPException(status_code=400, detail="Unsupported recommendation status filter.")
    recommendations = repository.list_recommendations(
        limit=limit,
        offset=offset,
        tender_reference=tender_reference,
        comparison_id=comparison_id,
        recommendation_status=recommendation_status,
    )
    total = repository.count_recommendations(
        tender_reference=tender_reference,
        comparison_id=comparison_id,
        recommendation_status=recommendation_status,
    )
    return EVAAPIResponse(
        status="ok",
        data={
            "recommendations": [
                gmail_award_recommendation_to_dict(recommendation)
                for recommendation in recommendations
            ],
            "pagination": {
                "limit": limit,
                "offset": offset,
                "returned": len(recommendations),
                "total": total,
                "has_more": offset + len(recommendations) < total,
            },
        },
    )


@router.get(
    "/integrations/gmail/award-recommendations/{recommendation_id}",
    response_model=EVAAPIResponse,
)
def get_gmail_award_recommendation(
    recommendation_id: str,
    repository: SQLiteGmailAwardRecommendationRepository = Depends(
        get_gmail_award_recommendation_repository
    ),
) -> EVAAPIResponse:
    """Return one persisted deterministic Gmail award recommendation."""

    recommendation = repository.get_recommendation(recommendation_id)
    if recommendation is None:
        raise HTTPException(status_code=404, detail="Gmail award recommendation not found.")
    return EVAAPIResponse(
        status="ok",
        data=gmail_award_recommendation_to_dict(recommendation),
    )


@router.get(
    "/integrations/gmail/supplier-comparisons/{comparison_id}/recommendation",
    response_model=EVAAPIResponse,
)
def get_gmail_award_recommendation_by_comparison(
    comparison_id: str,
    repository: SQLiteGmailAwardRecommendationRepository = Depends(
        get_gmail_award_recommendation_repository
    ),
) -> EVAAPIResponse:
    """Return the latest persisted recommendation for one Gmail supplier comparison."""

    recommendation = repository.get_by_comparison_id(comparison_id)
    if recommendation is None:
        raise HTTPException(status_code=404, detail="Gmail award recommendation not found.")
    return EVAAPIResponse(
        status="ok",
        data=gmail_award_recommendation_to_dict(recommendation),
    )


@router.get(
    "/integrations/gmail/supplier-responses/{response_id}",
    response_model=EVAAPIResponse,
)
def get_gmail_supplier_response(
    response_id: str,
    repository: SQLiteGmailSupplierResponseRepository = Depends(
        get_gmail_supplier_response_repository
    ),
) -> EVAAPIResponse:
    """Return one persisted deterministic Gmail supplier response."""

    response = repository.get_response(response_id)
    if response is None:
        raise HTTPException(status_code=404, detail="Gmail supplier response not found.")
    return EVAAPIResponse(
        status="ok",
        data=gmail_supplier_response_extraction_to_dict(response),
    )


@router.post(
    "/integrations/gmail/supplier-responses/{response_id}/assign-tender",
    response_model=EVAAPIResponse,
)
def assign_gmail_supplier_response_to_tender(
    response_id: str,
    request: GmailSupplierResponseTenderAssignmentRequest,
    facts: SQLiteTenderFactsRepository = Depends(get_tender_facts_repository),
    principal: AuthenticatedPrincipal = Depends(
        require_permission(Permission.SUPPLIER_ASSIGN)
    ),
    response_repository: SQLiteGmailSupplierResponseRepository = Depends(
        get_gmail_supplier_response_repository
    ),
    tender_resolution_service: TenderResolutionService = Depends(
        get_tender_resolution_service
    ),
) -> EVAAPIResponse:
    """Manually assign an unresolved Gmail supplier response to an existing tender."""

    response = response_repository.get_response(response_id)
    if response is None:
        raise HTTPException(status_code=404, detail="Gmail supplier response not found.")
    refuse_tender_of_others(
        [_offer_reference(response), request.tender_reference], principal, facts
    )
    try:
        updated, resolution = tender_resolution_service.assign_response(
            response,
            tender_reference=request.tender_reference,
            assigned_by=principal.actor_id,
            reason=request.reason,
        )
        updated = response_repository.save_response(updated)
    except TenderResolutionError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return EVAAPIResponse(
        status="ok",
        data={
            "response": gmail_supplier_response_extraction_to_dict(updated),
            "tender_resolution": tender_resolution_result_to_dict(resolution),
        },
    )


@router.get("/tenders/{tender_reference}/gmail/supplier-responses", response_model=EVAAPIResponse)
def list_tender_gmail_supplier_responses(
    tender_reference: str,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    repository: SQLiteGmailSupplierResponseRepository = Depends(
        get_gmail_supplier_response_repository
    ),
    tender_resolution_service: TenderResolutionService = Depends(
        get_tender_resolution_service
    ),
) -> EVAAPIResponse:
    """List Gmail supplier responses linked to one tender."""

    if tender_resolution_service.repository.count_runs(tender_reference=tender_reference) == 0:
        raise HTTPException(status_code=404, detail="Tender reference not found.")
    responses = repository.list_responses(
        limit=limit,
        offset=offset,
        tender_reference=tender_reference,
    )
    total = repository.count_responses(tender_reference=tender_reference)
    return EVAAPIResponse(
        status="ok",
        data={
            "tender_reference": tender_reference,
            "responses": [gmail_supplier_response_extraction_to_dict(item) for item in responses],
            "pagination": {
                "limit": limit,
                "offset": offset,
                "returned": len(responses),
                "total": total,
                "has_more": offset + len(responses) < total,
            },
        },
    )


@router.get("/tenders/{tender_reference}/offer-scoring", response_model=EVAAPIResponse)
def get_tender_offer_scoring(
    tender_reference: str,
    service: OfferScoringService = Depends(get_offer_scoring_service),
) -> EVAAPIResponse:
    """Return the weighted scoring of the offers, with the complete calculation."""

    return EVAAPIResponse(status="ok", data=service.sheet(tender_reference))


@router.post("/tenders/{tender_reference}/offer-scoring/entries", response_model=EVAAPIResponse)
def enter_tender_offer_score(
    tender_reference: str,
    request: OfferScoreEntryPayload,
    facts: SQLiteTenderFactsRepository = Depends(get_tender_facts_repository),
    principal: AuthenticatedPrincipal = Depends(
        require_permission(Permission.SUPPLIER_EVALUATE)
    ),
    service: OfferScoringService = Depends(get_offer_scoring_service),
) -> EVAAPIResponse:
    """Record a note given by a person, or a value the reading did not find."""

    refuse_tender_of_others([tender_reference], principal, facts)
    try:
        sheet = service.enter(
            tender_reference,
            response_id=request.response_id,
            key=request.key,
            value=request.value,
            comment=request.comment,
            user_id=principal.user_id,
            user_name=principal.username or principal.actor_id,
        )
    except OfferScoringLockedError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except OfferScoringError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return EVAAPIResponse(status="ok", data=sheet)


@router.post(
    "/tenders/{tender_reference}/offer-scoring/request-decision", response_model=EVAAPIResponse
)
def request_tender_supplier_decision(
    tender_reference: str,
    facts: SQLiteTenderFactsRepository = Depends(get_tender_facts_repository),
    principal: AuthenticatedPrincipal = Depends(
        require_permission(Permission.VALIDATION_REQUEST)
    ),
    service: OfferScoringService = Depends(get_offer_scoring_service),
    management_service: TenderActionManagementService = Depends(
        get_tender_action_management_service
    ),
) -> EVAAPIResponse:
    """Ask a validator to choose the supplier. The calculation is kept as it is."""

    refuse_tender_of_others([tender_reference], principal, facts)
    try:
        result = service.request_decision(
            tender_reference,
            actor_id=principal.actor_id,
            user_id=principal.user_id,
            user_name=principal.username or principal.actor_id,
        )
    except OfferScoringLockedError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except OfferScoringError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    align_actions(management_service, principal)
    return EVAAPIResponse(status="ok", data=result)


@router.get("/tenders/{tender_reference}/gmail/supplier-evaluations", response_model=EVAAPIResponse)
def list_tender_gmail_supplier_evaluations(
    tender_reference: str,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    repository: SQLiteGmailSupplierEvaluationRepository = Depends(
        get_gmail_supplier_evaluation_repository
    ),
    tender_resolution_service: TenderResolutionService = Depends(
        get_tender_resolution_service
    ),
) -> EVAAPIResponse:
    """List Gmail supplier evaluations linked to one tender."""

    if tender_resolution_service.repository.count_runs(tender_reference=tender_reference) == 0:
        raise HTTPException(status_code=404, detail="Tender reference not found.")
    evaluations = repository.list_evaluations(
        limit=limit,
        offset=offset,
        tender_reference=tender_reference,
    )
    total = repository.count_evaluations(tender_reference=tender_reference)
    return EVAAPIResponse(
        status="ok",
        data={
            "tender_reference": tender_reference,
            "evaluations": [gmail_supplier_response_evaluation_to_dict(item) for item in evaluations],
            "pagination": {
                "limit": limit,
                "offset": offset,
                "returned": len(evaluations),
                "total": total,
                "has_more": offset + len(evaluations) < total,
            },
        },
    )


@router.get("/tenders/{tender_reference}/gmail/latest-comparison", response_model=EVAAPIResponse)
def get_tender_gmail_latest_comparison(
    tender_reference: str,
    repository: SQLiteGmailSupplierComparisonRepository = Depends(
        get_gmail_supplier_comparison_repository
    ),
    tender_resolution_service: TenderResolutionService = Depends(
        get_tender_resolution_service
    ),
) -> EVAAPIResponse:
    """Return the latest Gmail supplier comparison for one tender."""

    if tender_resolution_service.repository.count_runs(tender_reference=tender_reference) == 0:
        raise HTTPException(status_code=404, detail="Tender reference not found.")
    comparisons = repository.list_comparisons(
        limit=1,
        offset=0,
        tender_reference=tender_reference,
    )
    if not comparisons:
        raise HTTPException(status_code=404, detail="Gmail supplier comparison not found.")
    return EVAAPIResponse(
        status="ok",
        data=gmail_supplier_comparison_to_dict(comparisons[0]),
    )


@router.get("/tenders/{tender_reference}/gmail/recommendation", response_model=EVAAPIResponse)
def get_tender_gmail_latest_recommendation(
    tender_reference: str,
    comparison_repository: SQLiteGmailSupplierComparisonRepository = Depends(
        get_gmail_supplier_comparison_repository
    ),
    recommendation_repository: SQLiteGmailAwardRecommendationRepository = Depends(
        get_gmail_award_recommendation_repository
    ),
    tender_resolution_service: TenderResolutionService = Depends(
        get_tender_resolution_service
    ),
) -> EVAAPIResponse:
    """Return latest Gmail recommendation support for one tender."""

    if tender_resolution_service.repository.count_runs(tender_reference=tender_reference) == 0:
        raise HTTPException(status_code=404, detail="Tender reference not found.")
    comparisons = comparison_repository.list_comparisons(
        limit=1,
        offset=0,
        tender_reference=tender_reference,
    )
    if not comparisons:
        raise HTTPException(status_code=404, detail="Gmail supplier comparison not found.")
    recommendation = recommendation_repository.get_by_comparison_id(comparisons[0].comparison_id)
    if recommendation is None:
        raise HTTPException(status_code=404, detail="Gmail award recommendation not found.")
    return EVAAPIResponse(
        status="ok",
        data=gmail_award_recommendation_to_dict(recommendation),
    )
