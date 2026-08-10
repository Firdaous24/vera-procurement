"""SQLite repository for managed tender actions."""

from __future__ import annotations

import json
from dataclasses import asdict, replace
from typing import Any

from src.tender import (
    TenderActionHistoryEvent,
    TenderActionPriority,
    TenderActionRecord,
    TenderActionState,
    TenderActionType,
    TenderLifecycleStatus,
)

from .database import EVADatabase


class SQLiteTenderActionRepository:
    """Persist managed tender actions and history events."""

    def __init__(self, database: EVADatabase) -> None:
        self._database = database

    def save(self, record: TenderActionRecord) -> None:
        """Insert or update a tender action record without replacing events."""

        existing = self.get(record.action_id)
        if existing is not None:
            record = replace(record, created_at=existing.created_at)
        connection = self._database.connect()
        try:
            connection.execute(
                """
                INSERT INTO tender_action_records (
                    action_id,
                    tender_reference,
                    action_type,
                    priority,
                    lifecycle_status,
                    state,
                    assigned_to,
                    assigned_role,
                    acknowledged_by,
                    acknowledged_at,
                    resolution_note,
                    created_at,
                    updated_at,
                    source_pipeline_run_id,
                    validation_id,
                    metadata_json,
                    record_json
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(action_id) DO UPDATE SET
                    tender_reference = excluded.tender_reference,
                    action_type = excluded.action_type,
                    priority = excluded.priority,
                    lifecycle_status = excluded.lifecycle_status,
                    state = excluded.state,
                    assigned_to = excluded.assigned_to,
                    assigned_role = excluded.assigned_role,
                    acknowledged_by = excluded.acknowledged_by,
                    acknowledged_at = excluded.acknowledged_at,
                    resolution_note = excluded.resolution_note,
                    updated_at = excluded.updated_at,
                    source_pipeline_run_id = excluded.source_pipeline_run_id,
                    validation_id = excluded.validation_id,
                    metadata_json = excluded.metadata_json,
                    record_json = excluded.record_json
                """,
                (
                    record.action_id,
                    record.tender_reference,
                    record.action_type.value,
                    record.priority.value,
                    record.lifecycle_status.value,
                    record.state.value,
                    record.assigned_to,
                    record.assigned_role,
                    record.acknowledged_by,
                    record.acknowledged_at,
                    record.resolution_note,
                    record.created_at,
                    record.updated_at,
                    record.source_pipeline_run_id,
                    record.validation_id,
                    json.dumps(record.metadata, sort_keys=True),
                    json.dumps(tender_action_record_to_dict(record), sort_keys=True),
                ),
            )
            connection.commit()
        finally:
            connection.close()

    def get(self, action_id: str) -> TenderActionRecord | None:
        """Return a tender action record by ID."""

        connection = self._database.connect()
        try:
            row = connection.execute(
                """
                SELECT record_json
                FROM tender_action_records
                WHERE action_id = ?
                """,
                (action_id,),
            ).fetchone()
        finally:
            connection.close()
        return _record_from_row(row) if row is not None else None

    def list(
        self,
        *,
        state: TenderActionState | None = None,
        priority: TenderActionPriority | None = None,
        action_type: TenderActionType | None = None,
        assigned_to: str | None = None,
        assigned_role: str | None = None,
        tender_reference: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> list[TenderActionRecord]:
        """Return a filtered page of tender action records."""

        where, params = _filters(
            state=state,
            priority=priority,
            action_type=action_type,
            assigned_to=assigned_to,
            assigned_role=assigned_role,
            tender_reference=tender_reference,
        )
        connection = self._database.connect()
        try:
            rows = connection.execute(
                f"""
                SELECT record_json
                FROM tender_action_records
                {where}
                ORDER BY updated_at DESC, action_id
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
        state: TenderActionState | None = None,
        priority: TenderActionPriority | None = None,
        action_type: TenderActionType | None = None,
        assigned_to: str | None = None,
        assigned_role: str | None = None,
        tender_reference: str | None = None,
    ) -> int:
        """Count filtered tender action records."""

        where, params = _filters(
            state=state,
            priority=priority,
            action_type=action_type,
            assigned_to=assigned_to,
            assigned_role=assigned_role,
            tender_reference=tender_reference,
        )
        connection = self._database.connect()
        try:
            row = connection.execute(
                f"SELECT count(*) AS count FROM tender_action_records {where}",
                params,
            ).fetchone()
        finally:
            connection.close()
        return int(row["count"])

    def count_by_state(self) -> dict[str, int]:
        """Return managed action counts grouped by state."""

        return self._count_by_column("state")

    def count_by_priority(self) -> dict[str, int]:
        """Return managed action counts grouped by priority."""

        return self._count_by_column("priority")

    def count_by_action_type(self) -> dict[str, int]:
        """Return managed action counts grouped by action type."""

        return self._count_by_column("action_type")

    def count_by_assigned_to(self) -> dict[str, int]:
        """Return managed action counts grouped by assignee."""

        return self._count_by_nullable_column("assigned_to")

    def count_by_assigned_role(self) -> dict[str, int]:
        """Return managed action counts grouped by assigned role."""

        return self._count_by_nullable_column("assigned_role")

    def count_by_tender_reference(self) -> dict[str, int]:
        """Return managed action counts grouped by tender reference."""

        return self._count_by_column("tender_reference")

    def list_due_candidate_records(self) -> list[TenderActionRecord]:
        """Return non-closed records that may contain metadata due dates."""

        connection = self._database.connect()
        try:
            rows = connection.execute(
                """
                SELECT record_json
                FROM tender_action_records
                WHERE state NOT IN (?, ?)
                ORDER BY updated_at DESC, action_id
                """,
                (
                    TenderActionState.RESOLVED.value,
                    TenderActionState.DISMISSED.value,
                ),
            ).fetchall()
        finally:
            connection.close()
        return [_record_from_row(row) for row in rows]

    def list_for_analytics(
        self,
        *,
        state: TenderActionState | None = None,
        priority: TenderActionPriority | None = None,
        action_type: TenderActionType | None = None,
        assigned_to: str | None = None,
        assigned_role: str | None = None,
        tender_reference: str | None = None,
        created_from: str | None = None,
        created_to: str | None = None,
    ) -> list[TenderActionRecord]:
        """Return filtered records for analytics calculations."""

        where, params = _filters(
            state=state,
            priority=priority,
            action_type=action_type,
            assigned_to=assigned_to,
            assigned_role=assigned_role,
            tender_reference=tender_reference,
        )
        clauses = []
        mutable_params = list(params)
        if where:
            clauses.append(where.removeprefix(" WHERE "))
        if created_from is not None:
            clauses.append("created_at >= ?")
            mutable_params.append(created_from)
        if created_to is not None:
            clauses.append("created_at <= ?")
            mutable_params.append(created_to)
        final_where = " WHERE " + " AND ".join(clauses) if clauses else ""
        connection = self._database.connect()
        try:
            rows = connection.execute(
                f"""
                SELECT record_json
                FROM tender_action_records
                {final_where}
                ORDER BY created_at, action_id
                """,
                tuple(mutable_params),
            ).fetchall()
        finally:
            connection.close()
        return [_record_from_row(row) for row in rows]

    def _count_by_column(self, column: str) -> dict[str, int]:
        allowed_columns = {
            "state",
            "priority",
            "action_type",
            "tender_reference",
        }
        if column not in allowed_columns:
            raise ValueError(f"Unsupported aggregation column: {column}")
        connection = self._database.connect()
        try:
            rows = connection.execute(
                f"""
                SELECT {column} AS key, count(*) AS count
                FROM tender_action_records
                GROUP BY {column}
                ORDER BY {column}
                """
            ).fetchall()
        finally:
            connection.close()
        return {str(row["key"]): int(row["count"]) for row in rows}

    def _count_by_nullable_column(self, column: str) -> dict[str, int]:
        allowed_columns = {"assigned_to", "assigned_role"}
        if column not in allowed_columns:
            raise ValueError(f"Unsupported aggregation column: {column}")
        connection = self._database.connect()
        try:
            rows = connection.execute(
                f"""
                SELECT coalesce(nullif({column}, ''), 'unassigned') AS key,
                       count(*) AS count
                FROM tender_action_records
                GROUP BY coalesce(nullif({column}, ''), 'unassigned')
                ORDER BY key
                """
            ).fetchall()
        finally:
            connection.close()
        return {str(row["key"]): int(row["count"]) for row in rows}

    def save_event(self, event: TenderActionHistoryEvent) -> None:
        """Persist one action history event."""

        connection = self._database.connect()
        try:
            connection.execute(
                """
                INSERT INTO tender_action_events (
                    event_id,
                    action_id,
                    event_type,
                    created_at,
                    sequence,
                    payload_json
                )
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    event.event_id,
                    event.action_id,
                    event.event_type,
                    event.created_at,
                    event.sequence,
                    json.dumps(event.payload, sort_keys=True),
                ),
            )
            connection.commit()
        finally:
            connection.close()

    def get_events(self, action_id: str) -> list[TenderActionHistoryEvent]:
        """Return ordered history events for an action."""

        connection = self._database.connect()
        try:
            rows = connection.execute(
                """
                SELECT *
                FROM tender_action_events
                WHERE action_id = ?
                ORDER BY sequence, created_at, event_id
                """,
                (action_id,),
            ).fetchall()
        finally:
            connection.close()
        return [_event_from_row(row) for row in rows]

    def next_event_sequence(self, action_id: str) -> int:
        """Return the next event sequence for an action."""

        connection = self._database.connect()
        try:
            row = connection.execute(
                """
                SELECT coalesce(max(sequence), 0) + 1 AS sequence
                FROM tender_action_events
                WHERE action_id = ?
                """,
                (action_id,),
            ).fetchone()
        finally:
            connection.close()
        return int(row["sequence"])


