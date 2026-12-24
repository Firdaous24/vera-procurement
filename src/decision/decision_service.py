"""In-memory final supplier award decision service."""

from __future__ import annotations

import logging
import uuid
from dataclasses import asdict
from datetime import UTC, datetime
from typing import Any, Protocol

from src.validation import (
    SPECIFICATION_VALIDATION,
    ValidationRecord,
    ValidationService,
    ValidationStatus,
    record_to_dict,
)
from src.supplier_pipeline import SupplierPipelineRun

from .models import AwardDecisionRecord, AwardDecisionStatus, SupplierAwardDecision

logger = logging.getLogger(__name__)


class AwardDecisionNotFoundError(KeyError):
    """Raised when an award decision record cannot be found."""


class ValidationNotApprovedError(ValueError):
    """Raised when a final decision is attempted before validation approval."""


class DuplicateAwardDecisionError(ValueError):
    """Raised when a conflicting decision already exists for a validation ID."""


class InvalidAwardDecisionError(ValueError):
    """Raised when a final decision input is invalid."""


class PipelineValidationMismatchError(ValueError):
    """Raised when a pipeline run and validation record are not linked."""


class AwardDecisionRepository(Protocol):
    """Persistence boundary for award decision records."""

    def save(self, record: AwardDecisionRecord) -> None:
        """Persist an award decision record."""

    def get(self, decision_id: str) -> AwardDecisionRecord | None:
        """Return a decision by ID."""

    def get_by_validation_id(self, validation_id: str) -> AwardDecisionRecord | None:
        """Return a decision by validation ID."""

    def list(self) -> list[AwardDecisionRecord]:
        """Return all decisions."""

    def list_by_tender_reference(
        self,
        tender_reference: str,
    ) -> list[AwardDecisionRecord]:
        """Return decisions by tender reference."""

    def get_by_pipeline_run_id(
        self,
        pipeline_run_id: str,
    ) -> AwardDecisionRecord | None:
        """Return a decision by linked supplier pipeline run ID."""


class SupplierPipelineHistoryRepository(Protocol):
    """Read boundary for supplier pipeline history."""

    def get_run(self, pipeline_run_id: str) -> SupplierPipelineRun | None:
        """Return a supplier pipeline run by ID."""


