"""The five stages shown to users, and the next step of a tender.

This is the only place where an exact state becomes a stage. The home page, the
registry and the export all use it, so that they always show the same figures.
"""

from __future__ import annotations

from enum import Enum

from .facts import TenderDocument
from .models import TenderLifecycleStatus as Status


class TenderStage(str, Enum):
    """Stages of the chart. Cancelled tenders are kept out of it."""

    DRAFTING = "drafting"
    OFFERS_EXPECTED = "offers_expected"
    EVALUATION = "evaluation"
    VALIDATION = "validation"
    AWARDED = "awarded"
    CANCELLED = "cancelled"


CHART_STAGES = tuple(stage for stage in TenderStage if stage is not TenderStage.CANCELLED)

_STAGE_BY_STATUS = {
    Status.TENDER_RELAUNCHED: TenderStage.OFFERS_EXPECTED,
    Status.EVALUATED: TenderStage.EVALUATION,
    Status.RECOMMENDATION_READY: TenderStage.EVALUATION,
    Status.CHANGES_REQUESTED: TenderStage.EVALUATION,
    Status.VALIDATION_REJECTED: TenderStage.EVALUATION,
    Status.NEGOTIATION_REQUIRED: TenderStage.EVALUATION,
    Status.PENDING_VALIDATION: TenderStage.VALIDATION,
    Status.APPROVED_FOR_DECISION: TenderStage.VALIDATION,
    Status.AWARDED: TenderStage.AWARDED,
    Status.CANCELLED: TenderStage.CANCELLED,
}


def stage_of(
    status: Status, *, offer_count: int, document: TenderDocument | None
) -> TenderStage:
    """Return the stage of a tender."""

    if status in _STAGE_BY_STATUS:
        return _STAGE_BY_STATUS[status]
    if offer_count > 0:
        return TenderStage.EVALUATION
    if status is Status.RESPONSES_RECEIVED or (document is not None and document.approved):
        return TenderStage.OFFERS_EXPECTED
    # An interview, a document to finish, or a run that failed before any offer.
    return TenderStage.DRAFTING


_BUYER, _VALIDATOR = "buyer", "validator"

_STEP_BY_STATUS = {
    Status.FAILED: ("investigate", _BUYER),
    Status.TENDER_RELAUNCHED: ("wait_offers", None),
    Status.EVALUATED: ("compare_offers", _BUYER),
    Status.RECOMMENDATION_READY: ("request_supplier_approval", _BUYER),
    Status.CHANGES_REQUESTED: ("review_supplier_choice", _BUYER),
    Status.VALIDATION_REJECTED: ("review_supplier_choice", _BUYER),
    Status.NEGOTIATION_REQUIRED: ("negotiate", _BUYER),
    Status.PENDING_VALIDATION: ("decide_supplier", _VALIDATOR),
    Status.APPROVED_FOR_DECISION: ("record_award", _VALIDATOR),
    Status.AWARDED: (None, None),
    Status.CANCELLED: (None, None),
}

_STEP_BY_DOCUMENT = {
    "interview": ("resume_interview", _BUYER),
    "in_progress": ("wait_writing", None),
    "submitted": ("decide_document", _VALIDATOR),
    "changes_requested": ("correct_document", _BUYER),
    "rejected": ("correct_document", _BUYER),
}


def next_step(
    status: Status,
    *,
    offer_count: int,
    document: TenderDocument | None,
    saved_as_tender: bool,
) -> tuple[str | None, str | None]:
    """Return what comes next and the role in charge, if somebody has to act."""

    if status in _STEP_BY_STATUS:
        return _STEP_BY_STATUS[status]
    if status is Status.RESPONSES_RECEIVED:
        return ("evaluate_offers", _BUYER) if offer_count > 0 else ("wait_offers", None)
    if document is None:
        return "finish_intake", _BUYER
    if document.status == "approved":
        return ("wait_offers", None) if saved_as_tender else ("save_tender", _BUYER)
    return _STEP_BY_DOCUMENT.get(document.status, ("review_document", _BUYER))