def tender_action_record_to_dict(record: TenderActionRecord) -> dict[str, Any]:
    """Convert a managed tender action record to a JSON-friendly dict."""

    data = asdict(record)
    data["action_type"] = record.action_type.value
    data["priority"] = record.priority.value
    data["lifecycle_status"] = record.lifecycle_status.value
    data["state"] = record.state.value
    return data


def tender_action_event_to_dict(event: TenderActionHistoryEvent) -> dict[str, Any]:
    """Convert an action history event to a JSON-friendly dict."""

    return asdict(event)


def _record_from_row(row: Any) -> TenderActionRecord:
    data = json.loads(row["record_json"])
    return TenderActionRecord(
        action_id=data["action_id"],
        tender_reference=data["tender_reference"],
        action_type=TenderActionType(data["action_type"]),
        priority=TenderActionPriority(data["priority"]),
        lifecycle_status=TenderLifecycleStatus(data["lifecycle_status"]),
        state=TenderActionState(data["state"]),
        assigned_to=data.get("assigned_to"),
        assigned_role=data.get("assigned_role"),
        acknowledged_by=data.get("acknowledged_by"),
        acknowledged_at=data.get("acknowledged_at"),
        resolution_note=data.get("resolution_note", ""),
        created_at=data["created_at"],
        updated_at=data["updated_at"],
        source_pipeline_run_id=data.get("source_pipeline_run_id"),
        validation_id=data.get("validation_id"),
        metadata=data.get("metadata", {}),
    )


