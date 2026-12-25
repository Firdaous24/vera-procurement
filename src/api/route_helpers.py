"""Small functions shared by several route modules."""

from __future__ import annotations

import uuid
from collections.abc import Iterable
from dataclasses import asdict, is_dataclass, replace
from datetime import UTC, datetime
from enum import Enum
from typing import Any

from fastapi import HTTPException

from src.auth import AuthenticatedPrincipal
from src.decision import (
    award_decision_to_dict,
    AwardDecisionNotFoundError,
    SupplierAwardDecisionService,
)
from src.persistence import (
    SQLiteSupplierPipelineRepository,
    SQLiteTenderFactsRepository,
    supplier_pipeline_run_to_dict,
)
from src.supplier_pipeline import (
    SupplierPipelineEvent,
    SupplierPipelineRun,
    SupplierPipelineRunStatus,
)
from src.validation import (
    InvalidValidationDecisionError,
    is_own_request,
    ValidationAlreadyDecidedError,
    ValidationDecision,
    ValidationRecord,
    ValidationRecordNotFoundError,
    ValidationService,
    ValidationStatus,
)

DEFAULT_RUN_HISTORY_LIMIT = 50
OWN_REQUEST_DETAIL = "You cannot approve or decide on your own request."
MAX_RUN_HISTORY_LIMIT = 200


def refuse_tender_of_others(
    references: Iterable[str | None],
    principal: AuthenticatedPrincipal,
    facts: SQLiteTenderFactsRepository,
) -> None:
    """Only the author of a tender changes its offers. A tender without author stays open."""

    for reference in {reference for reference in references if reference}:
        known = facts.load(reference).get(reference)
        if known and known.owner_user_id and known.owner_user_id != principal.user_id:
            raise HTTPException(
                status_code=403, detail="Only the person who created this tender can change it."
            )


def record_decision(
    validation_service: ValidationService,
    validation_id: str,
    status: ValidationStatus,
    principal: AuthenticatedPrincipal,
    *,
    comments: str = "",
    changes_requested: list[str] | None = None,
    metadata: dict[str, Any] | None = None,
) -> ValidationRecord:
    """Record the only decision of a request, in the name of the signed-in person."""

    try:
        refuse_own_request(validation_service, validation_id, principal)
        return validation_service.update_validation_decision(
            validation_id,
            ValidationDecision(
                status=status,
                decided_by=principal.actor_id,
                decided_by_user_id=principal.user_id,
                decided_by_name=principal.username or principal.actor_id,
                comments=comments,
                changes_requested=changes_requested or [],
                metadata={**(metadata or {}), "decided_by_user_id": principal.user_id},
            ),
        )
    except ValidationRecordNotFoundError as exc:
        raise HTTPException(
            status_code=404, detail=f"Validation record not found: {validation_id}"
        ) from exc
    except InvalidValidationDecisionError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except ValidationAlreadyDecidedError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


def refuse_own_request(
    validation_service: ValidationService,
    validation_id: str,
    principal: AuthenticatedPrincipal,
) -> None:
    """Enforce separation of duties between requester and validator."""

    record = validation_service.get_validation_record(validation_id)
    if is_own_request(record, user_id=principal.user_id, actor_id=principal.actor_id):
        raise HTTPException(status_code=403, detail=OWN_REQUEST_DETAIL)


def validate_pagination(limit: int, offset: int) -> None:
    if limit < 1 or limit > MAX_RUN_HISTORY_LIMIT:
        raise HTTPException(
            status_code=400,
            detail="limit must be between 1 and 200.",
        )
    if offset < 0:
        raise HTTPException(
            status_code=400,
            detail="offset must be greater than or equal to 0.",
        )


def parse_optional_timestamp(value: str | None, field_name: str) -> datetime | None:
    if value is None:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail=f"{field_name} must be a valid ISO-8601 timestamp.",
        ) from exc


def pagination(
    limit: int,
    offset: int,
    returned: int,
    total: int,
) -> dict[str, Any]:
    return {
        "limit": limit,
        "offset": offset,
        "returned": returned,
        "total": total,
        "has_more": offset + returned < total,
    }


def supplier_pipeline_run_response(
    run: SupplierPipelineRun,
    decision_service: SupplierAwardDecisionService,
) -> dict[str, Any]:
    data = supplier_pipeline_run_to_dict(run)
    decision = decision_for_pipeline_run(decision_service, run.pipeline_run_id)
    data["final_decision_id"] = (
        decision["decision_id"] if decision is not None else None
    )
    data["final_decision_status"] = (
        decision["decision_status"] if decision is not None else None
    )
    data["selected_supplier_name"] = (
        decision["selected_supplier_name"] if decision is not None else None
    )
    data["decided_by"] = decision["decided_by"] if decision is not None else None
    return data


