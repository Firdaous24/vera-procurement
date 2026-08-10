"""Internal reminders for managed tender actions."""

from __future__ import annotations

import re
import uuid
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Protocol

from .action_due_dates import normalize_datetime, record_due_at
from .action_audit_service import TenderActionAuditService
from .models import (
    TenderActionPriority,
    TenderActionRecord,
    TenderActionReminderEvent,
    TenderActionReminderRecord,
    TenderActionReminderState,
    TenderActionReminderSyncResult,
    TenderActionReminderType,
    TenderActionState,
)


class TenderActionReminderNotFoundError(KeyError):
    """Raised when a reminder record cannot be found."""


class TenderActionReminderConflictError(RuntimeError):
    """Raised when a reminder operation conflicts with existing state."""


class TenderActionReminderInvalidOperationError(ValueError):
    """Raised when a reminder operation is invalid."""


class TenderActionReminderActionRepository(Protocol):
    """Read boundary for managed actions that may need reminders."""

    def list_due_candidate_records(self) -> list[TenderActionRecord]:
        """Return non-closed managed actions that may have due dates."""


class TenderActionReminderRepository(Protocol):
    """Persistence boundary for reminder records and history."""

    def save(
        self,
        record: TenderActionReminderRecord,
        *,
        preserve_handling_state: bool = True,
    ) -> None:
        """Persist one reminder."""

    def get(self, reminder_id: str) -> TenderActionReminderRecord | None:
        """Return one reminder."""

    def list(
        self,
        *,
        state: TenderActionReminderState | None = None,
        reminder_type: TenderActionReminderType | None = None,
        tender_reference: str | None = None,
        assigned_to: str | None = None,
        assigned_role: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> list[TenderActionReminderRecord]:
        """Return filtered reminders."""

    def count(
        self,
        *,
        state: TenderActionReminderState | None = None,
        reminder_type: TenderActionReminderType | None = None,
        tender_reference: str | None = None,
        assigned_to: str | None = None,
        assigned_role: str | None = None,
    ) -> int:
        """Count filtered reminders."""

    def save_event(self, event: TenderActionReminderEvent) -> None:
        """Persist one reminder history event."""

    def get_events(self, reminder_id: str) -> list[TenderActionReminderEvent]:
        """Return reminder history events."""

    def next_event_sequence(self, reminder_id: str) -> int:
        """Return the next reminder event sequence."""


class TenderActionReminderService:
    """Generate and manage internal due-date reminders."""

    def __init__(
        self,
        action_repository: TenderActionReminderActionRepository,
        reminder_repository: TenderActionReminderRepository,
        audit_service: TenderActionAuditService | None = None,
    ) -> None:
        self._action_repository = action_repository
        self._reminder_repository = reminder_repository
        self._audit_service = audit_service

    def sync_reminders(
        self,
        *,
        now: datetime | None = None,
        upcoming_window_hours: int = 24,
    ) -> TenderActionReminderSyncResult:
        """Generate active reminders for overdue and upcoming due actions."""

        if upcoming_window_hours < 0:
            raise TenderActionReminderInvalidOperationError(
                "upcoming_window_hours must be zero or greater."
            )
        effective_now = normalize_datetime(now or datetime.now(UTC))
        window_end = effective_now + timedelta(hours=upcoming_window_hours)
        reminders = []
        created = updated = unchanged = 0
        for action in self._action_repository.list_due_candidate_records():
            due_at = record_due_at(action)
            if due_at is None:
                continue
            reminder_type = _reminder_type(due_at, effective_now, window_end)
            if reminder_type is None:
                continue
            reminder = _record_from_action(action, reminder_type, due_at, effective_now)
            existing = self._reminder_repository.get(reminder.reminder_id)
            self._reminder_repository.save(reminder, preserve_handling_state=True)
            stored = self._reminder_repository.get(reminder.reminder_id)
            reminders.append(stored)
            if existing is None:
                created += 1
                self._save_event(stored, "reminder_created")
                self._audit(
                    stored,
                    "reminder_created",
                    payload=_event_payload(stored),
                )
            elif _reminder_generation_changed(existing, reminder):
                updated += 1
            else:
                unchanged += 1
        return TenderActionReminderSyncResult(
            reminders=reminders,
            created=created,
            updated=updated,
            unchanged=unchanged,
        )

    def list_reminders(
        self,
        *,
        state: TenderActionReminderState | None = None,
        reminder_type: TenderActionReminderType | None = None,
        tender_reference: str | None = None,
        assigned_to: str | None = None,
        assigned_role: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[list[TenderActionReminderRecord], int]:
        """Return a filtered page and count of reminders."""

        return (
            self._reminder_repository.list(
                state=state,
                reminder_type=reminder_type,
                tender_reference=tender_reference,
                assigned_to=assigned_to,
                assigned_role=assigned_role,
                limit=limit,
                offset=offset,
            ),
            self._reminder_repository.count(
                state=state,
                reminder_type=reminder_type,
                tender_reference=tender_reference,
                assigned_to=assigned_to,
                assigned_role=assigned_role,
            ),
        )

    def get_reminder(self, reminder_id: str) -> TenderActionReminderRecord:
        """Return one reminder by ID."""

        record = self._reminder_repository.get(reminder_id)
        if record is None:
            raise TenderActionReminderNotFoundError(reminder_id)
        return record

    def acknowledge_reminder(
        self,
        reminder_id: str,
        *,
        acknowledged_by: str,
    ) -> TenderActionReminderRecord:
        """Acknowledge an active reminder."""

        if not acknowledged_by.strip():
            raise TenderActionReminderInvalidOperationError(
                "acknowledged_by is required."
            )
        record = self.get_reminder(reminder_id)
        if record.acknowledged_by is not None:
            if record.acknowledged_by == acknowledged_by:
                return record
            raise TenderActionReminderConflictError(
                "Reminder was already acknowledged by a different user."
            )
        if record.state is TenderActionReminderState.DISMISSED:
            raise TenderActionReminderInvalidOperationError(
                "Dismissed reminders cannot be acknowledged."
            )
        now = _utc_now()
        updated = replace(
            record,
            state=TenderActionReminderState.ACKNOWLEDGED,
            acknowledged_by=acknowledged_by,
            acknowledged_at=now,
            updated_at=now,
        )
        self._reminder_repository.save(updated, preserve_handling_state=False)
        self._save_event(
            updated,
            "reminder_acknowledged",
            {"acknowledged_by": acknowledged_by},
        )
        self._audit(
            updated,
            "reminder_acknowledged",
            performed_by=acknowledged_by,
            payload={"acknowledged_by": acknowledged_by},
        )
        return updated

    def dismiss_reminder(
        self,
        reminder_id: str,
        *,
        dismissed_by: str,
        reason: str | None = None,
    ) -> TenderActionReminderRecord:
        """Dismiss an active or acknowledged reminder."""

        if not dismissed_by.strip():
            raise TenderActionReminderInvalidOperationError("dismissed_by is required.")
        record = self.get_reminder(reminder_id)
        if record.dismissed_by is not None:
            if record.dismissed_by == dismissed_by:
                return record
            raise TenderActionReminderConflictError(
                "Reminder was already dismissed by a different user."
            )
        now = _utc_now()
        updated = replace(
            record,
            state=TenderActionReminderState.DISMISSED,
            dismissed_by=dismissed_by,
            dismissed_at=now,
            dismissal_reason=reason or "",
            updated_at=now,
        )
        self._reminder_repository.save(updated, preserve_handling_state=False)
        self._save_event(
            updated,
            "reminder_dismissed",
            {"dismissed_by": dismissed_by, "reason": reason or ""},
        )
        self._audit(
            updated,
            "reminder_dismissed",
            performed_by=dismissed_by,
            payload={"dismissed_by": dismissed_by, "reason": reason or ""},
        )
        return updated

    def list_reminder_events(
        self,
        reminder_id: str,
    ) -> list[TenderActionReminderEvent]:
        """Return ordered reminder history events."""

        self.get_reminder(reminder_id)
        return self._reminder_repository.get_events(reminder_id)

    def _save_event(
        self,
        record: TenderActionReminderRecord,
        event_type: str,
        payload: dict | None = None,
    ) -> None:
        self._reminder_repository.save_event(
            TenderActionReminderEvent(
                event_id=str(uuid.uuid4()),
                reminder_id=record.reminder_id,
                event_type=event_type,
                created_at=_utc_now(),
                sequence=self._reminder_repository.next_event_sequence(
                    record.reminder_id
                ),
                payload=payload or _event_payload(record),
            )
        )

    def _audit(
        self,
        record: TenderActionReminderRecord,
        event_type: str,
        *,
        performed_by: str | None = None,
        performed_role: str | None = None,
        payload: dict | None = None,
    ) -> None:
        if self._audit_service is None:
            return
        self._audit_service.append_event(
            action_id=record.action_id,
            tender_reference=record.tender_reference,
            event_type=event_type,
            performed_by=performed_by,
            performed_role=performed_role,
            payload={
                "reminder_id": record.reminder_id,
                **(payload or {}),
            },
        )


def tender_action_reminder_sync_result_to_dict(
    result: TenderActionReminderSyncResult,
) -> dict:
    """Convert a reminder sync result to a JSON-friendly dict."""

    from src.persistence import tender_action_reminder_record_to_dict

    return {
        "reminders": [
            tender_action_reminder_record_to_dict(record)
            for record in result.reminders
        ],
        "created": result.created,
        "updated": result.updated,
        "unchanged": result.unchanged,
    }


def _record_from_action(
    action: TenderActionRecord,
    reminder_type: TenderActionReminderType,
    due_at: datetime,
    now: datetime,
) -> TenderActionReminderRecord:
    priority = _reminder_priority(action.priority, reminder_type)
    due_at_text = due_at.isoformat()
    return TenderActionReminderRecord(
        reminder_id=_reminder_id(action.action_id, reminder_type, due_at_text),
        action_id=action.action_id,
        tender_reference=action.tender_reference,
        reminder_type=reminder_type,
        state=TenderActionReminderState.ACTIVE,
        priority=priority,
        action_priority=action.priority,
        action_type=action.action_type,
        action_state=action.state,
        assigned_to=action.assigned_to,
        assigned_role=action.assigned_role,
        due_at=due_at_text,
        message=_message(action, reminder_type, due_at, now),
        acknowledged_by=None,
        acknowledged_at=None,
        dismissed_by=None,
        dismissed_at=None,
        dismissal_reason="",
        created_at=_utc_now(),
        updated_at=_utc_now(),
        metadata={"source_due_at": due_at_text},
    )


def _reminder_type(
    due_at: datetime,
    now: datetime,
    window_end: datetime,
) -> TenderActionReminderType | None:
    if due_at < now:
        return TenderActionReminderType.OVERDUE
    if due_at <= window_end:
        return TenderActionReminderType.UPCOMING_DUE
    return None


def _reminder_priority(
    action_priority: TenderActionPriority,
    reminder_type: TenderActionReminderType,
) -> TenderActionPriority:
    if reminder_type is TenderActionReminderType.UPCOMING_DUE:
        return action_priority
    if action_priority in {TenderActionPriority.CRITICAL, TenderActionPriority.HIGH}:
        return TenderActionPriority.CRITICAL
    return TenderActionPriority.HIGH


def _message(
    action: TenderActionRecord,
    reminder_type: TenderActionReminderType,
    due_at: datetime,
    now: datetime,
) -> str:
    if reminder_type is TenderActionReminderType.OVERDUE:
        delta = now - due_at
        timing = f"overdue by {_duration_text(delta)}"
    else:
        delta = due_at - now
        timing = f"due in {_duration_text(delta)}"
    assignee = action.assigned_to or "unassigned"
    role = action.assigned_role or "unassigned"
    return (
        f"Action {action.action_id} for tender {action.tender_reference} "
        f"({action.action_type.value}) is {timing}. Current state: "
        f"{action.state.value}. Assignee: {assignee}. Role: {role}. "
        f"Due date: {due_at.isoformat()}."
    )


def _duration_text(delta: timedelta) -> str:
    total_seconds = max(0, int(delta.total_seconds()))
    hours, remainder = divmod(total_seconds, 3600)
    minutes = remainder // 60
    if hours:
        return f"{hours}h {minutes}m"
    return f"{minutes}m"


def _reminder_id(
    action_id: str,
    reminder_type: TenderActionReminderType,
    due_at: str,
) -> str:
    stable = re.sub(r"[^A-Za-z0-9_.:-]+", "-", due_at)
    return f"{action_id}:{reminder_type.value}:{stable}"


def _reminder_generation_changed(
    existing: TenderActionReminderRecord,
    generated: TenderActionReminderRecord,
) -> bool:
    return any(
        (
            existing.message != generated.message,
            existing.priority != generated.priority,
            existing.action_state != generated.action_state,
            existing.assigned_to != generated.assigned_to,
            existing.assigned_role != generated.assigned_role,
        )
    )


def _event_payload(record: TenderActionReminderRecord) -> dict:
    return {
        "state": record.state.value,
        "reminder_type": record.reminder_type.value,
        "priority": record.priority.value,
    }


def _utc_now() -> str:
    return datetime.now(UTC).isoformat()