def _event_from_row(row: Any) -> TenderActionHistoryEvent:
    return TenderActionHistoryEvent(
        event_id=row["event_id"],
        action_id=row["action_id"],
        event_type=row["event_type"],
        created_at=row["created_at"],
        sequence=row["sequence"],
        payload=json.loads(row["payload_json"]),
    )


def _filters(
    *,
    state: TenderActionState | None = None,
    priority: TenderActionPriority | None = None,
    action_type: TenderActionType | None = None,
    assigned_to: str | None = None,
    assigned_role: str | None = None,
    tender_reference: str | None = None,
) -> tuple[str, tuple[Any, ...]]:
    clauses: list[str] = []
    params: list[Any] = []
    if state is not None:
        clauses.append("state = ?")
        params.append(state.value)
    if priority is not None:
        clauses.append("priority = ?")
        params.append(priority.value)
    if action_type is not None:
        clauses.append("action_type = ?")
        params.append(action_type.value)
    if assigned_to is not None:
        clauses.append("assigned_to = ?")
        params.append(assigned_to)
    if assigned_role is not None:
        clauses.append("assigned_role = ?")
        params.append(assigned_role)
    if tender_reference is not None:
        clauses.append("tender_reference = ?")
        params.append(tender_reference)
    if not clauses:
        return "", ()
    return " WHERE " + " AND ".join(clauses), tuple(params)
