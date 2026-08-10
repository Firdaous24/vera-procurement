"""SQLite repository for deterministic Gmail award recommendations."""

from __future__ import annotations

import json
from dataclasses import replace
from datetime import UTC, datetime
from typing import Any

from src.integrations.gmail import (
    GmailAwardRecommendation,
    gmail_award_recommendation_to_dict,
)
from src.persistence.database import EVADatabase


class SQLiteGmailAwardRecommendationRepository:
    """Persist deterministic Gmail award recommendations."""

    def __init__(self, database: EVADatabase) -> None:
        self.database = database

    def save_recommendation(
        self,
        recommendation: GmailAwardRecommendation,
    ) -> GmailAwardRecommendation:
        """Insert or update one deterministic recommendation."""

        now = datetime.now(UTC).isoformat()
        with self.database.connect() as connection:
            existing = connection.execute(
                """
                SELECT created_at
                FROM gmail_award_recommendations
                WHERE recommendation_id = ?
                """,
                (recommendation.recommendation_id,),
            ).fetchone()
            created_at = existing["created_at"] if existing else recommendation.created_at
            canonical = replace(
                recommendation,
                requires_human_validation=True,
                created_at=created_at,
                updated_at=now,
            )
            payload = gmail_award_recommendation_to_dict(canonical)
            connection.execute(
                """
                INSERT INTO gmail_award_recommendations (
                    recommendation_id,
                    comparison_id,
                    tender_reference,
                    recommended_evaluation_id,
                    recommendation_status,
                    recommendation_json,
                    created_at,
                    updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(recommendation_id) DO UPDATE SET
                    comparison_id = excluded.comparison_id,
                    tender_reference = excluded.tender_reference,
                    recommended_evaluation_id = excluded.recommended_evaluation_id,
                    recommendation_status = excluded.recommendation_status,
                    recommendation_json = excluded.recommendation_json,
                    updated_at = excluded.updated_at
                """,
                (
                    canonical.recommendation_id,
                    canonical.comparison_id,
                    canonical.tender_reference,
                    canonical.recommended_evaluation_id,
                    canonical.recommendation_status,
                    json.dumps(payload, sort_keys=True),
                    canonical.created_at,
                    canonical.updated_at,
                ),
            )
        persisted = self.get_recommendation(recommendation.recommendation_id)
        if persisted is None:
            raise RuntimeError("Persisted Gmail award recommendation could not be reloaded.")
        return persisted

    def get_recommendation(self, recommendation_id: str) -> GmailAwardRecommendation | None:
        """Return one persisted recommendation by ID."""

        with self.database.connect() as connection:
            row = connection.execute(
                """
                SELECT recommendation_json
                FROM gmail_award_recommendations
                WHERE recommendation_id = ?
                """,
                (recommendation_id,),
            ).fetchone()
        return _row_to_recommendation(row)

    def get_by_comparison_id(self, comparison_id: str) -> GmailAwardRecommendation | None:
        """Return the latest persisted recommendation for one comparison."""

        with self.database.connect() as connection:
            row = connection.execute(
                """
                SELECT recommendation_json
                FROM gmail_award_recommendations
                WHERE comparison_id = ?
                ORDER BY updated_at DESC, recommendation_id DESC
                LIMIT 1
                """,
                (comparison_id,),
            ).fetchone()
        return _row_to_recommendation(row)

    def list_recommendations(
        self,
        *,
        limit: int = 50,
        offset: int = 0,
        tender_reference: str | None = None,
        comparison_id: str | None = None,
        recommendation_status: str | None = None,
    ) -> list[GmailAwardRecommendation]:
        """List persisted recommendations with optional filters."""

        where, params = _filters(
            tender_reference=tender_reference,
            comparison_id=comparison_id,
            recommendation_status=recommendation_status,
        )
        with self.database.connect() as connection:
            rows = connection.execute(
                f"""
                SELECT recommendation_json
                FROM gmail_award_recommendations
                {where}
                ORDER BY updated_at DESC, recommendation_id DESC
                LIMIT ? OFFSET ?
                """,
                (*params, limit, offset),
            ).fetchall()
        return [
            recommendation
            for recommendation in (_row_to_recommendation(row) for row in rows)
            if recommendation is not None
        ]

    def count_recommendations(
        self,
        *,
        tender_reference: str | None = None,
        comparison_id: str | None = None,
        recommendation_status: str | None = None,
    ) -> int:
        """Count persisted recommendations with optional filters."""

        where, params = _filters(
            tender_reference=tender_reference,
            comparison_id=comparison_id,
            recommendation_status=recommendation_status,
        )
        with self.database.connect() as connection:
            row = connection.execute(
                f"SELECT COUNT(*) AS count FROM gmail_award_recommendations {where}",
                tuple(params),
            ).fetchone()
        return int(row["count"])


def _filters(
    *,
    tender_reference: str | None,
    comparison_id: str | None,
    recommendation_status: str | None,
) -> tuple[str, list[Any]]:
    clauses: list[str] = []
    params: list[Any] = []
    if tender_reference:
        clauses.append("tender_reference = ?")
        params.append(tender_reference)
    if comparison_id:
        clauses.append("comparison_id = ?")
        params.append(comparison_id)
    if recommendation_status:
        clauses.append("recommendation_status = ?")
        params.append(recommendation_status)
    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    return where, params


def _row_to_recommendation(row: Any) -> GmailAwardRecommendation | None:
    if row is None:
        return None
    data = json.loads(row["recommendation_json"])
    return GmailAwardRecommendation(
        recommendation_id=data["recommendation_id"],
        comparison_id=data["comparison_id"],
        tender_reference=data["tender_reference"],
        recommended_supplier=data["recommended_supplier"],
        recommended_evaluation_id=data["recommended_evaluation_id"],
        recommendation_status=data["recommendation_status"],
        recommendation_summary=data["recommendation_summary"],
        recommendation_reasons=list(data["recommendation_reasons"]),
        recommendation_warnings=list(data["recommendation_warnings"]),
        blocked_reasons=list(data["blocked_reasons"]),
        requires_human_validation=True,
        created_at=data["created_at"],
        updated_at=data["updated_at"],
    )
