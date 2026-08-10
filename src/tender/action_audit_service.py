"""Append-only audit service for managed tender actions."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Protocol

from .models import TenderActionAuditEvent, TenderActionAuditTimeline


class TenderActionAuditNotFoundError(KeyError):
    """Raised when an audit timeline cannot be found."""


class TenderActionAuditRepository(Protocol):
    """Persistence boundary for tender action audit events."""

    def save_event(self, event: TenderActionAuditEvent) -> None:
        """Persist one audit event."""

    def append_event(
        self,
        *,
        audit_event_id: str,
        action_id: str,
        tender_reference: str,
        event_type: str,
        performed_by: str | None,
        performed_role: str | None,
        created_at: str,
        payload: dict,
    ) -> TenderActionAuditEvent:
        """Atomically append one audit event."""

    def get_action_timeline(self, action_id: str) -> TenderActionAuditTimeline | None:
        """Return one action timeline."""

    def get_tender_timeline(self, tender_reference: str) -> list[TenderActionAuditTimeline]:
        """Return all action timelines for a tender."""

    def next_sequence(self, action_id: str) -> int:
        """Return next sequence for action."""

    def count(
        self,
        *,
        action_id: str | None = None,
        tender_reference: str | None = None,
        event_type: str | None = None,
    ) -> int:
        """Count audit events."""

    def list(
        self,
        *,
        action_id: str | None = None,
        tender_reference: str | None = None,
        event_type: str | None = None,
    ) -> list[TenderActionAuditEvent]:
        """List audit events."""


class TenderActionAuditService:
    """Append and read immutable tender action audit events."""

    def __init__(self, repository: TenderActionAuditRepository) -> None:
        self._repository = repository

    def append_event(
        self,
        *,
        action_id: str,
        tender_reference: str,
        event_type: str,
        performed_by: str | None = None,
        performed_role: str | None = None,
        payload: dict | None = None,
        created_at: str | None = None,
    ) -> TenderActionAuditEvent:
        """Append one immutable audit event."""

        return self._repository.append_event(
            audit_event_id=str(uuid.uuid4()),
            action_id=action_id,
            tender_reference=tender_reference,
            event_type=event_type,
            performed_by=performed_by or "system",
            performed_role=performed_role or "system",
            created_at=created_at or _utc_now(),
            payload=payload or {},
        )

    def get_action_timeline(self, action_id: str) -> TenderActionAuditTimeline:
        """Return the audit timeline for one action."""

        timeline = self._repository.get_action_timeline(action_id)
        if timeline is None:
            raise TenderActionAuditNotFoundError(action_id)
        return timeline

    def get_tender_timeline(self, tender_reference: str) -> list[TenderActionAuditTimeline]:
        """Return audit timelines for every action in a tender."""

        timelines = self._repository.get_tender_timeline(tender_reference)
        if not timelines:
            raise TenderActionAuditNotFoundError(tender_reference)
        return timelines


def _utc_now() -> str:
    return datetime.now(UTC).isoformat()