class SupplierAwardDecisionService:
    """Record final supplier decisions after explicit human validation."""

    def __init__(
        self,
        validation_service: ValidationService,
        repository: AwardDecisionRepository | None = None,
        supplier_pipeline_repository: SupplierPipelineHistoryRepository | None = None,
    ) -> None:
        self._validation_service = validation_service
        self._repository = repository
        self._supplier_pipeline_repository = supplier_pipeline_repository
        self._records: dict[str, AwardDecisionRecord] = {}
        self._records_by_validation_id: dict[str, AwardDecisionRecord] = {}
        self._records_by_pipeline_run_id: dict[str, AwardDecisionRecord] = {}

    def create_decision(
        self,
        decision: SupplierAwardDecision,
        *,
        decision_id: str | None = None,
    ) -> AwardDecisionRecord:
        """Create an immutable award decision record."""

        validation_record = self._validation_service.get_validation_record(
            decision.validation_id
        )
        if validation_record.status is not ValidationStatus.APPROVED:
            raise ValidationNotApprovedError(
                "Final supplier award decision requires approved validation."
            )
        if validation_record.request.validation_type == SPECIFICATION_VALIDATION:
            raise ValidationNotApprovedError(
                "The approval of a specification does not allow an award."
            )
        if decision.pipeline_run_id:
            self._validate_pipeline_link(decision.pipeline_run_id, validation_record)

        resolved_tender_reference = (
            _tender_reference_from_validation(validation_record)
            or decision.tender_reference
        )
        normalized_decision = SupplierAwardDecision(
            validation_id=decision.validation_id,
            pipeline_run_id=decision.pipeline_run_id,
            selected_supplier_name=decision.selected_supplier_name,
            selected_supplier_email=decision.selected_supplier_email,
            tender_reference=resolved_tender_reference,
            decided_by=decision.decided_by,
            decision_status=decision.decision_status,
            comments=decision.comments,
            metadata=dict(decision.metadata),
        )
        _validate_decision_input(normalized_decision)

        existing = self._get_existing_by_validation_id(decision.validation_id)
        if existing is not None:
            if _is_same_decision(existing, normalized_decision):
                logger.info(
                    "Returning existing award decision for validation_id=%s",
                    decision.validation_id,
                )
                return existing
            raise DuplicateAwardDecisionError(
                "A different final award decision already exists for this validation."
            )
        if normalized_decision.pipeline_run_id:
            existing_for_pipeline = self._get_existing_by_pipeline_run_id(
                normalized_decision.pipeline_run_id
            )
            if existing_for_pipeline is not None:
                raise DuplicateAwardDecisionError(
                    "A final award decision already exists for this pipeline run."
                )

        record_id = decision_id or str(uuid.uuid4())
        record = AwardDecisionRecord(
            decision_id=record_id,
            validation_id=normalized_decision.validation_id,
            pipeline_run_id=normalized_decision.pipeline_run_id,
            selected_supplier_name=normalized_decision.selected_supplier_name,
            selected_supplier_email=normalized_decision.selected_supplier_email,
            tender_reference=normalized_decision.tender_reference,
            decision_status=normalized_decision.decision_status,
            decided_by=normalized_decision.decided_by,
            comments=normalized_decision.comments,
            created_at=_utc_now(),
            validation_snapshot=record_to_dict(validation_record),
            recommendation_snapshot=_recommendation_snapshot(validation_record),
            metadata=dict(normalized_decision.metadata),
        )
        self._save(record)
        logger.info(
            "Created supplier award decision decision_id=%s validation_id=%s status=%s",
            record_id,
            normalized_decision.validation_id,
            normalized_decision.decision_status.value,
        )
        return record

    def get_decision(self, decision_id: str) -> AwardDecisionRecord:
        """Return an award decision by ID."""

        if self._repository is not None:
            record = self._repository.get(decision_id)
            if record is None:
                raise AwardDecisionNotFoundError(decision_id)
            return record
        try:
            return self._records[decision_id]
        except KeyError as exc:
            raise AwardDecisionNotFoundError(decision_id) from exc

    def list_decisions(self) -> list[AwardDecisionRecord]:
        """Return all stored award decisions."""

        if self._repository is not None:
            return self._repository.list()
        return list(self._records.values())

    def get_decision_by_validation_id(self, validation_id: str) -> AwardDecisionRecord:
        """Return an award decision by linked validation ID."""

        record = self._get_existing_by_validation_id(validation_id)
        if record is None:
            raise AwardDecisionNotFoundError(validation_id)
        return record

    def get_decision_by_pipeline_run_id(
        self,
        pipeline_run_id: str,
    ) -> AwardDecisionRecord:
        """Return an award decision by linked supplier pipeline run ID."""

        if self._repository is not None:
            record = self._repository.get_by_pipeline_run_id(pipeline_run_id)
            if record is None:
                raise AwardDecisionNotFoundError(pipeline_run_id)
            return record
        try:
            return self._records_by_pipeline_run_id[pipeline_run_id]
        except KeyError as exc:
            raise AwardDecisionNotFoundError(pipeline_run_id) from exc

    def get_decisions_by_tender_reference(
        self,
        tender_reference: str,
    ) -> list[AwardDecisionRecord]:
        """Return award decisions linked to a tender reference."""

        if self._repository is not None:
            return self._repository.list_by_tender_reference(tender_reference)
        return [
            record
            for record in self._records.values()
            if record.tender_reference == tender_reference
        ]

    def _save(self, record: AwardDecisionRecord) -> None:
        if self._repository is not None:
            self._repository.save(record)
        else:
            self._records[record.decision_id] = record
            self._records_by_validation_id[record.validation_id] = record
            if record.pipeline_run_id:
                self._records_by_pipeline_run_id[record.pipeline_run_id] = record

    def _get_existing_by_validation_id(
        self,
        validation_id: str,
    ) -> AwardDecisionRecord | None:
        if self._repository is not None:
            return self._repository.get_by_validation_id(validation_id)
        return self._records_by_validation_id.get(validation_id)

    def _get_existing_by_pipeline_run_id(
        self,
        pipeline_run_id: str,
    ) -> AwardDecisionRecord | None:
        if self._repository is not None:
            return self._repository.get_by_pipeline_run_id(pipeline_run_id)
        return self._records_by_pipeline_run_id.get(pipeline_run_id)

    def _validate_pipeline_link(
        self,
        pipeline_run_id: str,
        validation_record: ValidationRecord,
    ) -> None:
        if not pipeline_run_id.strip():
            raise InvalidAwardDecisionError("pipeline_run_id must not be empty.")
        if self._supplier_pipeline_repository is not None:
            pipeline_run = self._supplier_pipeline_repository.get_run(pipeline_run_id)
            if pipeline_run is None:
                raise InvalidAwardDecisionError(
                    f"Supplier pipeline run not found: {pipeline_run_id}"
                )
        validation_pipeline_run_id = _pipeline_run_id_from_validation(validation_record)
        if validation_pipeline_run_id != pipeline_run_id:
            raise PipelineValidationMismatchError(
                "validation_id does not belong to the provided pipeline_run_id."
            )


