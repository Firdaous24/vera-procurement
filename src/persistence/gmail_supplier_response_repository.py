"""SQLite repository for deterministic Gmail supplier responses."""

from __future__ import annotations

import json
from dataclasses import replace
from datetime import UTC, datetime
from typing import Any

from src.integrations.gmail import (
    GmailSupplierEmailClassification,
    GmailSupplierResponseExtraction,
    GmailSupplierResponseField,
    GmailSupplierResponseSource,
    gmail_supplier_response_extraction_to_dict,
)
from src.persistence.database import EVADatabase


class SQLiteGmailSupplierResponseRepository:
    """Persist deterministic Gmail supplier-response extractions."""

    def __init__(self, database: EVADatabase) -> None:
        self.database = database

    def save_response(
        self,
        response: GmailSupplierResponseExtraction,
    ) -> GmailSupplierResponseExtraction:
        """Insert or update a response idempotently by Gmail message ID."""

        field_map = {field.field: field.value for field in response.extracted_fields}
        supplier_email = field_map.get("supplier_email")
        tender_reference = field_map.get("tender_reference")
        updated_at = datetime.now(UTC).isoformat()
        with self.database.connect() as connection:
            existing = connection.execute(
                """
                SELECT created_at FROM gmail_supplier_responses
                WHERE message_id = ?
                """,
                (response.message_id,),
            ).fetchone()
            created_at = existing["created_at"] if existing else response.created_at
            canonical_response = replace(response, created_at=created_at)
            payload = gmail_supplier_response_extraction_to_dict(canonical_response)
            connection.execute(
                """
                INSERT INTO gmail_supplier_responses (
                    response_id,
                    message_id,
                    supplier_email,
                    tender_reference,
                    extraction_status,
                    response_json,
                    created_at,
                    updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(message_id) DO UPDATE SET
                    response_id = excluded.response_id,
                    supplier_email = excluded.supplier_email,
                    tender_reference = excluded.tender_reference,
                    extraction_status = excluded.extraction_status,
                    response_json = excluded.response_json,
                    updated_at = excluded.updated_at
                """,
                (
                    response.response_id,
                    response.message_id,
                    supplier_email if isinstance(supplier_email, str) else None,
                    tender_reference if isinstance(tender_reference, str) else None,
                    response.extraction_status,
                    json.dumps(payload, sort_keys=True),
                    created_at,
                    updated_at,
                ),
            )
            connection.execute(
                "DELETE FROM gmail_supplier_response_fields WHERE response_id = ?",
                (response.response_id,),
            )
            connection.execute(
                "DELETE FROM gmail_supplier_response_sources WHERE response_id = ?",
                (response.response_id,),
            )
            for index, field in enumerate(response.extracted_fields):
                connection.execute(
                    """
                    INSERT INTO gmail_supplier_response_fields (
                        field_id,
                        response_id,
                        field_name,
                        field_value_json,
                        confidence,
                        source_type,
                        source_attachment_id,
                        evidence
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        f"{response.response_id}:field:{index}:{field.field}",
                        response.response_id,
                        field.field,
                        json.dumps(field.value, sort_keys=True),
                        field.confidence,
                        field.source_type,
                        field.source_attachment_id,
                        field.evidence,
                    ),
                )
            for index, source in enumerate(response.sources):
                connection.execute(
                    """
                    INSERT INTO gmail_supplier_response_sources (
                        source_id,
                        response_id,
                        source_type,
                        attachment_id,
                        filename,
                        mime_type,
                        extraction_status,
                        warning_count
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        f"{response.response_id}:source:{index}",
                        response.response_id,
                        source.source_type,
                        source.attachment_id,
                        source.filename,
                        source.mime_type,
                        source.extraction_status,
                        source.warning_count,
                    ),
                )
        persisted = self.get_response(response.response_id)
        if persisted is None:
            raise RuntimeError("Persisted Gmail supplier response could not be reloaded.")
        return persisted

    def get_response(self, response_id: str) -> GmailSupplierResponseExtraction | None:
        """Return one response by response ID."""

        with self.database.connect() as connection:
            row = connection.execute(
                """
                SELECT response_json FROM gmail_supplier_responses
                WHERE response_id = ?
                """,
                (response_id,),
            ).fetchone()
        return _row_to_response(row)

    def list_responses(
        self,
        *,
        limit: int = 50,
        offset: int = 0,
        supplier_email: str | None = None,
        tender_reference: str | None = None,
        extraction_status: str | None = None,
    ) -> list[GmailSupplierResponseExtraction]:
        """List persisted responses with optional filters."""

        clauses: list[str] = []
        params: list[Any] = []
        if supplier_email:
            clauses.append("supplier_email = ?")
            params.append(supplier_email)
        if tender_reference:
            clauses.append("tender_reference = ?")
            params.append(tender_reference)
        if extraction_status:
            clauses.append("extraction_status = ?")
            params.append(extraction_status)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        with self.database.connect() as connection:
            rows = connection.execute(
                f"""
                SELECT response_json FROM gmail_supplier_responses
                {where}
                ORDER BY created_at DESC, response_id DESC
                LIMIT ? OFFSET ?
                """,
                (*params, limit, offset),
            ).fetchall()
        return [
            response
            for response in (_row_to_response(row) for row in rows)
            if response is not None
        ]

    def count_responses(
        self,
        *,
        supplier_email: str | None = None,
        tender_reference: str | None = None,
        extraction_status: str | None = None,
    ) -> int:
        """Count persisted responses with optional filters."""

        clauses: list[str] = []
        params: list[Any] = []
        if supplier_email:
            clauses.append("supplier_email = ?")
            params.append(supplier_email)
        if tender_reference:
            clauses.append("tender_reference = ?")
            params.append(tender_reference)
        if extraction_status:
            clauses.append("extraction_status = ?")
            params.append(extraction_status)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        with self.database.connect() as connection:
            row = connection.execute(
                f"SELECT COUNT(*) AS count FROM gmail_supplier_responses {where}",
                tuple(params),
            ).fetchone()
        return int(row["count"])


