"""Decisions of the validators."""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query

from src.auth import AuthenticatedPrincipal, Permission, require_permission
from src.tender import TenderActionManagementService
from src.validation import (
    SPECIFICATION_VALIDATION,
    SUPPLIER_CHOICE_VALIDATION,
    ApprovalListService,
    record_to_dict,
    ValidationRecordNotFoundError,
    ValidationRequest,
    ValidationService,
    ValidationStatus,
)

from .dependencies import (
    align_actions,
    get_approval_list_service,
    get_tender_action_management_service,
    get_validation_service,
)
from .route_helpers import record_decision
from .schemas import EVAAPIResponse, ValidationDecisionPayload, ValidationRequestPayload

router = APIRouter()


@router.get("/validations", response_model=EVAAPIResponse)
def list_validations(
    group: Literal["pending", "decided"] = Query(default="pending"),
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    principal: AuthenticatedPrincipal = Depends(
        require_permission(Permission.VALIDATION_DECIDE)
    ),
    approvals: ApprovalListService = Depends(get_approval_list_service),
) -> EVAAPIResponse:
    """List the decisions to take, oldest first, or those already taken."""

    return EVAAPIResponse(
        status="ok",
        data=approvals.list_approvals(
            group,
            user_id=principal.user_id,
            actor_id=principal.actor_id,
            limit=limit,
            offset=offset,
        ),
    )


@router.post("/validation/request", response_model=EVAAPIResponse)
def create_validation_request(
    request: ValidationRequestPayload,
    principal: AuthenticatedPrincipal = Depends(
        require_permission(Permission.VALIDATION_REQUEST)
    ),
    validation_service: ValidationService = Depends(get_validation_service),
) -> EVAAPIResponse:
    """Create an explicit pending human validation request."""

    if request.validation_type == SPECIFICATION_VALIDATION:
        raise HTTPException(
            status_code=400, detail="Submit the specification version to request its approval."
        )
    if request.validation_type == SUPPLIER_CHOICE_VALIDATION:
        raise HTTPException(
            status_code=400, detail="Ask for this decision from the offers of the tender."
        )
    record = validation_service.create_validation_record(
        ValidationRequest(
            target_id=request.target_id,
            validation_type=request.validation_type,
            requested_by=principal.actor_id,
            summary=request.summary,
            eva_response=request.eva_response,
            metadata={
                **request.metadata,
                "requested_by_user_id": principal.user_id,
                "request_body_requested_by": request.requested_by,
            },
        )
    )
    return EVAAPIResponse(status="ok", data=record_to_dict(record))


@router.post("/validation/{validation_id}/decision", response_model=EVAAPIResponse)
def update_validation_decision(
    validation_id: str,
    decision: ValidationDecisionPayload,
    principal: AuthenticatedPrincipal = Depends(
        require_permission(Permission.VALIDATION_DECIDE)
    ),
    validation_service: ValidationService = Depends(get_validation_service),
    management_service: TenderActionManagementService = Depends(
        get_tender_action_management_service
    ),
) -> EVAAPIResponse:
    """Record an explicit human validation decision."""

    try:
        status = ValidationStatus(decision.status)
    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail=(
                "Invalid validation status. Expected one of: approved, "
                "changes_requested, rejected."
            ),
        ) from exc

    record = record_decision(
        validation_service,
        validation_id,
        status,
        principal,
        comments=decision.comments,
        changes_requested=decision.changes_requested,
        metadata={**decision.metadata, "request_body_decided_by": decision.decided_by},
    )
    align_actions(management_service, principal)
    return EVAAPIResponse(status="ok", data=record_to_dict(record))


@router.get("/validation/{validation_id}", response_model=EVAAPIResponse)
def get_validation_record(
    validation_id: str,
    validation_service: ValidationService = Depends(get_validation_service),
) -> EVAAPIResponse:
    """Retrieve a human validation record."""

    try:
        record = validation_service.get_validation_record(validation_id)
    except ValidationRecordNotFoundError as exc:
        raise HTTPException(
            status_code=404,
            detail=f"Validation record not found: {validation_id}",
        ) from exc
    return EVAAPIResponse(status="ok", data=record_to_dict(record))
