"""SQLite repository for deterministic Gmail supplier-response evaluations."""

from __future__ import annotations

import json
from dataclasses import replace
from datetime import UTC, datetime
from typing import Any

from src.integrations.gmail import (
    GmailSupplierEvaluationCriterionResult,
    GmailSupplierResponseEvaluation,
    gmail_supplier_response_evaluation_to_dict,
)
from src.persistence.database import EVADatabase


class SQLiteGmailSupplierEvaluationRepository:
    """Persist deterministic Gmail supplier-response evaluations."""

    def __init__(self, database: EVADatabase) -> None:
        self.database = database

    def save_evaluation(
        self,
        evaluation: GmailSupplierResponseEvaluation,
    ) -> GmailSupplierResponseEvaluation:
        """Insert or update an evaluation idempotently by deterministic ID."""

        now = datetime.now(UTC).isoformat()
        with self.database.connect() as connection:
            existing = connection.execute(
                """
                SELECT created_at
                FROM gmail_supplier_evaluations
                WHERE evaluation_id = ?
                """,
                (evaluation.evaluation_id,),
            ).fetchone()
            created_at = existing["created_at"] if existing else evaluation.created_at
            canonical = replace(evaluation, created_at=created_at, updated_at=now)
            payload = gmail_supplier_response_evaluation_to_dict(canonical)
            connection.execute(
                """
                INSERT INTO gmail_supplier_evaluations (
                    evaluation_id,
                    response_id,
                    message_id,
                    supplier_email,
                    tender_reference,
                    evaluation_status,
                    normalized_score,
                    matrix_id,
                    matrix_version,
                    configuration_hash,
                    evaluated_at,
                    evaluation_json,
                    created_at,
                    updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(evaluation_id) DO UPDATE SET
                    supplier_email = excluded.supplier_email,
                    tender_reference = excluded.tender_reference,
                    evaluation_status = excluded.evaluation_status,
                    normalized_score = excluded.normalized_score,
                    evaluated_at = excluded.evaluated_at,
                    evaluation_json = excluded.evaluation_json,
                    updated_at = excluded.updated_at
                """,
                (
                    canonical.evaluation_id,
                    canonical.response_id,
                    canonical.message_id,
                    canonical.supplier_email,
                    canonical.tender_reference,
                    canonical.evaluation_status,
                    canonical.normalized_score,
                    canonical.matrix_id,
                    canonical.matrix_version,
                    canonical.configuration_hash,
                    canonical.evaluated_at,
                    json.dumps(payload, sort_keys=True),
                    canonical.created_at,
                    canonical.updated_at,
                ),
            )
            connection.execute(
                "DELETE FROM gmail_supplier_evaluation_criteria WHERE evaluation_id = ?",
                (canonical.evaluation_id,),
            )
            for index, criterion in enumerate(canonical.criterion_results):
                connection.execute(
                    """
                    INSERT INTO gmail_supplier_evaluation_criteria (
                        criterion_result_id,
                        evaluation_id,
                        criterion_id,
                        criterion_name,
                        criterion_type,
                        weight,
                        score,
                        maximum_score,
                        passed,
                        mandatory,
                        evidence_field,
                        explanation
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        f"{canonical.evaluation_id}:criterion:{index}:{criterion.criterion_id}",
                        canonical.evaluation_id,
                        criterion.criterion_id,
                        criterion.criterion_name,
                        criterion.criterion_type,
                        criterion.weight,
                        criterion.score,
                        criterion.maximum_score,
                        int(criterion.passed),
                        int(criterion.mandatory),
                        criterion.evidence_field,
                        criterion.explanation,
                    ),
                )
        persisted = self.get_evaluation(evaluation.evaluation_id)
        if persisted is None:
            raise RuntimeError("Persisted Gmail supplier evaluation could not be reloaded.")
        return persisted

    def get_evaluation(self, evaluation_id: str) -> GmailSupplierResponseEvaluation | None:
        """Return one evaluation by deterministic evaluation ID."""

        with self.database.connect() as connection:
            row = connection.execute(
                """
                SELECT evaluation_json
                FROM gmail_supplier_evaluations
                WHERE evaluation_id = ?
                """,
                (evaluation_id,),
            ).fetchone()
        return _row_to_evaluation(row)

    def get_latest_for_response(
        self,
        response_id: str,
    ) -> GmailSupplierResponseEvaluation | None:
        """Return the latest evaluation for one supplier response."""

        with self.database.connect() as connection:
            row = connection.execute(
                """
                SELECT evaluation_json
                FROM gmail_supplier_evaluations
                WHERE response_id = ?
                ORDER BY updated_at DESC, evaluation_id DESC
                LIMIT 1
                """,
                (response_id,),
            ).fetchone()
        return _row_to_evaluation(row)

    def list_evaluations(
        self,
        *,
        limit: int = 50,
        offset: int = 0,
        response_id: str | None = None,
        supplier_email: str | None = None,
        tender_reference: str | None = None,
        evaluation_status: str | None = None,
        minimum_normalized_score: float | None = None,
    ) -> list[GmailSupplierResponseEvaluation]:
        """List evaluations with optional filters."""

        where, params = _filters(
            response_id=response_id,
            supplier_email=supplier_email,
            tender_reference=tender_reference,
            evaluation_status=evaluation_status,
            minimum_normalized_score=minimum_normalized_score,
        )
        with self.database.connect() as connection:
            rows = connection.execute(
                f"""
                SELECT evaluation_json
                FROM gmail_supplier_evaluations
                {where}
                ORDER BY updated_at DESC, evaluation_id DESC
                LIMIT ? OFFSET ?
                """,
                (*params, limit, offset),
            ).fetchall()
        return [
            evaluation
            for evaluation in (_row_to_evaluation(row) for row in rows)
            if evaluation is not None
        ]

    def count_evaluations(
        self,
        *,
        response_id: str | None = None,
        supplier_email: str | None = None,
        tender_reference: str | None = None,
        evaluation_status: str | None = None,
        minimum_normalized_score: float | None = None,
    ) -> int:
        """Count evaluations with optional filters."""

        where, params = _filters(
            response_id=response_id,
            supplier_email=supplier_email,
            tender_reference=tender_reference,
            evaluation_status=evaluation_status,
            minimum_normalized_score=minimum_normalized_score,
        )
        with self.database.connect() as connection:
            row = connection.execute(
                f"SELECT COUNT(*) AS count FROM gmail_supplier_evaluations {where}",
                tuple(params),
            ).fetchone()
        return int(row["count"])


def _filters(
    *,
    response_id: str | None,
    supplier_email: str | None,
    tender_reference: str | None,
    evaluation_status: str | None,
    minimum_normalized_score: float | None,
) -> tuple[str, list[Any]]:
    clauses: list[str] = []
    params: list[Any] = []
    if response_id:
        clauses.append("response_id = ?")
        params.append(response_id)
    if supplier_email:
        clauses.append("supplier_email = ?")
        params.append(supplier_email)
    if tender_reference:
        clauses.append("tender_reference = ?")
        params.append(tender_reference)
    if evaluation_status:
        clauses.append("evaluation_status = ?")
        params.append(evaluation_status)
    if minimum_normalized_score is not None:
        clauses.append("normalized_score >= ?")
        params.append(minimum_normalized_score)
    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    return where, params


def _row_to_evaluation(row: Any) -> GmailSupplierResponseEvaluation | None:
    if row is None:
        return None
    data = json.loads(row["evaluation_json"])
    return GmailSupplierResponseEvaluation(
        evaluation_id=data["evaluation_id"],
        response_id=data["response_id"],
        message_id=data["message_id"],
        supplier_name=data["supplier_name"],
        supplier_email=data["supplier_email"],
        tender_reference=data["tender_reference"],
        criterion_results=[
            GmailSupplierEvaluationCriterionResult(
                criterion_id=item["criterion_id"],
                criterion_name=item["criterion_name"],
                criterion_type=item["criterion_type"],
                weight=item["weight"],
                raw_value=item["raw_value"],
                score=item["score"],
                maximum_score=item["maximum_score"],
                passed=item["passed"],
                mandatory=item["mandatory"],
                evidence_field=item["evidence_field"],
                explanation=item["explanation"],
            )
            for item in data["criterion_results"]
        ],
        total_score=data["total_score"],
        maximum_score=data["maximum_score"],
        normalized_score=data["normalized_score"],
        mandatory_failures=list(data["mandatory_failures"]),
        missing_information=list(data["missing_information"]),
        warnings=list(data["warnings"]),
        evaluation_status=data["evaluation_status"],
        matrix_id=data["matrix_id"],
        matrix_version=data["matrix_version"],
        configuration_hash=data["configuration_hash"],
        evaluated_at=data["evaluated_at"],
        created_at=data["created_at"],
        updated_at=data["updated_at"],
    )
