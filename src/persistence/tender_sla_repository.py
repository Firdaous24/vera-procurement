"""SQLite repository for managed tender action SLA records."""

from __future__ import annotations

import json
import sqlite3
from dataclasses import replace
from typing import Any

from src.tender import (
    TenderActionPriority,
    TenderActionSLA,
    TenderActionType,
    TenderSLAEscalationEvent,
    TenderSLAStatus,
)

from .database import EVADatabase
from src.tender.sla_serialization import (
    tender_action_escalation_to_dict,
    tender_action_sla_to_dict,
)


class SQLiteTenderSLARepository:
    """Persist SLA records and append-only escalation events."""

    def __init__(self, database: EVADatabase) -> None:
        self._database = database

    def create(self, record: TenderActionSLA) -> None:
        """Create or update an SLA record."""

        self.update(record)

    def update(self, record: TenderActionSLA) -> None:
        """Upsert one SLA record while preserving original created_at."""

        self.update_with_escalations(record, [])

    def update_with_escalations(
        self,
        record: TenderActionSLA,
        escalation_events: list[TenderSLAEscalationEvent],
    ) -> None:
        """Upsert an SLA record and escalation events in one transaction."""

        existing = self.get(record.action_id)
        if existing is not None:
            record = replace(record, created_at=existing.created_at)
        connection = self._database.connect()
        try:
            connection.execute("BEGIN IMMEDIATE")
            connection.execute(
                """
                INSERT INTO tender_action_sla (
                    action_id,
                    tender_reference,
                    priority,
                    action_type,
                    sla_policy_id,
                    created_at,
                    due_at,
                    status,
                    breached_at,
                    completed_at,
                    remaining_seconds,
                    elapsed_seconds,
                    escalation_level,
                    record_json
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(action_id) DO UPDATE SET
                    tender_reference = excluded.tender_reference,
                    priority = excluded.priority,
                    action_type = excluded.action_type,
                    sla_policy_id = excluded.sla_policy_id,
                    due_at = excluded.due_at,
                    status = excluded.status,
                    breached_at = excluded.breached_at,
                    completed_at = excluded.completed_at,
                    remaining_seconds = excluded.remaining_seconds,
                    elapsed_seconds = excluded.elapsed_seconds,
                    escalation_level = excluded.escalation_level,
                    record_json = excluded.record_json
                """,
                _sla_params(record),
            )
            for event in escalation_events:
                _insert_escalation(connection, event)
            connection.commit()
        except sqlite3.Error:
            connection.rollback()
            raise
        finally:
            connection.close()

    def get(self, action_id: str) -> TenderActionSLA | None:
        """Return one SLA record by action ID."""

        connection = self._database.connect()
        try:
            row = connection.execute(
                """
                SELECT record_json
                FROM tender_action_sla
                WHERE action_id = ?
                """,
                (action_id,),
            ).fetchone()
        finally:
            connection.close()
        return _sla_from_row(row) if row is not None else None

    def get_many(self, action_ids: list[str]) -> dict[str, TenderActionSLA]:
        """Return SLA records for the given action IDs keyed by action ID."""

        if not action_ids:
            return {}
        placeholders = ", ".join("?" for _ in action_ids)
        connection = self._database.connect()
        try:
            rows = connection.execute(
                f"""
                SELECT record_json
                FROM tender_action_sla
                WHERE action_id IN ({placeholders})
                ORDER BY action_id
                """,
                tuple(action_ids),
            ).fetchall()
        finally:
            connection.close()
        records = [_sla_from_row(row) for row in rows]
        return {record.action_id: record for record in records}

    def list(
        self,
        *,
        tender_reference: str | None = None,
        priority: TenderActionPriority | None = None,
        status: TenderSLAStatus | None = None,
        overdue_only: bool = False,
        warning_only: bool = False,
        assigned_to: str | None = None,
        assigned_role: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> list[TenderActionSLA]:
        """Return filtered SLA records."""

        where, params = _filters(
            tender_reference=tender_reference,
            priority=priority,
            status=status,
            overdue_only=overdue_only,
            warning_only=warning_only,
            assigned_to=assigned_to,
            assigned_role=assigned_role,
        )
        connection = self._database.connect()
        try:
            rows = connection.execute(
                f"""
                SELECT sla.record_json
                FROM tender_action_sla AS sla
                LEFT JOIN tender_action_records AS action
                    ON action.action_id = sla.action_id
                {where}
                ORDER BY sla.due_at ASC, sla.action_id ASC
                LIMIT ? OFFSET ?
                """,
                (*params, limit, offset),
            ).fetchall()
        finally:
            connection.close()
        return [_sla_from_row(row) for row in rows]

    def count(
        self,
        *,
        tender_reference: str | None = None,
        priority: TenderActionPriority | None = None,
        status: TenderSLAStatus | None = None,
        overdue_only: bool = False,
        warning_only: bool = False,
        assigned_to: str | None = None,
        assigned_role: str | None = None,
    ) -> int:
        """Count filtered SLA records."""

        where, params = _filters(
            tender_reference=tender_reference,
            priority=priority,
            status=status,
            overdue_only=overdue_only,
            warning_only=warning_only,
            assigned_to=assigned_to,
            assigned_role=assigned_role,
        )
        connection = self._database.connect()
        try:
            row = connection.execute(
                f"""
                SELECT count(*) AS count
                FROM tender_action_sla AS sla
                LEFT JOIN tender_action_records AS action
                    ON action.action_id = sla.action_id
                {where}
                """,
                params,
            ).fetchone()
        finally:
            connection.close()
        return int(row["count"])

    def list_overdue(self) -> list[TenderActionSLA]:
        """Return breached SLA records."""

        return self.list(status=TenderSLAStatus.BREACHED, limit=200, offset=0)

    def list_warning(self) -> list[TenderActionSLA]:
        """Return SLA records currently in warning status."""

        return self.list(status=TenderSLAStatus.WARNING, limit=200, offset=0)

    def save_escalation(self, event: TenderSLAEscalationEvent) -> None:
        """Append one escalation event."""

        connection = self._database.connect()
        try:
            _insert_escalation(connection, event)
            connection.commit()
        finally:
            connection.close()

    def list_escalations(self, action_id: str) -> list[TenderSLAEscalationEvent]:
        """Return ordered escalation events for one action."""

        connection = self._database.connect()
        try:
            rows = connection.execute(
                """
                SELECT event_json
                FROM tender_action_sla_escalations
                WHERE action_id = ?
                ORDER BY created_at ASC, new_level ASC, event_id ASC
                """,
                (action_id,),
            ).fetchall()
        finally:
            connection.close()
        return [_escalation_from_row(row) for row in rows]

def _sla_params(record: TenderActionSLA) -> tuple[Any, ...]:
    return (
        record.action_id,
        record.tender_reference,
        record.priority.value,
        record.action_type.value,
        record.sla_policy_id,
        record.created_at,
        record.due_at,
        record.status.value,
        record.breached_at,
        record.completed_at,
        record.remaining_seconds,
        record.elapsed_seconds,
        record.escalation_level,
        json.dumps(tender_action_sla_to_dict(record), sort_keys=True),
    )


def _insert_escalation(
    connection: Any,
    event: TenderSLAEscalationEvent,
) -> None:
    connection.execute(
        """
        INSERT INTO tender_action_sla_escalations (
            event_id,
            action_id,
            tender_reference,
            previous_level,
            new_level,
            reason,
            created_at,
            performed_by,
            event_json
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            event.event_id,
            event.action_id,
            event.tender_reference,
            event.previous_level,
            event.new_level,
            event.reason,
            event.created_at,
            event.performed_by,
            json.dumps(tender_action_escalation_to_dict(event), sort_keys=True),
        ),
    )


def _sla_from_row(row: Any) -> TenderActionSLA:
    data = json.loads(row["record_json"])
    return TenderActionSLA(
        action_id=data["action_id"],
        tender_reference=data["tender_reference"],
        priority=TenderActionPriority(data["priority"]),
        action_type=TenderActionType(data["action_type"]),
        sla_policy_id=data["sla_policy_id"],
        created_at=data["created_at"],
        due_at=data["due_at"],
        status=TenderSLAStatus(data["status"]),
        breached_at=data.get("breached_at"),
        completed_at=data.get("completed_at"),
        remaining_seconds=int(data["remaining_seconds"]),
        elapsed_seconds=int(data["elapsed_seconds"]),
        escalation_level=int(data["escalation_level"]),
    )


def _escalation_from_row(row: Any) -> TenderSLAEscalationEvent:
    data = json.loads(row["event_json"])
    return TenderSLAEscalationEvent(
        event_id=data["event_id"],
        action_id=data["action_id"],
        tender_reference=data["tender_reference"],
        previous_level=int(data["previous_level"]),
        new_level=int(data["new_level"]),
        reason=data["reason"],
        created_at=data["created_at"],
        performed_by=data.get("performed_by"),
    )


def _filters(
    *,
    tender_reference: str | None = None,
    priority: TenderActionPriority | None = None,
    status: TenderSLAStatus | None = None,
    overdue_only: bool = False,
    warning_only: bool = False,
    assigned_to: str | None = None,
    assigned_role: str | None = None,
) -> tuple[str, tuple[Any, ...]]:
    clauses: list[str] = []
    params: list[Any] = []
    if tender_reference is not None:
        clauses.append("sla.tender_reference = ?")
        params.append(tender_reference)
    if priority is not None:
        clauses.append("sla.priority = ?")
        params.append(priority.value)
    if status is not None:
        clauses.append("sla.status = ?")
        params.append(status.value)
    if overdue_only:
        clauses.append("sla.status = ?")
        params.append(TenderSLAStatus.BREACHED.value)
    if warning_only:
        clauses.append("sla.status = ?")
        params.append(TenderSLAStatus.WARNING.value)
    if assigned_to is not None:
        clauses.append("action.assigned_to = ?")
        params.append(assigned_to)
    if assigned_role is not None:
        clauses.append("action.assigned_role = ?")
        params.append(assigned_role)
    if not clauses:
        return "", ()
    return " WHERE " + " AND ".join(clauses), tuple(params)
