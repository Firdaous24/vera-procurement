"""Models for final supplier award decisions."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any


class AwardDecisionStatus(str, Enum):
    """Supported final supplier award decision statuses."""

    AWARDED = "awarded"
    NEGOTIATION_REQUIRED = "negotiation_required"
    REJECTED = "rejected"
    TENDER_RELAUNCHED = "tender_relaunched"
    CANCELLED = "cancelled"


@dataclass(frozen=True)
class SupplierAwardDecision:
    """Human decision input for a supplier award."""

    validation_id: str
    selected_supplier_name: str | None
    selected_supplier_email: str | None
    tender_reference: str | None
    decided_by: str
    decision_status: AwardDecisionStatus
    comments: str = ""
    pipeline_run_id: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class AwardDecisionRecord:
    """Immutable stored record of a final supplier award decision."""

    decision_id: str
    validation_id: str
    selected_supplier_name: str | None
    selected_supplier_email: str | None
    tender_reference: str | None
    decision_status: AwardDecisionStatus
    decided_by: str
    comments: str
    created_at: str
    validation_snapshot: dict[str, Any]
    recommendation_snapshot: dict[str, Any] | None = None
    pipeline_run_id: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)