def decision_for_pipeline_run(
    decision_service: SupplierAwardDecisionService,
    pipeline_run_id: str,
) -> dict[str, Any] | None:
    try:
        record = decision_service.get_decision_by_pipeline_run_id(pipeline_run_id)
    except AwardDecisionNotFoundError:
        return None
    return award_decision_to_dict(record)


def to_jsonable(value: Any) -> Any:
    if is_dataclass(value):
        return {key: to_jsonable(item) for key, item in asdict(value).items()}
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, dict):
        return {key: to_jsonable(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [to_jsonable(item) for item in value]
    return value


class SupplierPipelineRunTracker:
    def __init__(
        self,
        repository: SQLiteSupplierPipelineRepository | None,
        *,
        email_count: int,
        validation_requested: bool,
    ) -> None:
        self.repository = repository
        self.pipeline_run_id = str(uuid.uuid4())
        self.sequence = 0
        now = utc_now()
        self.run = SupplierPipelineRun(
            pipeline_run_id=self.pipeline_run_id,
            email_count=email_count,
            procurement_email_count=0,
            detected_submission_count=0,
            ignored_email_count=0,
            supplier_count=0,
            best_supplier_name=None,
            best_supplier_email=None,
            tender_reference=None,
            ranking_snapshot=None,
            award_recommendation_snapshot=None,
            validation_requested=validation_requested,
            validation_id=None,
            status=SupplierPipelineRunStatus.STARTED,
            error_type=None,
            error_message=None,
            created_at=now,
            updated_at=now,
        )
        if self.repository is not None:
            self.repository.save_run(self.run)

    def mark_mailbox_scan(
        self,
        *,
        procurement_email_count: int,
        detected_submission_count: int,
        ignored_email_count: int,
    ) -> None:
        self.run = replace(
            self.run,
            procurement_email_count=procurement_email_count,
            detected_submission_count=detected_submission_count,
            ignored_email_count=ignored_email_count,
            updated_at=utc_now(),
        )
        self._update()
        self.event(
            "mailbox_scan_completed",
            {
                "procurement_email_count": procurement_email_count,
                "detected_submission_count": detected_submission_count,
                "ignored_email_count": ignored_email_count,
            },
        )

    def mark_ranking(
        self,
        *,
        supplier_count: int,
        ranking_snapshot: dict[str, Any],
        award_recommendation_snapshot: dict[str, Any],
        best_supplier_name: str | None,
        best_supplier_email: str | None,
        tender_reference: str | None,
    ) -> None:
        self.run = replace(
            self.run,
            supplier_count=supplier_count,
            best_supplier_name=best_supplier_name,
            best_supplier_email=best_supplier_email,
            tender_reference=tender_reference,
            ranking_snapshot=ranking_snapshot,
            award_recommendation_snapshot=award_recommendation_snapshot,
            updated_at=utc_now(),
        )
        self._update()
        self.event(
            "ranking_completed",
            {
                "supplier_count": supplier_count,
                "best_supplier_name": best_supplier_name,
                "tender_reference": tender_reference,
            },
        )

    def mark_validation_created(self, validation_id: str) -> None:
        self.run = replace(
            self.run,
            validation_id=validation_id,
            updated_at=utc_now(),
        )
        self._update()
        self.event("validation_created", {"validation_id": validation_id})

    def complete(self) -> None:
        self.run = replace(
            self.run,
            status=SupplierPipelineRunStatus.COMPLETED,
            updated_at=utc_now(),
        )
        self._update()
        self.event(
            "pipeline_completed",
            {
                "supplier_count": self.run.supplier_count,
                "validation_id": self.run.validation_id,
            },
        )

    def fail(self, exc: Exception) -> None:
        self.run = replace(
            self.run,
            status=SupplierPipelineRunStatus.FAILED,
            error_type=type(exc).__name__,
            error_message=str(exc),
            updated_at=utc_now(),
        )
        self._update()
        self.event(
            "pipeline_failed",
            {
                "error_type": type(exc).__name__,
                "error_message": str(exc),
            },
        )

    def event(self, event_type: str, payload: dict[str, Any]) -> None:
        if self.repository is None:
            return
        self.sequence += 1
        self.repository.save_event(
            SupplierPipelineEvent(
                event_id=str(uuid.uuid4()),
                pipeline_run_id=self.pipeline_run_id,
                event_type=event_type,
                created_at=utc_now(),
                sequence=self.sequence,
                payload=dict(payload),
            )
        )

    def _update(self) -> None:
        if self.repository is not None:
            self.repository.update_run(self.run)


def utc_now() -> str:
    return datetime.now(UTC).isoformat()