def award_decision_to_dict(record: AwardDecisionRecord) -> dict[str, Any]:
    """Convert an award decision record into a JSON-friendly dictionary."""

    data = asdict(record)
    data["decision_status"] = record.decision_status.value
    return data


def _validate_decision_input(decision: SupplierAwardDecision) -> None:
    required_fields = {
        "validation_id": decision.validation_id,
        "decided_by": decision.decided_by,
    }
    missing = [
        name
        for name, value in required_fields.items()
        if value is None or not value.strip()
    ]
    if missing:
        raise InvalidAwardDecisionError(
            f"Missing required award decision field(s): {', '.join(missing)}."
        )

    supplier_required = decision.decision_status in {
        AwardDecisionStatus.AWARDED,
        AwardDecisionStatus.NEGOTIATION_REQUIRED,
    }
    if supplier_required:
        supplier_fields = {
            "selected_supplier_name": decision.selected_supplier_name,
            "selected_supplier_email": decision.selected_supplier_email,
        }
        missing_supplier = [
            name
            for name, value in supplier_fields.items()
            if value is None or not value.strip()
        ]
        if missing_supplier:
            raise InvalidAwardDecisionError(
                "Decision status awarded or negotiation_required requires "
                f"supplier field(s): {', '.join(missing_supplier)}."
            )


def _is_same_decision(
    existing: AwardDecisionRecord,
    decision: SupplierAwardDecision,
) -> bool:
    return (
        existing.validation_id == decision.validation_id
        and existing.pipeline_run_id == decision.pipeline_run_id
        and existing.selected_supplier_name == decision.selected_supplier_name
        and existing.selected_supplier_email == decision.selected_supplier_email
        and existing.tender_reference == decision.tender_reference
        and existing.decision_status == decision.decision_status
        and existing.decided_by == decision.decided_by
        and existing.comments == decision.comments
        and existing.metadata == decision.metadata
    )


def _tender_reference_from_validation(
    validation_record: ValidationRecord,
) -> str | None:
    eva_response = validation_record.request.eva_response or {}
    ranking_result = eva_response.get("ranking_result")
    if isinstance(ranking_result, dict):
        best_supplier = ranking_result.get("best_supplier")
        if isinstance(best_supplier, dict) and best_supplier.get("tender_reference"):
            return str(best_supplier["tender_reference"])
        ranking = ranking_result.get("ranking")
        if isinstance(ranking, list):
            for item in ranking:
                if isinstance(item, dict) and item.get("tender_reference"):
                    return str(item["tender_reference"])
    metadata_reference = validation_record.request.metadata.get("tender_reference")
    if metadata_reference:
        return str(metadata_reference)
    return None


def _recommendation_snapshot(
    validation_record: ValidationRecord,
) -> dict[str, Any] | None:
    eva_response = validation_record.request.eva_response or {}
    recommendation = eva_response.get("award_recommendation")
    if isinstance(recommendation, dict):
        return recommendation
    return None


def _pipeline_run_id_from_validation(
    validation_record: ValidationRecord,
) -> str | None:
    metadata_value = validation_record.request.metadata.get("pipeline_run_id")
    if metadata_value:
        return str(metadata_value)
    eva_response = validation_record.request.eva_response or {}
    value = eva_response.get("pipeline_run_id")
    if value:
        return str(value)
    return None


def _utc_now() -> str:
    return datetime.now(UTC).isoformat()
