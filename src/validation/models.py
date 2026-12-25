"""Human validation models for EVA."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any


class ValidationStatus(str, Enum):
    """Allowed validation states for human-in-the-loop review."""

    PENDING = "pending"
    APPROVED = "approved"
    CHANGES_REQUESTED = "changes_requested"
    REJECTED = "rejected"


# Its target is one version of a specification. Created only by submitting it.
SPECIFICATION_VALIDATION = "specification_approval"
# Its request keeps the scored offers. Created only from the scoring of a tender.
SUPPLIER_CHOICE_VALIDATION = "supplier_choice"


@dataclass(frozen=True)
class ValidationRequest:
    """Request to create a human validation record."""

    target_id: str
    validation_type: str
    requested_by: str | None = None
    summary: str = ""
    eva_response: dict[str, Any] | None = None
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class ValidationDecision:
    """Human decision submitted against a validation record."""

    status: ValidationStatus
    decided_by: str
    comments: str = ""
    changes_requested: list[str] = field(default_factory=list)
    metadata: dict[str, Any] = field(default_factory=dict)
    # Missing from decisions recorded before these fields existed.
    decided_by_user_id: str | None = None
    decided_by_name: str | None = None
    decided_at: str | None = None


@dataclass(frozen=True)
class ValidationRecord:
    """Stored validation record."""

    validation_id: str
    request: ValidationRequest
    status: ValidationStatus
    created_at: str
    updated_at: str
    decision: ValidationDecision | None = None
