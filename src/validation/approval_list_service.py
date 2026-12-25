"""Decisions a validator has to take, with the facts needed to take them."""

from __future__ import annotations

from typing import Any, Literal, Protocol

from .models import (
    SPECIFICATION_VALIDATION,
    SUPPLIER_CHOICE_VALIDATION,
    ValidationRecord,
    ValidationStatus,
)

ApprovalGroup = Literal["pending", "decided"]


class ApprovalRepository(Protocol):
    """Read boundary for validation records."""

    def list_page(
        self, group: ApprovalGroup, *, limit: int, offset: int
    ) -> tuple[list[ValidationRecord], int]:
        """Return a page and the exact total of a group."""


class ApprovalListService:
    """Describe specification approvals and supplier choices in one list.

    An approved supplier choice stays pending until its award is recorded.
    """

    def __init__(
        self,
        repository: ApprovalRepository,
        *,
        award_repository: Any,
        recommendation_repository: Any,
        comparison_repository: Any,
        offer_scoring: Any | None = None,
    ) -> None:
        self._repository = repository
        self._awards = award_repository
        self._recommendations = recommendation_repository
        self._comparisons = comparison_repository
        self._scoring = offer_scoring

    def list_approvals(
        self, group: ApprovalGroup, *, user_id: str, actor_id: str, limit: int, offset: int
    ) -> dict[str, Any]:
        """Return a page for one validator, their own requests being marked."""

        records, total = self._repository.list_page(group, limit=limit, offset=offset)
        return {
            "approvals": [self._describe(item, user_id, actor_id) for item in records],
            "pagination": {
                "limit": limit,
                "offset": offset,
                "returned": len(records),
                "total": total,
                "has_more": offset + len(records) < total,
            },
        }

    def _describe(
        self, record: ValidationRecord, user_id: str, actor_id: str
    ) -> dict[str, Any]:
        request = record.request
        metadata = request.metadata
        kind = approval_kind(record)
        award = self._awards.get_by_validation_id(record.validation_id)
        choice = self._supplier_choice(record) if kind == "supplier_choice" else {}
        step = None
        if record.status is ValidationStatus.PENDING:
            step = "decide"
        elif (
            kind == "supplier_choice"
            and record.status is ValidationStatus.APPROVED
            and award is None
        ):
            step = "award"
        decision = record.decision
        return {
            "validation_id": record.validation_id,
            "kind": kind,
            "step": step,
            "status": record.status.value,
            "title": request.summary if kind != "supplier_choice" else "",
            "tender_reference": metadata.get("tender_reference")
            or choice.pop("tender_reference", None),
            "requested_by_name": metadata.get("requested_by_name") or request.requested_by,
            "requested_at": record.created_at,
            "is_own_request": is_own_request(record, user_id=user_id, actor_id=actor_id),
            "decision": None
            if decision is None
            else {
                "status": decision.status.value,
                "decided_by_name": decision.decided_by_name or decision.decided_by,
                "decided_at": decision.decided_at or record.updated_at,
                "comments": decision.comments,
            },
            "award": None
            if award is None
            else {
                "decision_status": award.decision_status.value,
                "selected_supplier_name": award.selected_supplier_name,
                "decided_by_name": award.metadata.get("decided_by_name") or award.decided_by,
                "decided_at": award.created_at,
                "comments": award.comments,
            },
            "document": {
                "session_id": metadata.get("session_id"),
                "generation_id": request.target_id,
                "version_number": metadata.get("version_number"),
            }
            if kind == "specification"
            else None,
            "workflow_id": metadata.get("workflow_id"),
            "pipeline_run_id": metadata.get("pipeline_run_id"),
            "proposed_supplier": choice.get("proposed_supplier"),
            "offers": choice.get("offers", []),
            "warnings": choice.get("warnings", []),
            # The calculation kept with the request, and whether the offers moved since.
            "scoring": choice.get("scoring"),
            "offers_changed": choice.get("offers_changed", False),
        }

    def _supplier_choice(self, record: ValidationRecord) -> dict[str, Any]:
        """Return the offers as facts, with the calculation when the document asks for one."""

        request = record.request
        sheet = (request.eva_response or {}).get("offer_scoring")
        if isinstance(sheet, dict):
            return self._scored_choice(record, sheet)
        ranking = (request.eva_response or {}).get("ranking_result")
        if isinstance(ranking, dict):
            return _offers_of_ranking(ranking, (request.eva_response or {}))
        recommendation_id = request.metadata.get("recommendation_id")
        recommendation = (
            self._recommendations.get_recommendation(recommendation_id)
            if recommendation_id
            else None
        )
        if recommendation is None:
            return {}
        comparison = self._comparisons.get_comparison(recommendation.comparison_id)
        return {
            "tender_reference": recommendation.tender_reference,
            "proposed_supplier": recommendation.recommended_supplier,
            "warnings": [
                *recommendation.recommendation_warnings,
                *recommendation.blocked_reasons,
            ],
            "offers": [
                {
                    "supplier_name": item.supplier_name,
                    "supplier_email": item.supplier_email,
                    "total_price": item.total_price,
                    "currency": item.currency,
                    "delivery_days": item.delivery_days,
                    "warranty_months": item.warranty_months,
                    "unmet_requirements": item.mandatory_failure_count,
                }
                for item in (comparison.ranked_suppliers if comparison else [])
            ],
        }


    def _scored_choice(self, record: ValidationRecord, sheet: dict[str, Any]) -> dict[str, Any]:
        reference = sheet["tender_reference"]
        changed = False
        if record.status is ValidationStatus.PENDING and self._scoring is not None:
            now = self._scoring.sheet(reference)
            changed = _compared(now) != _compared(sheet)
        return {
            "tender_reference": reference,
            "proposed_supplier": sheet["proposal"]["supplier_name"],
            "scoring": sheet,
            "offers_changed": changed,
            "offers": [
                {
                    "supplier_name": item["supplier_name"],
                    "supplier_email": item["supplier_email"],
                    "total_price": item["facts"]["price"]["value"],
                    "currency": sheet["currency"],
                    "delivery_days": item["facts"]["delay"]["value"],
                    "warranty_months": item["facts"]["warranty"]["value"],
                    "unmet_requirements": None,
                }
                for item in sheet["offers"]
            ],
        }


