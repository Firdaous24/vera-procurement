"""SQLite repository for internal tender action reminders."""

from __future__ import annotations

import json
from dataclasses import asdict, replace
from typing import Any

from src.tender import (
    TenderActionPriority,
    TenderActionReminderEvent,
    TenderActionReminderRecord,
    TenderActionReminderState,
    TenderActionReminderType,
    TenderActionState,
    TenderActionType,
)

from .database import EVADatabase


class SQLiteTenderActionReminderRepository:
    """Persist internal reminder records and history events."""

    def __init__(self, database: EVADatabase) -> None:
        self._database = database

    def save(
        self,
        record: TenderActionReminderRecord,
        *,
        preserve_handling_state: bool = True,
    ) -> None:
        """Insert or update a reminder while preserving immutable fields."""

        existing = self.get(record.reminder_id)
        if existing is not None:
            preserved = {"created_at": existing.created_at}
            if preserve_handling_state:
                preserved.update(
                    {
                        "state": existing.state,
                        "acknowledged_by": existing.acknowledged_by,
                        "acknowledged_at": existing.acknowledged_at,
                        "dismissed_by": existing.dismissed_by,
                        "dismissed_at": existing.dismissed_at,
                        "dismissal_reason": existing.dismissal_reason,
                    }
                )
            record = replace(record, **preserved)
        connection = self._database.connect()
        try:
            connection.execute(
                """
                INSERT INTO tender_action_reminders (
                    reminder_id,
                    action_id,
                    tender_reference,
                    reminder_type,
                    state,
                    priority,
                    action_priority,
                    action_type,
                    action_state,
                    assigned_to,
                    assigned_role,
                    due_at,
                    message,
                    acknowledged_by,
                    acknowledged_at,
                    dismissed_by,
                    dismissed_at,
                    dismissal_reason,
                    created_at,
                    updated_at,
                    metadata_json,
                    record_json
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(reminder_id) DO UPDATE SET
                    action_id = excluded.action_id,
                    tender_reference = excluded.tender_reference,
                    reminder_type = excluded.reminder_type,
                    state = excluded.state,
                    priority = excluded.priority,
                    action_priority = excluded.action_priority,
                    action_type = excluded.action_type,
                    action_state = excluded.action_state,
                    assigned_to = excluded.assigned_to,
                    assigned_role = excluded.assigned_role,
                    due_at = excluded.due_at,
                    message = excluded.message,
                    acknowledged_by = excluded.acknowledged_by,
                    acknowledged_at = excluded.acknowledged_at,
                    dismissed_by = excluded.dismissed_by,
                    dismissed_at = excluded.dismissed_at,
                    dismissal_reason = excluded.dismissal_reason,
                    updated_at = excluded.updated_at,
                    metadata_json = excluded.metadata_json,
                    record_json = excluded.record_json
                """,
                _record_values(record),
            )
            connection.commit()
        finally:
            connection.close()

    def get(self, reminder_id: str) -> TenderActionReminderRecord | None:
        """Return a reminder by ID."""

        connection = self._database.connect()
        try:
            row = connection.execute(
                """
                SELECT record_json
                FROM tender_action_reminders
                WHERE reminder_id = ?
                """,
                (reminder_id,),
            ).fetchone()
        finally:
            connection.close()
        return _record_from_row(row) if row is not None else None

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
        """Return a filtered page of reminders."""

        where, params = _filters(
            state=state,
            reminder_type=reminder_type,
            tender_reference=tender_reference,
            assigned_to=assigned_to,
            assigned_role=assigned_role,
        )
        connection = self._database.connect()
        try:
            rows = connection.execute(
                f"""
                SELECT record_json
                FROM tender_action_reminders
                {where}
                ORDER BY due_at, priority, reminder_id
                LIMIT ? OFFSET ?
                """,
                (*params, limit, offset),
            ).fetchall()
        finally:
            connection.close()
        return [_record_from_row(row) for row in rows]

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

        where, params = _filters(
            state=state,
            reminder_type=reminder_type,
            tender_reference=tender_reference,
            assigned_to=assigned_to,
            assigned_role=assigned_role,
        )
        connection = self._database.connect()
        try:
            row = connection.execute(
                f"SELECT count(*) AS count FROM tender_action_reminders {where}",
                params,
            ).fetchone()
        finally:
            connection.close()
        return int(row["count"])

    def count_by_state(self) -> dict[str, int]:
        """Return reminder counts grouped by state."""

        connection = self._database.connect()
        try:
            rows = connection.execute(
                """
                SELECT state AS key, count(*) AS count
                FROM tender_action_reminders
                GROUP BY state
                ORDER BY state
                """
            ).fetchall()
        finally:
            connection.close()
        return {str(row["key"]): int(row["count"]) for row in rows}

    def count_by_state_for_action_ids(self, action_ids: set[str]) -> dict[str, int]:
        """Return reminder counts grouped by state for a set of action IDs."""

        if not action_ids:
            return {}
        placeholders = ", ".join("?" for _ in action_ids)
        connection = self._database.connect()
        try:
            rows = connection.execute(
                f"""
                SELECT state AS key, count(*) AS count
                FROM tender_action_reminders
                WHERE action_id IN ({placeholders})
                GROUP BY state
                ORDER BY state
                """,
                tuple(sorted(action_ids)),
            ).fetchall()
        finally:
            connection.close()
        return {str(row["key"]): int(row["count"]) for row in rows}

    def save_event(self, event: TenderActionReminderEvent) -> None:
        """Persist one reminder history event."""

        connection = self._database.connect()
        try:
            connection.execute(
                """
                INSERT INTO tender_action_reminder_events (
                    event_id,
                    reminder_id,
                    event_type,
                    created_at,
                    sequence,
                    payload_json
                )
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    event.event_id,
                    event.reminder_id,
                    event.event_type,
                    event.created_at,
                    event.sequence,
                    json.dumps(event.payload, sort_keys=True),
                ),
            )
            connection.commit()
        finally:
            connection.close()

    def get_events(self, reminder_id: str) -> list[TenderActionReminderEvent]:
        """Return ordered history events for a reminder."""

        connection = self._database.connect()
        try:
            rows = connection.execute(
                """
                SELECT *
                FROM tender_action_reminder_events
                WHERE reminder_id = ?
                ORDER BY sequence, created_at, event_id
                """,
                (reminder_id,),
            ).fetchall()
        finally:
            connection.close()
        return [_event_from_row(row) for row in rows]

    def next_event_sequence(self, reminder_id: str) -> int:
        """Return the next event sequence for a reminder."""

        connection = self._database.connect()
        try:
            row = connection.execute(
                """
                SELECT coalesce(max(sequence), 0) + 1 AS sequence
                FROM tender_action_reminder_events
                WHERE reminder_id = ?
                """,
                (reminder_id,),
            ).fetchone()
        finally:
            connection.close()
        return int(row["sequence"])


def tender_action_reminder_record_to_dict(
    record: TenderActionReminderRecord,
) -> dict[str, Any]:
    """Convert a reminder record to a JSON-friendly dict."""

    data = asdict(record)
    data["reminder_type"] = record.reminder_type.value
    data["state"] = record.state.value
    data["priority"] = record.priority.value
    data["action_priority"] = record.action_priority.value
    data["action_type"] = record.action_type.value
    data["action_state"] = record.action_state.value
    return data


def tender_action_reminder_event_to_dict(
    event: TenderActionReminderEvent,
) -> dict[str, Any]:
    """Convert a reminder history event to a JSON-friendly dict."""

    return asdict(event)


def _record_values(record: TenderActionReminderRecord) -> tuple[Any, ...]:
    return (
        record.reminder_id,
        record.action_id,
        record.tender_reference,
        record.reminder_type.value,
        record.state.value,
        record.priority.value,
        record.action_priority.value,
        record.action_type.value,
        record.action_state.value,
        record.assigned_to,
        record.assigned_role,
        record.due_at,
        record.message,
        record.acknowledged_by,
        record.acknowledged_at,
        record.dismissed_by,
        record.dismissed_at,
        record.dismissal_reason,
        record.created_at,
        record.updated_at,
        json.dumps(record.metadata, sort_keys=True),
        json.dumps(tender_action_reminder_record_to_dict(record), sort_keys=True),
    )


def _record_from_row(row: Any) -> TenderActionReminderRecord:
    data = json.loads(row["record_json"])
    return TenderActionReminderRecord(
        reminder_id=data["reminder_id"],
        action_id=data["action_id"],
        tender_reference=data["tender_reference"],
        reminder_type=TenderActionReminderType(data["reminder_type"]),
        state=TenderActionReminderState(data["state"]),
        priority=TenderActionPriority(data["priority"]),
        action_priority=TenderActionPriority(data["action_priority"]),
        action_type=TenderActionType(data["action_type"]),
        action_state=TenderActionState(data["action_state"]),
        assigned_to=data.get("assigned_to"),
        assigned_role=data.get("assigned_role"),
        due_at=data["due_at"],
        message=data["message"],
        acknowledged_by=data.get("acknowledged_by"),
        acknowledged_at=data.get("acknowledged_at"),
        dismissed_by=data.get("dismissed_by"),
        dismissed_at=data.get("dismissed_at"),
        dismissal_reason=data.get("dismissal_reason", ""),
        created_at=data["created_at"],
        updated_at=data["updated_at"],
        metadata=data.get("metadata", {}),
    )


def _event_from_row(row: Any) -> TenderActionReminderEvent:
    return TenderActionReminderEvent(
        event_id=row["event_id"],
        reminder_id=row["reminder_id"],
        event_type=row["event_type"],
        created_at=row["created_at"],
        sequence=row["sequence"],
        payload=json.loads(row["payload_json"]),
    )


def _filters(
    *,
    state: TenderActionReminderState | None = None,
    reminder_type: TenderActionReminderType | None = None,
    tender_reference: str | None = None,
    assigned_to: str | None = None,
    assigned_role: str | None = None,
) -> tuple[str, tuple[Any, ...]]:
    clauses: list[str] = []
    params: list[Any] = []
    if state is not None:
        clauses.append("state = ?")
        params.append(state.value)
    if reminder_type is not None:
        clauses.append("reminder_type = ?")
        params.append(reminder_type.value)
    if tender_reference is not None:
        clauses.append("tender_reference = ?")
        params.append(tender_reference)
    if assigned_to is not None:
        clauses.append("assigned_to = ?")
        params.append(assigned_to)
    if assigned_role is not None:
        clauses.append("assigned_role = ?")
        params.append(assigned_role)
    if not clauses:
        return "", ()
    return " WHERE " + " AND ".join(clauses), tuple(params)
