"""Bulk read of what surrounds a tender: interview, document, offers received."""

from __future__ import annotations

import json
from collections.abc import Iterable
from dataclasses import replace
from typing import Any

from src.tender.facts import TenderDocument, TenderFacts

from .database import EVADatabase


class SQLiteTenderFactsRepository:
    """Gather facts with one query per table, whatever the number of tenders."""

    def __init__(self, database: EVADatabase) -> None:
        self._database = database

    def load(self, tender_reference: str | None = None) -> dict[str, TenderFacts]:
        """Return the facts of one tender, or of every tender, by reference."""

        facts: dict[str, TenderFacts] = {}

        def update(reference: str, **values: Any) -> None:
            facts[reference] = replace(
                facts.get(reference) or TenderFacts(tender_reference=reference), **values
            )

        connection = self._database.connect()
        try:

            def rows(sql: str, column: str = "tender_reference") -> Iterable[Any]:
                """Run a query whose {only} marker limits it to the wanted tender."""

                if tender_reference is None:
                    return connection.execute(sql.format(only=f"{column} IS NOT NULL"))
                return connection.execute(sql.format(only=f"{column} = ?"), (tender_reference,))

            for row in rows(_SAVED_TENDERS, "run.tender_reference"):
                payload = json.loads(row["payload_json"])
                update(
                    row["tender_reference"],
                    title=payload.get("title") or None,
                    owner_user_id=payload.get("requested_by_user_id"),
                    owner_name=row["display_name"] or payload.get("requested_by"),
                    saved_as_tender=True,
                )
            for row in rows(_INTERVIEWS, "session.tender_reference"):
                known = facts.get(row["tender_reference"])
                update(
                    row["tender_reference"],
                    title=_first_line(row["title"]) or (known.title if known else None),
                    owner_user_id=row["user_id"],
                    owner_name=row["display_name"] or row["created_by"],
                    created_at=row["created_at"],
                    updated_at=max(
                        row["updated_at"], row["run_completed_at"] or "", row["submitted_at"] or ""
                    ),
                    document=TenderDocument(
                        session_id=row["session_id"],
                        status=row["run_status"] or "interview",
                        approved=bool(row["approved"]),
                        version_number=row["version_number"],
                        validation_id=row["validation_id"],
                    ),
                )
            for row in rows(_OFFERS):
                update(row["tender_reference"], offer_count=row["offers"])
            for row in rows(_EVALUATIONS):
                update(row["tender_reference"], evaluated_count=row["evaluations"])
            for row in rows(_RECOMMENDATIONS):
                update(row["tender_reference"], has_recommendation=True)
            for row in rows(_SUPPLIER_REQUESTS):
                update(row["tender_reference"], supplier_validation_id=row["validation_id"])
        finally:
            connection.close()
        return facts


    def done_since(self, user_id: str, since: str) -> list[dict[str, Any]]:
        """Return what a person requested, decided or awarded since a moment."""

        connection = self._database.connect()
        try:
            rows = connection.execute(_DONE, {"user_id": user_id, "since": since}).fetchall()
        finally:
            connection.close()
        return [dict(row) for row in rows]


def _first_line(text: str | None) -> str | None:
    lines = (text or "").strip().splitlines()
    return lines[0][:120] if lines else None


# Oldest first: the latest save of a tender wins.
_SAVED_TENDERS = """
    SELECT run.tender_reference, event.payload_json, users.display_name
    FROM supplier_pipeline_events AS event
    JOIN supplier_pipeline_runs AS run ON run.pipeline_run_id = event.pipeline_run_id
    LEFT JOIN users
      ON users.user_id = json_extract(event.payload_json, '$.requested_by_user_id')
    WHERE event.event_type = 'generated_tender_saved' AND {only}
    ORDER BY event.created_at, event.event_id
"""

