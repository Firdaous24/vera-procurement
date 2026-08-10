"""SQLite repository for human validation records."""

from __future__ import annotations

import json
from dataclasses import asdict
from typing import Any

from src.validation.models import (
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
            connection.commit()
        finally:
            connection.close()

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
            )
            if decision_data is not None
            else None
        ),
    )
