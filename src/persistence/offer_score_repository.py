"""SQLite storage of what people add to the offers, and of the decision requests."""

from __future__ import annotations

import json
from typing import Any

from src.tender.offer_scoring import Entry
from src.validation.models import SUPPLIER_CHOICE_VALIDATION, ValidationRecord

from .database import EVADatabase
from .validation_repository import write_validation_record


class SQLiteOfferScoreRepository:
    """Append the entries of the buyers; the latest one of each key is used."""

    def __init__(self, database: EVADatabase) -> None:
        self._database = database

    def add(self, tender_reference: str, response_id: str, user_id: str, entry: Entry) -> None:
        """Add an entry. An empty value takes the former one back."""

        connection = self._database.connect()
        try:
            connection.execute(
                """
                INSERT INTO offer_score_entries (
                    tender_reference, response_id, entry_key, value_json, comment,
                    entered_by_user_id, entered_by_name, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    tender_reference,
                    response_id,
                    entry.key,
                    json.dumps(entry.value),
                    entry.comment,
                    user_id,
                    entry.entered_by_name,
                    entry.created_at,
                ),
            )
            connection.commit()
        finally:
            connection.close()

    def entries(self, tender_reference: str) -> dict[str, dict[str, Entry]]:
        """Return the entries in use, by offer then by key."""

        connection = self._database.connect()
        try:
            rows = connection.execute(
                "SELECT * FROM offer_score_entries WHERE tender_reference = ? ORDER BY entry_id",
                (tender_reference,),
            ).fetchall()
        finally:
            connection.close()
        result: dict[str, dict[str, Entry]] = {}
        for row in rows:
            entries = result.setdefault(row["response_id"], {})
            value: Any = json.loads(row["value_json"])
            if value is None:
                entries.pop(row["entry_key"], None)
                continue
            entries[row["entry_key"]] = Entry(
                row["entry_key"], value, row["comment"], row["entered_by_name"], row["created_at"]
            )
        return result

    def criteria_text(self, tender_reference: str) -> str | None:
        """Return the scoring answer kept with the latest saved document."""

        connection = self._database.connect()
        try:
            row = connection.execute(
                """
                SELECT json_extract(
                    event.payload_json, '$.procurement_request.supplier_evaluation_primary'
                ) AS answer
                FROM supplier_pipeline_events AS event
                JOIN supplier_pipeline_runs AS run
                  ON run.pipeline_run_id = event.pipeline_run_id
                WHERE run.tender_reference = ?
                  AND event.event_type = 'generated_specification_snapshot'
                ORDER BY event.created_at DESC, event.event_id DESC
                LIMIT 1
                """,
                (tender_reference,),
            ).fetchone()
        finally:
            connection.close()
        return row["answer"] if row and isinstance(row["answer"], str) else None

    def request_decision(self, record: ValidationRecord) -> bool:
        """Store the request. False when one already waits for this tender."""

        connection = self._database.connect()
        try:
            connection.execute("BEGIN IMMEDIATE")
            waiting = connection.execute(
                """
                SELECT 1 FROM validation_records
                WHERE status = 'pending'
                  AND json_extract(request_json, '$.validation_type') = ?
                  AND json_extract(request_json, '$.metadata.tender_reference') = ?
                """,
                (SUPPLIER_CHOICE_VALIDATION, record.request.metadata["tender_reference"]),
            ).fetchone()
            if waiting is not None:
                return False
            write_validation_record(connection, record)
            connection.commit()
            return True
        finally:
            connection.close()
