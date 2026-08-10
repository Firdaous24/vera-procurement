"""Reusable loader for EVA Knowledge Base JSON files.

The loader is intentionally limited to local JSON ingestion. It does not build a
vector index, graph database, or LangGraph workflow.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable

logger = logging.getLogger(__name__)


ID_FIELDS: tuple[str, ...] = (
    "dataset_id",
    "need_id",
    "template_id",
    "grid_id",
    "criterion_id",
    "clause_id",
    "response_id",
    "decision_id",
    "decision_rule_example_id",
    "tender_id",
    "supplier_id",
    "rule_id",
    "process_id",
    "process_step_id",
    "previous_spec_id",
    "email_id",
    "offered_item_id",
    "requirement_id",
    "clause_item_id",
    "category_id",
)

ENTITY_TYPE_BY_ID_FIELD: dict[str, str] = {
    "dataset_id": "Dataset",
    "need_id": "PurchasingNeed",
    "category_id": "PurchasingCategory",
    "template_id": "SpecificationTemplate",
    "grid_id": "EvaluationGrid",
    "criterion_id": "ScoringCriterion",
    "clause_id": "Clause",
    "tender_id": "Tender",
    "supplier_id": "Supplier",
    "response_id": "SupplierResponse",
    "decision_id": "Decision",
    "decision_rule_example_id": "DecisionRule",
    "rule_id": "SupplierSelectionRuleSet",
    "process_id": "TenderProcess",
    "process_step_id": "ProcessStep",
    "previous_spec_id": "PreviousSpecification",
    "email_id": "EmailExample",
    "offered_item_id": "OfferedItem",
    "requirement_id": "Requirement",
    "clause_item_id": "ClauseItem",
}


@dataclass(frozen=True)
class KBRecord:
    """A single identifiable record loaded from the Knowledge Base."""

    record_id: str
    entity_type: str
    data: dict[str, Any]
    source_path: Path
    relationships: list[dict[str, Any]]


class KBLoaderError(Exception):
    """Raised when the Knowledge Base cannot be loaded cleanly."""

    def __init__(self, errors: Iterable[str]) -> None:
        self.errors = list(errors)
        super().__init__("Knowledge Base loading failed: " + "; ".join(self.errors))


class KnowledgeBaseLoader:
    """Load and validate EVA Knowledge Base JSON records."""

    def __init__(self, kb_dir: str | Path = "kb", *, strict: bool = True) -> None:
        self.kb_dir = Path(kb_dir)
        self.strict = strict

    def load(self) -> list[KBRecord]:
        """Recursively load all JSON records from the configured KB directory.

        Markdown and other non-JSON files are ignored. In strict mode, invalid
        JSON files raise ``KBLoaderError`` after every file has been attempted.
        """

        if not self.kb_dir.exists():
            message = f"Knowledge Base directory does not exist: {self.kb_dir}"
            logger.error(message)
            raise KBLoaderError([message])

        records: list[KBRecord] = []
        errors: list[str] = []
        json_files = sorted(self.kb_dir.rglob("*.json"))

        logger.info("Scanning Knowledge Base directory: %s", self.kb_dir)
        logger.info("Found %s JSON files", len(json_files))

        for json_file in json_files:
            try:
                payload = self._read_json(json_file)
            except (OSError, json.JSONDecodeError) as exc:
                error = f"{json_file}: {exc}"
                logger.error("Failed to load JSON file: %s (%s)", json_file, exc)
                logger.debug("JSON loading traceback", exc_info=True)
                errors.append(error)
                continue

            file_records = list(self._extract_records(payload, json_file))
            records.extend(file_records)
            logger.debug("Loaded %s records from %s", len(file_records), json_file)

        if errors and self.strict:
            raise KBLoaderError(errors)

        logger.info("Loaded %s KB records from %s JSON files", len(records), len(json_files))
        return records

    @staticmethod
    def _read_json(json_file: Path) -> Any:
        with json_file.open("r", encoding="utf-8-sig") as file_obj:
            return json.load(file_obj)

    def _extract_records(self, payload: Any, source_path: Path) -> Iterable[KBRecord]:
        yield from self._walk(payload, source_path)

    def _walk(self, value: Any, source_path: Path) -> Iterable[KBRecord]:
        if isinstance(value, dict):
            record = self._record_from_dict(value, source_path)
            if record is not None:
                yield record

            for child in value.values():
                yield from self._walk(child, source_path)
        elif isinstance(value, list):
            for item in value:
                yield from self._walk(item, source_path)

    @staticmethod
    def _record_from_dict(data: dict[str, Any], source_path: Path) -> KBRecord | None:
        id_field = next((field for field in ID_FIELDS if data.get(field)), None)
        if id_field is None:
            return None

        entity_type = str(data.get("entity_type") or ENTITY_TYPE_BY_ID_FIELD[id_field])
        relationships = data.get("graph_relationships") or []
        if not isinstance(relationships, list):
            logger.warning(
                "Record %s in %s has non-list graph_relationships; preserving empty list",
                data[id_field],
                source_path,
            )
            relationships = []

        return KBRecord(
            record_id=str(data[id_field]),
            entity_type=entity_type,
            data=data,
            source_path=source_path,
            relationships=relationships,
        )


def load_kb(kb_dir: str | Path = "kb", *, strict: bool = True) -> list[KBRecord]:
    """Convenience function for loading EVA Knowledge Base records."""

    return KnowledgeBaseLoader(kb_dir, strict=strict).load()