# Sessions created before references became unique share a placeholder: left out.
_INTERVIEWS = """
    SELECT session.tender_reference, session.session_id, session.user_id,
           session.created_at, session.updated_at, users.display_name,
           json_extract(session.session_json, '$.created_by') AS created_by,
           json_extract(
               session.session_json, '$.answered_questions.project_overview_primary.value'
           ) AS title,
           run.status AS run_status, run.version_number, run.validation_id,
           run.submitted_at, run.completed_at AS run_completed_at,
           EXISTS (
               SELECT 1 FROM ai_specification_runs AS done
               WHERE done.session_id = session.session_id
                 AND (done.status = 'approved' OR done.approved_at IS NOT NULL)
           ) AS approved
    FROM procurement_sessions AS session
    LEFT JOIN users ON users.user_id = session.user_id
    LEFT JOIN ai_specification_runs AS run ON run.generation_id = (
        SELECT latest.generation_id FROM ai_specification_runs AS latest
        WHERE latest.session_id = session.session_id
        ORDER BY latest.version_number DESC, latest.created_at DESC
        LIMIT 1
    )
    WHERE session.tender_reference NOT LIKE 'RFP-____-DRAFT'
      AND json_extract(session.session_json, '$.answered_questions') != '{{}}'
      AND {only}
    ORDER BY session.updated_at, session.session_id
"""

_OFFERS = """
    SELECT tender_reference,
           count(DISTINCT coalesce(lower(supplier_email), response_id)) AS offers
    FROM gmail_supplier_responses WHERE {only} GROUP BY tender_reference
"""

_EVALUATIONS = """
    SELECT tender_reference, count(DISTINCT response_id) AS evaluations
    FROM gmail_supplier_evaluations WHERE {only} GROUP BY tender_reference
"""

_RECOMMENDATIONS = """
    SELECT DISTINCT tender_reference FROM gmail_award_recommendations WHERE {only}
"""

_DONE = """
    SELECT 'requested' AS kind, validation_id AS id, created_at AS at,
           json_extract(request_json, '$.summary') AS title,
           json_extract(request_json, '$.metadata.tender_reference') AS tender_reference
    FROM validation_records
    WHERE json_extract(request_json, '$.metadata.requested_by_user_id') = :user_id
      AND json_extract(request_json, '$.validation_type') = 'specification_approval'
      AND created_at >= :since
    UNION ALL
    SELECT 'decided', validation_id, updated_at,
           CASE json_extract(request_json, '$.validation_type')
               WHEN 'specification_approval' THEN json_extract(request_json, '$.summary')
           END,
           json_extract(request_json, '$.metadata.tender_reference')
    FROM validation_records
    WHERE json_extract(decision_json, '$.decided_by_user_id') = :user_id
      AND updated_at >= :since
    UNION ALL
    SELECT 'awarded', decision_id, created_at, NULL, tender_reference
    FROM award_decisions
    WHERE json_extract(record_json, '$.metadata.decided_by_user_id') = :user_id
      AND created_at >= :since
    ORDER BY at
"""

# Oldest first: the latest request about the offers wins.
_SUPPLIER_REQUESTS = """
    SELECT * FROM (
        SELECT coalesce(
                   json_extract(record.request_json, '$.metadata.tender_reference'),
                   recommendation.tender_reference
               ) AS tender_reference,
               record.validation_id, record.created_at
        FROM validation_records AS record
        LEFT JOIN gmail_award_recommendations AS recommendation
          ON recommendation.recommendation_id
             = json_extract(record.request_json, '$.metadata.recommendation_id')
        WHERE (
            json_extract(record.request_json, '$.metadata.workflow_id') IS NOT NULL
            AND json_extract(record.request_json, '$.validation_type') != 'specification_approval'
        ) OR json_extract(record.request_json, '$.metadata.pipeline_run_id') IS NOT NULL
          OR json_extract(record.request_json, '$.validation_type') = 'supplier_choice'
    ) WHERE {only}
    ORDER BY created_at, validation_id
"""
