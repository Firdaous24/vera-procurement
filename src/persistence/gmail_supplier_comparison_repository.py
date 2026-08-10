"""SQLite repository for deterministic Gmail supplier comparisons."""

from __future__ import annotations

import json
from dataclasses import replace
from datetime import UTC, datetime
from typing import Any

from src.integrations.gmail import (
    GmailRankedSupplier,
    GmailSupplierComparison,
    gmail_supplier_comparison_to_dict,
)
from src.persistence.database import EVADatabase


class SQLiteGmailSupplierComparisonRepository:
    """Persist deterministic Gmail supplier comparisons."""

    def __init__(self, database: EVADatabase) -> None:
        self.database = database

    def save_comparison(
        self,
        comparison: GmailSupplierComparison,
    ) -> GmailSupplierComparison:
        """Insert or update one deterministic comparison."""

        now = datetime.now(UTC).isoformat()
        with self.database.connect() as connection:
            existing = connection.execute(
                """
                SELECT created_at
                FROM gmail_supplier_comparisons
                WHERE comparison_id = ?
                """,
                (comparison.comparison_id,),
            ).fetchone()
            created_at = existing["created_at"] if existing else comparison.created_at
            canonical = replace(comparison, created_at=created_at, updated_at=now)
            payload = gmail_supplier_comparison_to_dict(canonical)
            connection.execute(
                """
                INSERT INTO gmail_supplier_comparisons (
                    comparison_id,
                    tender_reference,
                    evaluation_ids_json,
                    evaluation_source_hash,
                    winner_evaluation_id,
                    comparison_json,
                    created_at,
                    updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(comparison_id) DO UPDATE SET
                    tender_reference = excluded.tender_reference,
                    evaluation_ids_json = excluded.evaluation_ids_json,
                    evaluation_source_hash = excluded.evaluation_source_hash,
                    winner_evaluation_id = excluded.winner_evaluation_id,
                    comparison_json = excluded.comparison_json,
                    updated_at = excluded.updated_at
                """,
                (
                    canonical.comparison_id,
                    canonical.tender_reference,
                    json.dumps(canonical.evaluation_ids, sort_keys=True),
                    canonical.evaluation_source_hash,
                    canonical.winner.evaluation_id if canonical.winner else None,
                    json.dumps(payload, sort_keys=True),
                    canonical.created_at,
                    canonical.updated_at,
                ),
            )
            connection.execute(
                "DELETE FROM gmail_supplier_comparison_items WHERE comparison_id = ?",
                (canonical.comparison_id,),
            )
            for item in canonical.ranked_suppliers:
                connection.execute(
                    """
                    INSERT INTO gmail_supplier_comparison_items (
                        comparison_item_id,
                        comparison_id,
                        evaluation_id,
                        response_id,
                        rank,
                        supplier_email,
                        normalized_score,
                        mandatory_failure_count,
                        total_price,
                        currency
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        f"{canonical.comparison_id}:rank:{item.rank}:{item.evaluation_id}",
                        canonical.comparison_id,
                        item.evaluation_id,
                        item.response_id,
                        item.rank,
                        item.supplier_email,
                        item.normalized_score,
                        item.mandatory_failure_count,
                        item.total_price,
                        item.currency,
                    ),
                )
        persisted = self.get_comparison(comparison.comparison_id)
        if persisted is None:
            raise RuntimeError("Persisted Gmail supplier comparison could not be reloaded.")
        return persisted

    def get_comparison(self, comparison_id: str) -> GmailSupplierComparison | None:
        """Return one persisted comparison."""

        with self.database.connect() as connection:
            row = connection.execute(
                """
                SELECT comparison_json
                FROM gmail_supplier_comparisons
                WHERE comparison_id = ?
                """,
                (comparison_id,),
            ).fetchone()
        return _row_to_comparison(row)

    def list_comparisons(
        self,
        *,
        limit: int = 50,
        offset: int = 0,
        tender_reference: str | None = None,
    ) -> list[GmailSupplierComparison]:
        """List persisted comparisons."""

        clauses: list[str] = []
        params: list[Any] = []
        if tender_reference:
            clauses.append("tender_reference = ?")
            params.append(tender_reference)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        with self.database.connect() as connection:
            rows = connection.execute(
                f"""
                SELECT comparison_json
                FROM gmail_supplier_comparisons
                {where}
                ORDER BY updated_at DESC, comparison_id DESC
                LIMIT ? OFFSET ?
                """,
                (*params, limit, offset),
            ).fetchall()
        return [
            comparison
            for comparison in (_row_to_comparison(row) for row in rows)
            if comparison is not None
        ]

    def count_comparisons(self, *, tender_reference: str | None = None) -> int:
        """Count persisted comparisons."""

        clauses: list[str] = []
        params: list[Any] = []
        if tender_reference:
            clauses.append("tender_reference = ?")
            params.append(tender_reference)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        with self.database.connect() as connection:
            row = connection.execute(
                f"SELECT COUNT(*) AS count FROM gmail_supplier_comparisons {where}",
                tuple(params),
            ).fetchone()
        return int(row["count"])


def _row_to_comparison(row: Any) -> GmailSupplierComparison | None:
    if row is None:
        return None
    data = json.loads(row["comparison_json"])
    ranked = [_ranked_from_dict(item) for item in data["ranked_suppliers"]]
    winner_data = data.get("winner")
    return GmailSupplierComparison(
        comparison_id=data["comparison_id"],
        tender_reference=data["tender_reference"],
        evaluation_ids=list(data["evaluation_ids"]),
        evaluation_source_hash=data.get("evaluation_source_hash"),
        ranked_suppliers=ranked,
        winner=_ranked_from_dict(winner_data) if winner_data else None,
        ranking_reason=data["ranking_reason"],
        comparison_warnings=list(data["comparison_warnings"]),
        comparison_timestamp=data["comparison_timestamp"],
        created_at=data["created_at"],
        updated_at=data["updated_at"],
    )


def _ranked_from_dict(data: dict[str, Any]) -> GmailRankedSupplier:
    return GmailRankedSupplier(
        rank=data["rank"],
        evaluation_id=data["evaluation_id"],
        response_id=data["response_id"],
        supplier_name=data["supplier_name"],
        supplier_email=data["supplier_email"],
        normalized_score=data["normalized_score"],
        mandatory_failure_count=data["mandatory_failure_count"],
        total_price=data["total_price"],
        currency=data["currency"],
        delivery_days=data["delivery_days"],
        warranty_months=data["warranty_months"],
        response_completeness_score=data["response_completeness_score"],
        ranking_reason=data["ranking_reason"],
    )