def _compared(sheet: dict[str, Any]) -> list[Any]:
    return sorted(
        (item["response_id"], str(item["total"]), str(item["missing"]))
        for item in sheet["offers"]
    ) + sorted((item["response_id"], item["reason"]) for item in sheet["ignored"])


def approval_kind(record: ValidationRecord) -> str:
    """Return what the validator decides on."""

    if record.request.validation_type == SPECIFICATION_VALIDATION:
        return "specification"
    if record.request.validation_type == SUPPLIER_CHOICE_VALIDATION:
        return "supplier_choice"
    metadata = record.request.metadata
    if metadata.get("pipeline_run_id") or metadata.get("workflow_id"):
        return "supplier_choice"
    return "other"


def is_own_request(record: ValidationRecord, *, user_id: str, actor_id: str) -> bool:
    """Tell whether a person asked for this decision, hence cannot take it."""

    request = record.request
    return request.metadata.get("requested_by_user_id") == user_id or (
        request.requested_by == actor_id
    )


def _offers_of_ranking(ranking: dict[str, Any], response: dict[str, Any]) -> dict[str, Any]:
    items = [item for item in ranking.get("ranking") or [] if isinstance(item, dict)]
    recommendation = response.get("award_recommendation") or {}
    return {
        "tender_reference": next(
            (item["tender_reference"] for item in items if item.get("tender_reference")), None
        ),
        "proposed_supplier": recommendation.get("recommended_supplier_name"),
        "warnings": list(recommendation.get("winning_supplier_risks") or []),
        "offers": [
            {
                "supplier_name": item.get("supplier_name"),
                "supplier_email": item.get("supplier_email"),
                # This older pipeline does not keep the figures of the offers.
                "total_price": None,
                "currency": None,
                "delivery_days": None,
                "warranty_months": None,
                "unmet_requirements": None,
            }
            for item in items
        ],
    }
