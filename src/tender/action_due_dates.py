"""Shared due-date helpers for managed tender actions."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from .models import TenderActionRecord, TenderActionState

CLOSED_ACTION_STATES = {
    TenderActionState.RESOLVED,
    TenderActionState.DISMISSED,
}


def parse_due_at(value: Any) -> datetime | None:
    """Parse an optional ISO-8601 due date."""

    if not isinstance(value, str) or not value.strip():
        return None
    try:
        return normalize_datetime(datetime.fromisoformat(value.replace("Z", "+00:00")))
    except ValueError:
        return None


def record_due_at(record: TenderActionRecord) -> datetime | None:
    """Return the date given by hand, or else the one its priority gives."""

    return parse_due_at(record.metadata.get("due_at")) or parse_due_at(
        record.metadata.get("sla_due_at")
    )


def normalize_datetime(value: datetime) -> datetime:
    """Normalize datetimes to UTC, assuming UTC for naive values."""

    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def is_closed_action(record: TenderActionRecord) -> bool:
    """Return whether a managed action is closed for reminder purposes."""

    return record.state in CLOSED_ACTION_STATES
