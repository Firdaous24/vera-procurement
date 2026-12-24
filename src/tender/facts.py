"""What the database knows about a tender outside its supplier pipeline runs."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True)
class TenderDocument:
    """The interview behind a tender and the state of its latest version."""

    session_id: str
    # "interview" until a version exists, then the status of the latest one.
    status: str
    approved: bool = False
    version_number: int | None = None
    validation_id: str | None = None


@dataclass(frozen=True)
class TenderFacts:
    """Read-only facts about one tender reference."""

    tender_reference: str
    title: str | None = None
    owner_user_id: str | None = None
    owner_name: str | None = None
    saved_as_tender: bool = False
    document: TenderDocument | None = None
    offer_count: int = 0
    evaluated_count: int = 0
    has_recommendation: bool = False
    supplier_validation_id: str | None = None
    created_at: str | None = None
    updated_at: str | None = None


class TenderFactsRepository(Protocol):
    """Read boundary for tender facts."""

    def load(self, tender_reference: str | None = None) -> dict[str, TenderFacts]:
        """Return the facts of one tender, or of every tender, by reference."""