def _row_to_response(row: Any) -> GmailSupplierResponseExtraction | None:
    if row is None:
        return None
    data = json.loads(row["response_json"])
    classification = data["supplier_classification"]
    return GmailSupplierResponseExtraction(
        response_id=data["response_id"],
        message_id=data["message_id"],
        supplier_classification=GmailSupplierEmailClassification(
            message_id=classification["message_id"],
            is_supplier_email=classification["is_supplier_email"],
            confidence=classification["confidence"],
            matched_rules=list(classification["matched_rules"]),
            matched_keywords=list(classification["matched_keywords"]),
        ),
        extracted_fields=[
            GmailSupplierResponseField(
                field=item["field"],
                value=item["value"],
                confidence=item["confidence"],
                source_type=item["source_type"],
                source_attachment_id=item["source_attachment_id"],
                evidence=item["evidence"],
            )
            for item in data["extracted_fields"]
        ],
        missing_fields=list(data["missing_fields"]),
        warnings=list(data["warnings"]),
        extraction_status=data["extraction_status"],
        created_at=data["created_at"],
        source_message_id=data["source_message_id"],
        source_attachment_ids=list(data["source_attachment_ids"]),
        sources=[
            GmailSupplierResponseSource(
                source_type=item["source_type"],
                attachment_id=item["attachment_id"],
                filename=item["filename"],
                mime_type=item["mime_type"],
                extraction_status=item["extraction_status"],
                warning_count=item["warning_count"],
            )
            for item in data["sources"]
        ],
        tender_resolution_status=data.get("tender_resolution_status"),
        resolved_tender_reference=data.get("resolved_tender_reference"),
        tender_resolution_evidence=list(data.get("tender_resolution_evidence", [])),
        tender_resolution_warnings=list(data.get("tender_resolution_warnings", [])),
        candidate_tender_references=list(data.get("candidate_tender_references", [])),
        requires_human_tender_assignment=bool(data.get("requires_human_tender_assignment", False)),
        processing_run_id=data.get("processing_run_id"),
        manual_assignment=data.get("manual_assignment"),
        received_at=data.get("received_at"),
    )
