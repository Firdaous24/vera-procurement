"""SQLite repository for procurement learning objects."""

from __future__ import annotations

import json
from typing import Any

from src.ai_brain.models import ProcurementLearningObject
from src.persistence.database import EVADatabase


class SQLiteProcurementLearningRepository:
    """Persist structured learning objects outside the Knowledge Base files."""

    def __init__(self, database: EVADatabase) -> None:
        self.database = database

    def save(self, learning: ProcurementLearningObject) -> None:
        connection = self.database.connect()
        try:
            connection.execute(
                """
                INSERT INTO procurement_learning_objects (
                    learning_id,
                    session_id,
                    tender_reference,
                    learning_type,
                    title,
                    summary,
                    metadata_json,
                    status,
                    confidence,
                    source_session_id,
                    approved_by,
                    approved_at,
                    rejection_reason,
                    version,
                    quality_score,
                    allowed_for_retrieval,
                    created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(learning_id) DO UPDATE SET
                    session_id = excluded.session_id,
                    tender_reference = excluded.tender_reference,
                    learning_type = excluded.learning_type,
                    title = excluded.title,
                    summary = excluded.summary,
                    metadata_json = excluded.metadata_json,
                    status = excluded.status,
                    confidence = excluded.confidence,
                    source_session_id = excluded.source_session_id,
                    approved_by = excluded.approved_by,
                    approved_at = excluded.approved_at,
                    rejection_reason = excluded.rejection_reason,
                    version = excluded.version,
                    quality_score = excluded.quality_score,
                    allowed_for_retrieval = excluded.allowed_for_retrieval
                """,
                (
                    learning.learning_id,
                    learning.session_id,
                    learning.tender_reference,
                    learning.learning_type,
                    learning.title,
                    learning.summary,
                    json.dumps(learning.metadata),
                    learning.status,
                    learning.confidence,
                    learning.source_session_id,
                    learning.approved_by,
                    learning.approved_at,
                    learning.rejection_reason,
                    learning.version,
                    learning.quality_score,
                    1 if learning.allowed_for_retrieval else 0,
                    learning.created_at,
                ),
            )
            connection.commit()
        finally:
            connection.close()

    def list(self, *, session_id: str | None = None) -> list[ProcurementLearningObject]:
        params: list[Any] = []
        where = ""
        if session_id:
            where = "WHERE session_id = ?"
            params.append(session_id)
        connection = self.database.connect()
        try:
            rows = connection.execute(
                f"""
                SELECT *
                FROM procurement_learning_objects
                {where}
                ORDER BY created_at DESC, learning_id ASC
                """,
                params,
            ).fetchall()
        finally:
            connection.close()
        return [self._from_row(row) for row in rows]

    def count(self) -> int:
        connection = self.database.connect()
        try:
            row = connection.execute(
                "SELECT COUNT(*) AS count FROM procurement_learning_objects"
            ).fetchone()
        finally:
            connection.close()
        return int(row["count"])

    def get(self, learning_id: str) -> ProcurementLearningObject | None:
        connection = self.database.connect()
        try:
            row = connection.execute(
                """
                SELECT *
                FROM procurement_learning_objects
                WHERE learning_id = ?
                """,
                (learning_id,),
            ).fetchone()
        finally:
            connection.close()
        return self._from_row(row) if row else None

    def update_governance(
        self,
        learning_id: str,
        *,
        status: str,
        approved_by: str | None = None,
        approved_at: str | None = None,
        rejection_reason: str | None = None,
        allowed_for_retrieval: bool = False,
    ) -> ProcurementLearningObject | None:
        learning = self.get(learning_id)
        if learning is None:
            return None
        updated = learning.model_copy(
            update={
                "status": status,
                "approved_by": approved_by,
                "approved_at": approved_at,
                "rejection_reason": rejection_reason,
                "allowed_for_retrieval": allowed_for_retrieval,
            }
        )
        self.save(updated)
        return updated

    def _from_row(self, row: Any) -> ProcurementLearningObject:
        return ProcurementLearningObject(
            learning_id=row["learning_id"],
            session_id=row["session_id"],
            tender_reference=row["tender_reference"],
            learning_type=row["learning_type"],
            title=row["title"],
            summary=row["summary"],
            metadata=json.loads(row["metadata_json"]),
            status=row["status"] or "pending_review",
            confidence=float(row["confidence"] or 0.75),
            source_session_id=row["source_session_id"],
            approved_by=row["approved_by"],
            approved_at=row["approved_at"],
            rejection_reason=row["rejection_reason"],
            version=int(row["version"] or 1),
            quality_score=row["quality_score"],
            allowed_for_retrieval=bool(row["allowed_for_retrieval"]),
            created_at=row["created_at"],
        )
