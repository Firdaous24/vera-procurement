"""SQLite repository for backend procurement sessions."""

from __future__ import annotations

import json
import sqlite3
from typing import Any

from src.persistence.database import EVADatabase
from src.procurement.models import (
    ProcurementAuditEvent,
    ProcurementSession,
    ProcurementSessionStatus,
)


class SQLiteProcurementSessionRepository:
    """Persist procurement sessions and immutable audit events."""

    def __init__(self, database: EVADatabase) -> None:
        self.database = database

    def save_session(self, session: ProcurementSession) -> None:
        connection = self.database.connect()
        try:
            connection.execute(
                """
                INSERT INTO procurement_sessions (
                    session_id,
                    user_id,
                    tender_reference,
                    status,
                    revision_number,
                    readiness,
                    generation_allowed,
                    created_at,
                    updated_at,
                    session_json
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(session_id) DO UPDATE SET
                    user_id = excluded.user_id,
                    tender_reference = excluded.tender_reference,
                    status = excluded.status,
                    revision_number = excluded.revision_number,
                    readiness = excluded.readiness,
                    generation_allowed = excluded.generation_allowed,
                    updated_at = excluded.updated_at,
                    session_json = excluded.session_json
                """,
                (
                    session.session_id,
                    session.user_id,
                    session.tender_reference,
                    session.status.value,
                    session.revision_number,
                    session.readiness,
                    1 if session.generation_allowed else 0,
                    session.created_at,
                    session.updated_at,
                    session.model_dump_json(),
                ),
            )
            connection.commit()
        finally:
            connection.close()

    def update_session(self, session: ProcurementSession, expected_revision: int) -> bool:
        """Save a session only if nobody changed it since `expected_revision`."""

        connection = self.database.connect()
        try:
            cursor = connection.execute(
                """
                UPDATE procurement_sessions SET
                    status = ?,
                    revision_number = ?,
                    readiness = ?,
                    generation_allowed = ?,
                    updated_at = ?,
                    session_json = ?
                WHERE session_id = ? AND revision_number = ?
                """,
                (
                    session.status.value,
                    session.revision_number,
                    session.readiness,
                    1 if session.generation_allowed else 0,
                    session.updated_at,
                    session.model_dump_json(),
                    session.session_id,
                    expected_revision,
                ),
            )
            connection.commit()
            return cursor.rowcount == 1
        finally:
            connection.close()

    def assign_reference(self, session_id: str, year: int, now: str) -> str:
        """Reserve and return the next free AO-<year>-<number> reference."""

        prefix = f"AO-{year}-"
        connection = self.database.connect()
        try:
            # Take the write lock first, so two sessions never read the same number.
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute(
                """
                SELECT COALESCE(MAX(CAST(substr(tender_reference, ?) AS INTEGER)), 0) AS last
                FROM tender_references
                WHERE tender_reference LIKE ?
                """,
                (len(prefix) + 1, f"{prefix}%"),
            ).fetchone()
            number = int(row["last"]) + 1
            while _reference_used(connection, f"{prefix}{number:03d}"):
                number += 1
            reference = f"{prefix}{number:03d}"
            connection.execute(
                "INSERT INTO tender_references VALUES (?, ?, ?)", (reference, session_id, now)
            )
            connection.commit()
            return reference
        finally:
            connection.close()

    def claim_reference(self, reference: str, session_id: str | None, now: str) -> bool:
        """Reserve a chosen reference. False if it belongs to another tender."""

        connection = self.database.connect()
        try:
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute(
                "SELECT session_id FROM tender_references WHERE tender_reference = ?",
                (reference,),
            ).fetchone()
            if row is not None:
                return session_id is not None and row["session_id"] == session_id
            if _reference_used(connection, reference):
                return False
            connection.execute(
                "INSERT INTO tender_references VALUES (?, ?, ?)", (reference, session_id, now)
            )
            connection.commit()
            return True
        finally:
            connection.close()

    def list_drafts(self, user_id: str, limit: int) -> list[ProcurementSession]:
        """Return a user's latest answered sessions.

        Sessions created before references became unique all share one
        placeholder and hold no written answer, so they are left out.
        """

        connection = self.database.connect()
        try:
            rows = connection.execute(
                """
                SELECT session_json
                FROM procurement_sessions
                WHERE user_id = ?
                  AND tender_reference NOT LIKE 'RFP-____-DRAFT'
                  AND json_extract(session_json, '$.answered_questions') != '{}'
                ORDER BY updated_at DESC, session_id ASC
                LIMIT ?
                """,
                (user_id, limit),
            ).fetchall()
        finally:
            connection.close()
        return [ProcurementSession.model_validate_json(row["session_json"]) for row in rows]

    def get_session(self, session_id: str) -> ProcurementSession | None:
        connection = self.database.connect()
        try:
            row = connection.execute(
                """
                SELECT session_json
                FROM procurement_sessions
                WHERE session_id = ?
                """,
                (session_id,),
            ).fetchone()
        finally:
            connection.close()
        if row is None:
            return None
        return ProcurementSession.model_validate_json(row["session_json"])

    def list_sessions(
        self,
        *,
        user_id: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> list[ProcurementSession]:
        clauses: list[str] = []
        params: list[Any] = []
        if user_id:
            clauses.append("user_id = ?")
            params.append(user_id)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        params.extend([limit, offset])
        connection = self.database.connect()
        try:
            rows = connection.execute(
                f"""
                SELECT session_json
                FROM procurement_sessions
                {where}
                ORDER BY updated_at DESC, session_id ASC
                LIMIT ? OFFSET ?
                """,
                params,
            ).fetchall()
        finally:
            connection.close()
        return [ProcurementSession.model_validate_json(row["session_json"]) for row in rows]

    def count_sessions(self, *, user_id: str | None = None) -> int:
        connection = self.database.connect()
        try:
            if user_id:
                row = connection.execute(
                    "SELECT COUNT(*) AS count FROM procurement_sessions WHERE user_id = ?",
                    (user_id,),
                ).fetchone()
            else:
                row = connection.execute(
                    "SELECT COUNT(*) AS count FROM procurement_sessions",
                ).fetchone()
        finally:
            connection.close()
        return int(row["count"])

    def save_event(self, event: ProcurementAuditEvent) -> None:
        connection = self.database.connect()
        try:
            connection.execute(
                """
                INSERT OR IGNORE INTO procurement_session_events (
                    event_id,
                    session_id,
                    event_type,
                    actor,
                    timestamp,
                    revision,
                    summary,
                    metadata_json,
                    sequence
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    event.event_id,
                    event.session_id,
                    event.event_type,
                    event.actor,
                    event.timestamp,
                    event.revision,
                    event.summary,
                    json.dumps(event.metadata),
                    event.sequence,
                ),
            )
            connection.commit()
        finally:
            connection.close()

    def get_events(self, session_id: str) -> list[ProcurementAuditEvent]:
        connection = self.database.connect()
        try:
            rows = connection.execute(
                """
                SELECT *
                FROM procurement_session_events
                WHERE session_id = ?
                ORDER BY sequence ASC, timestamp ASC, event_id ASC
                """,
                (session_id,),
            ).fetchall()
        finally:
            connection.close()
        return [self._event_from_row(row) for row in rows]

    def next_sequence(self, session_id: str) -> int:
        connection = self.database.connect()
        try:
            row = connection.execute(
                """
                SELECT COALESCE(MAX(sequence), 0) + 1 AS sequence
                FROM procurement_session_events
                WHERE session_id = ?
                """,
                (session_id,),
            ).fetchone()
        finally:
            connection.close()
        return int(row["sequence"])

    def get_idempotency_result(self, key: str) -> tuple[str, dict[str, Any]] | None:
        """Return the stored request hash and response for a key."""

        connection = self.database.connect()
        try:
            row = connection.execute(
                """
                SELECT request_hash, response_json
                FROM procurement_session_idempotency
                WHERE idempotency_key = ?
                """,
                (key,),
            ).fetchone()
        finally:
            connection.close()
        if row is None:
            return None
        return row["request_hash"], json.loads(row["response_json"])

    def save_idempotency_result(
        self,
        *,
        key: str,
        session_id: str,
        action_type: str,
        request_hash: str,
        response: dict[str, Any],
        created_at: str,
    ) -> None:
        connection = self.database.connect()
        try:
            connection.execute(
                """
                INSERT OR IGNORE INTO procurement_session_idempotency (
                    idempotency_key,
                    session_id,
                    action_type,
                    request_hash,
                    response_json,
                    created_at
                )
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    key,
                    session_id,
                    action_type,
                    request_hash,
                    json.dumps(response),
                    created_at,
                ),
            )
            connection.commit()
        finally:
            connection.close()

    def list_sessions_by_status(
        self,
        status: ProcurementSessionStatus,
        *,
        limit: int = 50,
        offset: int = 0,
    ) -> list[ProcurementSession]:
        connection = self.database.connect()
        try:
            rows = connection.execute(
                """
                SELECT session_json
                FROM procurement_sessions
                WHERE status = ?
                ORDER BY updated_at DESC, session_id ASC
                LIMIT ? OFFSET ?
                """,
                (status.value, limit, offset),
            ).fetchall()
        finally:
            connection.close()
        return [ProcurementSession.model_validate_json(row["session_json"]) for row in rows]

    def _event_from_row(self, row: Any) -> ProcurementAuditEvent:
        return ProcurementAuditEvent(
            event_id=row["event_id"],
            session_id=row["session_id"],
            event_type=row["event_type"],
            actor=row["actor"],
            timestamp=row["timestamp"],
            revision=int(row["revision"]),
            summary=row["summary"],
            metadata=json.loads(row["metadata_json"]),
            sequence=int(row["sequence"]),
        )


def _reference_used(connection: sqlite3.Connection, reference: str) -> bool:
    """Tell whether a tender or an interview already carries a reference."""

    return (
        connection.execute(
            """
            SELECT 1 FROM tender_references WHERE tender_reference = :reference
            UNION ALL
            SELECT 1 FROM procurement_sessions WHERE lower(tender_reference) = lower(:reference)
            UNION ALL
            SELECT 1 FROM supplier_pipeline_runs WHERE lower(tender_reference) = lower(:reference)
            LIMIT 1
            """,
            {"reference": reference},
        ).fetchone()
        is not None
    )
