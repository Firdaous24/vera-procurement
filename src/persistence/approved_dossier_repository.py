"""Read the interviews whose specification was approved, exactly as approved."""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

from .database import EVADatabase


@dataclass(frozen=True)
class ApprovedDossier:
    """The answers behind an approved specification."""

    session_id: str
    tender_reference: str
    approved_by_name: str | None
    approved_at: str | None
    answers: dict[str, dict[str, Any]]


class SQLiteApprovedDossierRepository:
    """Nothing is copied or indexed apart: an approval is found as soon as it is given."""

    def __init__(self, database: EVADatabase) -> None:
        self._database = database

    def list(self) -> list[ApprovedDossier]:
        connection = self._database.connect()
        try:
            rows = connection.execute(_APPROVED).fetchall()
        finally:
            connection.close()
        return [
            ApprovedDossier(
                session_id=row["session_id"],
                tender_reference=row["tender_reference"],
                approved_by_name=row["approved_by_name"],
                approved_at=row["approved_at"],
                answers=json.loads(row["answers"] or "{}"),
            )
            for row in rows
        ]


# Answers changed after the approval were read by nobody: such a dossier is left out.
_APPROVED = """
    SELECT session.session_id, session.tender_reference,
           run.approved_by_name, run.approved_at,
           json_extract(session.session_json, '$.answered_questions') AS answers
    FROM procurement_sessions AS session
    JOIN ai_specification_runs AS run ON run.generation_id = (
        SELECT latest.generation_id FROM ai_specification_runs AS latest
        WHERE latest.session_id = session.session_id AND latest.status = 'approved'
        ORDER BY latest.version_number DESC
        LIMIT 1
    )
    WHERE run.session_revision = session.revision_number
      AND session.tender_reference NOT LIKE 'RFP-____-DRAFT'
    ORDER BY run.approved_at DESC, session.session_id
"""
