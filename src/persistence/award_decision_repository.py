"""SQLite repository for supplier award decision records."""

from __future__ import annotations

import json
from typing import Any

from src.decision.models import AwardDecisionRecord, AwardDecisionStatus
from src.decision.decision_service import award_decision_to_dict

from .database import EVADatabase


class SQLiteAwardDecisionRepository:
    """Persist final supplier award decisions in SQLite."""

    def __init__(self, database: EVADatabase) -> None:
        self._database = database

    def save(self, record: AwardDecisionRecord) -> None:
        """Insert an award decision record."""

        connection = self._database.connect()
        try:
            connection.execute(
                """
                INSERT INTO award_decisions (
                    decision_id,
                    validation_id,
                    pipeline_run_id,
                    decision_status,
                    tender_reference,
                    record_json,
                    created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    record.decision_id,
                    record.validation_id,
                    record.pipeline_run_id,
                    record.decision_status.value,
                    record.tender_reference,
                    json.dumps(award_decision_to_dict(record), sort_keys=True),
                    record.created_at,
                ),
            )
            connection.commit()
        finally:
            connection.close()

    def get(self, decision_id: str) -> AwardDecisionRecord | None:
        """Return an award decision by ID, if present."""

        connection = self._database.connect()
        try:
            row = connection.execute(
                """
                SELECT record_json
                FROM award_decisions
                WHERE decision_id = ?
                """,
                (decision_id,),
            ).fetchone()
        finally:
            connection.close()
        return _record_from_row(row) if row is not None else None

    def get_by_pipeline_run_id(
        self,
        pipeline_run_id: str,
    ) -> AwardDecisionRecord | None:
        """Return an award decision by supplier pipeline run ID, if present."""

        connection = self._database.connect()
        try:
            row = connection.execute(
                """
                SELECT record_json
                FROM award_decisions
                WHERE pipeline_run_id = ?
                """,
                (pipeline_run_id,),
            ).fetchone()
        finally:
            connection.close()
        return _record_from_row(row) if row is not None else None

    def get_by_validation_id(self, validation_id: str) -> AwardDecisionRecord | None:
        """Return an award decision by validation ID, if present."""

        connection = self._database.connect()
        try:
            row = connection.execute(
                """
                SELECT record_json
                FROM award_decisions
                WHERE validation_id = ?
                """,
                (validation_id,),
            ).fetchone()
        finally:
            connection.close()
        return _record_from_row(row) if row is not None else None

    def list(self) -> list[AwardDecisionRecord]:
        """Return all stored award decision records."""

        connection = self._database.connect()
        try:
            rows = connection.execute(
                """
                SELECT record_json
                FROM award_decisions
                ORDER BY created_at, decision_id
                """
            ).fetchall()
        finally:
            connection.close()
        return [_record_from_row(row) for row in rows]

    def list_by_tender_reference(
        self,
        tender_reference: str,
    ) -> list[AwardDecisionRecord]:
        """Return award decisions linked to a tender reference."""

        connection = self._database.connect()
        try:
            rows = connection.execute(
                """
                SELECT record_json
                FROM award_decisions
                WHERE tender_reference = ?
                ORDER BY created_at, decision_id
                """,
                (tender_reference,),
            ).fetchall()
        finally:
            connection.close()
        return [_record_from_row(row) for row in rows]

    def get_latest_by_tender_reference(
        self,
        tender_reference: str,
    ) -> AwardDecisionRecord | None:
        """Return the latest award decision linked to a tender reference."""

        connection = self._database.connect()
        try:
            row = connection.execute(
                """
                SELECT record_json
                FROM award_decisions
                WHERE tender_reference = ?
                ORDER BY created_at DESC, decision_id DESC
                LIMIT 1
                """,
                (tender_reference,),
            ).fetchone()
        finally:
            connection.close()
        return _record_from_row(row) if row is not None else None


def _record_from_row(row: Any) -> AwardDecisionRecord:
    data = json.loads(row["record_json"])
    return AwardDecisionRecord(
        decision_id=data["decision_id"],
        validation_id=data["validation_id"],
        selected_supplier_name=data.get("selected_supplier_name"),
        selected_supplier_email=data.get("selected_supplier_email"),
        tender_reference=data.get("tender_reference"),
        decision_status=AwardDecisionStatus(data["decision_status"]),
        decided_by=data["decided_by"],
        comments=data.get("comments", ""),
        created_at=data["created_at"],
        validation_snapshot=data.get("validation_snapshot", {}),
        recommendation_snapshot=data.get("recommendation_snapshot"),
        pipeline_run_id=data.get("pipeline_run_id"),
        metadata=data.get("metadata", {}),
    )
