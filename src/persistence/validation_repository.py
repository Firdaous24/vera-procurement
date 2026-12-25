"""SQLite repository for human validation records."""

from __future__ import annotations

import json
from dataclasses import asdict
from typing import Any

from src.validation.models import (
    SPECIFICATION_VALIDATION,
    ValidationDecision,
    ValidationRecord,
    ValidationRequest,
    ValidationStatus,
)

from .database import EVADatabase


class SQLiteValidationRepository:
    """Persist validation records in SQLite."""

    def __init__(self, database: EVADatabase) -> None:
        self._database = database

    def save(self, record: ValidationRecord) -> None:
        """Insert or update a validation record."""

        connection = self._database.connect()
        try:
            write_validation_record(connection, record)
            connection.commit()
        finally:
            connection.close()

    def decide(self, record: ValidationRecord) -> bool:
        """Store the decision of a pending record. False when it already has one.

        The specification version submitted with the request changes in the same
        transaction, so the version and its request never disagree.
        """

        decision = record.decision
        connection = self._database.connect()
        try:
            connection.execute("BEGIN IMMEDIATE")
            pending = connection.execute(
                "SELECT 1 FROM validation_records WHERE validation_id = ? AND status = 'pending'",
                (record.validation_id,),
            ).fetchone()
            if pending is None or decision is None:
                return False
            write_validation_record(connection, record)
            if record.request.validation_type == SPECIFICATION_VALIDATION:
                approved = record.status is ValidationStatus.APPROVED
                changed = connection.execute(
                    """
                    UPDATE ai_specification_runs
                    SET status = ?, approved_by_user_id = ?, approved_by_name = ?,
                        approved_at = ?
                    WHERE generation_id = ? AND validation_id = ? AND status = 'submitted'
                    """,
                    (
                        record.status.value,
                        decision.decided_by_user_id if approved else None,
                        (decision.decided_by_name or decision.decided_by) if approved else None,
                        decision.decided_at if approved else None,
                        record.request.target_id,
                        record.validation_id,
                    ),
                )
                if changed.rowcount != 1:
                    return False
            connection.commit()
            return True
        finally:
            connection.close()

    def list_page(
        self, group: str, *, limit: int, offset: int
    ) -> tuple[list[ValidationRecord], int]:
        """Return a page and the exact total of the pending or decided requests.

        The oldest pending request and the latest decision come first.
        """

        # An approved supplier choice still needs its award to be recorded.
        pending = """
            (v.status = 'pending' OR (
                v.status = 'approved'
                AND (json_extract(v.request_json, '$.metadata.pipeline_run_id') IS NOT NULL
                     OR json_extract(v.request_json, '$.metadata.workflow_id') IS NOT NULL
                     OR json_extract(v.request_json, '$.validation_type') = 'supplier_choice')
                AND NOT EXISTS (
                    SELECT 1 FROM award_decisions a WHERE a.validation_id = v.validation_id
                )
            ))
        """
        where, order = (
            (pending, "v.created_at ASC")
            if group == "pending"
            else (f"NOT {pending}", "v.updated_at DESC")
        )
        connection = self._database.connect()
        try:
            total = connection.execute(
                f"SELECT COUNT(*) AS total FROM validation_records v WHERE {where}"
            ).fetchone()["total"]
            rows = connection.execute(
                f"""
                SELECT v.* FROM validation_records v WHERE {where}
                ORDER BY {order}, v.validation_id LIMIT ? OFFSET ?
                """,
                (limit, offset),
            ).fetchall()
        finally:
            connection.close()
        return [_record_from_row(row) for row in rows], int(total)

    def get(self, validation_id: str) -> ValidationRecord | None:
        """Return a validation record by ID, if present."""

        connection = self._database.connect()
        try:
            row = connection.execute(
                """
                SELECT validation_id, status, request_json, decision_json,
                       created_at, updated_at
                FROM validation_records
                WHERE validation_id = ?
                """,
                (validation_id,),
            ).fetchone()
        finally:
            connection.close()
        if row is None:
            return None
        return _record_from_row(row)


def write_validation_record(connection: Any, record: ValidationRecord) -> None:
    """Insert or update a record inside the caller's transaction."""

    connection.execute(
        """
        INSERT INTO validation_records (
            validation_id,
            status,
            request_json,
            decision_json,
            created_at,
            updated_at
        )
        VALUES (?, ?, ?, ?, ?, ?)
        ON CONFLICT(validation_id) DO UPDATE SET
            status = excluded.status,
            request_json = excluded.request_json,
            decision_json = excluded.decision_json,
            updated_at = excluded.updated_at
        """,
        (
            record.validation_id,
            record.status.value,
            json.dumps(_request_to_dict(record.request), sort_keys=True),
            (
                json.dumps(_decision_to_dict(record.decision), sort_keys=True)
                if record.decision is not None
                else None
            ),
            record.created_at,
            record.updated_at,
        ),
    )


def _request_to_dict(request: ValidationRequest) -> dict[str, Any]:
    return asdict(request)


def _decision_to_dict(decision: ValidationDecision) -> dict[str, Any]:
    data = asdict(decision)
    data["status"] = decision.status.value
    return data


def _record_from_row(row: Any) -> ValidationRecord:
    request_data = json.loads(row["request_json"])
    decision_data = json.loads(row["decision_json"]) if row["decision_json"] else None
    return ValidationRecord(
        validation_id=row["validation_id"],
        request=ValidationRequest(
            target_id=request_data["target_id"],
            validation_type=request_data["validation_type"],
            requested_by=request_data.get("requested_by"),
            summary=request_data.get("summary", ""),
            eva_response=request_data.get("eva_response"),
            metadata=request_data.get("metadata", {}),
        ),
        status=ValidationStatus(row["status"]),
        created_at=row["created_at"],
        updated_at=row["updated_at"],
        decision=(
            ValidationDecision(
                status=ValidationStatus(decision_data["status"]),
                decided_by=decision_data["decided_by"],
                comments=decision_data.get("comments", ""),
                changes_requested=decision_data.get("changes_requested", []),
                metadata=decision_data.get("metadata", {}),
                decided_by_user_id=decision_data.get("decided_by_user_id"),
                decided_by_name=decision_data.get("decided_by_name"),
                decided_at=decision_data.get("decided_at"),
            )
            if decision_data is not None
            else None
        ),
    )
