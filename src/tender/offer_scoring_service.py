"""The scoring of a tender: read it, complete it, ask a validator to decide."""

from __future__ import annotations

import math
import uuid
from datetime import UTC, datetime
from typing import Any, Protocol

from src.decision import AwardDecisionStatus
from src.validation.models import (
    SUPPLIER_CHOICE_VALIDATION,
    ValidationRecord,
    ValidationRequest,
    ValidationStatus,
)

from .offer_scoring import CONDITIONS, FACT_KEYS, MAX_NOTE, Entry, read_rules, score_offers

MAX_OFFERS = 500
_FACTS = {key: kind for kind, key in FACT_KEYS.items()}
_LIMITS = {"price": 1e12, "delivery_days": 3650, "warranty_months": 600}
# After these decisions the tender goes on, so the offers may change again.
_GOES_ON = {
    AwardDecisionStatus.NEGOTIATION_REQUIRED,
    AwardDecisionStatus.TENDER_RELAUNCHED,
    AwardDecisionStatus.REJECTED,
}


class OfferScoringError(ValueError):
    """Raised when an entry or a request is not valid."""


class OfferScoringLockedError(OfferScoringError):
    """Raised when the offers are in front of a validator, or already decided."""


class OfferScoreRepository(Protocol):
    """Storage of the entries and of the requests."""

    def add(self, tender_reference: str, response_id: str, user_id: str, entry: Entry) -> None: ...

    def entries(self, tender_reference: str) -> dict[str, dict[str, Entry]]: ...

    def criteria_text(self, tender_reference: str) -> str | None: ...

    def request_decision(self, record: ValidationRecord) -> bool: ...


class OfferScoringService:
    """Compute the scoring from what is stored. Nothing computed is stored here,
    except in the request, which keeps exactly what the validator is asked about."""

    def __init__(
        self,
        repository: OfferScoreRepository,
        *,
        response_repository: Any,
        facts_repository: Any,
        validation_service: Any,
        award_repository: Any,
    ) -> None:
        self._repository = repository
        self._responses = response_repository
        self._facts = facts_repository
        self._validations = validation_service
        self._awards = award_repository

    def sheet(self, tender_reference: str) -> dict[str, Any]:
        """Return the current calculation and whether it may still change."""

        return {
            "tender_reference": tender_reference,
            **score_offers(
                read_rules(self._repository.criteria_text(tender_reference)),
                self._responses.list_responses(
                    limit=MAX_OFFERS, offset=0, tender_reference=tender_reference
                ),
                self._repository.entries(tender_reference),
            ),
            "locked": self._lock(tender_reference),
        }

    def enter(
        self,
        tender_reference: str,
        *,
        response_id: str,
        key: str,
        value: Any,
        comment: str,
        user_id: str,
        user_name: str,
    ) -> dict[str, Any]:
        """Record a note, a missing value or the respect of the conditions."""

        sheet = self._open_sheet(tender_reference)
        if response_id not in {item["response_id"] for item in sheet["offers"]}:
            raise OfferScoringError("This offer is not part of the scoring.")
        comment = " ".join(comment.split())
        if value is not None:
            value = _checked(key, value, sheet)
            if not comment:
                raise OfferScoringError("Say where this value comes from, or why.")
        self._repository.add(
            tender_reference,
            response_id,
            user_id,
            Entry(key, value, comment, user_name, _now()),
        )
        return self.sheet(tender_reference)

    def request_decision(
        self, tender_reference: str, *, actor_id: str, user_id: str, user_name: str
    ) -> dict[str, Any]:
        """Ask a validator to choose, with the calculation as it is now."""

        sheet = self._open_sheet(tender_reference)
        if not any(item["total"] is not None for item in sheet["offers"]):
            raise OfferScoringError("At least one complete offer is needed to ask for a decision.")
        now = _now()
        record = ValidationRecord(
            validation_id=str(uuid.uuid4()),
            request=ValidationRequest(
                target_id=tender_reference,
                validation_type=SUPPLIER_CHOICE_VALIDATION,
                requested_by=actor_id,
                summary=f"Supplier choice for {tender_reference}",
                eva_response={"offer_scoring": sheet},
                metadata={
                    "tender_reference": tender_reference,
                    "requested_by_user_id": user_id,
                    "requested_by_name": user_name,
                },
            ),
            status=ValidationStatus.PENDING,
            created_at=now,
            updated_at=now,
        )
        if not self._repository.request_decision(record):
            raise OfferScoringLockedError("A decision is already expected on these offers.")
        return {"validation_id": record.validation_id, "sheet": self.sheet(tender_reference)}

    def _open_sheet(self, tender_reference: str) -> dict[str, Any]:
        sheet = self.sheet(tender_reference)
        if sheet["locked"] == "pending":
            raise OfferScoringLockedError("A decision is already expected on these offers.")
        if sheet["locked"]:
            raise OfferScoringLockedError("The choice of the supplier is already decided.")
        if sheet["state"] != "ready":
            raise OfferScoringError("These offers cannot be scored yet.")
        return sheet

    def _lock(self, tender_reference: str) -> str | None:
        facts = self._facts.load(tender_reference).get(tender_reference)
        award = self._awards.get_latest_by_tender_reference(tender_reference)
        record = None
        if facts is not None and facts.supplier_validation_id:
            record = self._validations.get_validation_record(facts.supplier_validation_id)
        if record is not None and record.status is ValidationStatus.PENDING:
            return "pending"
        if award is not None and award.decision_status not in _GOES_ON:
            return "decided"
        if record is not None and record.status is ValidationStatus.APPROVED:
            # Approved, and its award is still to be recorded.
            recorded = award is not None and award.validation_id == record.validation_id
            return None if recorded else "decided"
        return None


def _checked(key: str, value: Any, sheet: dict[str, Any]) -> Any:
    if key == CONDITIONS:
        if not isinstance(value, bool):
            raise OfferScoringError("Say whether the offer respects the conditions.")
        return value
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise OfferScoringError("Enter a number.")
    judged = {f"note:{item['id']}" for item in sheet["criteria"] if item["kind"] == "human"}
    if key in judged:
        if not 0 <= value <= MAX_NOTE:
            raise OfferScoringError("The note goes from 0 to 20.")
        return value
    if key not in _FACTS:
        raise OfferScoringError("This value cannot be entered.")
    lowest_allowed = value >= 0 if key == "warranty_months" else value > 0
    if not lowest_allowed or value > _LIMITS[key]:
        raise OfferScoringError("This value is not possible.")
    if key == "price":
        return {
            "amount": value,
            "basis": sheet["price_basis"],
            "currency": sheet["currency"] or "MAD",
        }
    return value


def _now() -> str:
    return datetime.now(UTC).isoformat()
