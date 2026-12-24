"""In-memory human validation service for EVA."""

from __future__ import annotations

import logging
import threading
import uuid
from dataclasses import asdict, replace
from datetime import UTC, datetime
from typing import Any, Protocol

from src.services.models import EVAResponse

from .models import (
    ValidationDecision,
    ValidationRecord,
    ValidationRequest,
    ValidationStatus,
)

logger = logging.getLogger(__name__)


class ValidationRecordNotFoundError(KeyError):
    """Raised when a validation record cannot be found."""


class ValidationAlreadyDecidedError(RuntimeError):
    """Raised when a request already received its only decision."""


class InvalidValidationDecisionError(ValueError):
    """Raised when a decision is not one, or lacks its reason."""


class ValidationRepository(Protocol):
    """Persistence boundary for validation records."""

    def save(self, record: ValidationRecord) -> None:
        """Persist a validation record."""

    def get(self, validation_id: str) -> ValidationRecord | None:
        """Return a validation record by ID."""

    def decide(self, record: ValidationRecord) -> bool:
        """Persist the decision of a pending record. False when it has one."""


class ValidationService:
    """Simple in-memory store for explicit human validation decisions."""

    def __init__(self, repository: ValidationRepository | None = None) -> None:
        self._repository = repository
        self._records: dict[str, ValidationRecord] = {}
        self._lock = threading.Lock()

    def create_validation_record(
        self,
        request: ValidationRequest,
        *,
        validation_id: str | None = None,
    ) -> ValidationRecord:
        """Create a validation record in pending status."""

        now = _utc_now()
        record_id = validation_id or str(uuid.uuid4())
        record = ValidationRecord(
            validation_id=record_id,
            request=request,
            status=ValidationStatus.PENDING,
            created_at=now,
            updated_at=now,
        )
        self._save(record)
        logger.info(
            "Created validation record validation_id=%s target_id=%s",
            record_id,
            request.target_id,
        )
        return record

    def update_validation_decision(
        self,
        validation_id: str,
        decision: ValidationDecision,
    ) -> ValidationRecord:
        """Record the single human decision a pending request can receive."""

        if decision.status is ValidationStatus.PENDING:
            raise InvalidValidationDecisionError(
                "La décision doit être : approuver, demander des modifications ou refuser."
            )
        reasons = [decision.comments, *decision.changes_requested]
        if decision.status is not ValidationStatus.APPROVED and not any(
            reason.strip() for reason in reasons
        ):
            raise InvalidValidationDecisionError(
                "Un motif est obligatoire pour refuser ou demander des modifications."
            )
        current = self.get_validation_record(validation_id)
        now = _utc_now()
        decision = replace(decision, decided_at=now)
        updated = ValidationRecord(
            validation_id=current.validation_id,
            request=current.request,
            status=decision.status,
            created_at=current.created_at,
            updated_at=now,
            decision=decision,
        )
        if not self._decide(updated):
            raise ValidationAlreadyDecidedError(
                "Une décision est déjà enregistrée pour cette demande."
            )
        logger.info(
            "Updated validation record validation_id=%s status=%s",
            validation_id,
            decision.status.value,
        )
        return updated

    def get_validation_record(self, validation_id: str) -> ValidationRecord:
        """Return a validation record by ID."""

        if self._repository is not None:
            record = self._repository.get(validation_id)
            if record is None:
                raise ValidationRecordNotFoundError(validation_id)
            return record
        try:
            return self._records[validation_id]
        except KeyError as exc:
            raise ValidationRecordNotFoundError(validation_id) from exc

    def attach_validation_to_response(
        self,
        response: EVAResponse,
        validation_record: ValidationRecord,
    ) -> EVAResponse:
        """Return a copy of an EVA response with validation metadata attached."""

        return EVAResponse(
            metadata=response.metadata,
            generated_text=response.generated_text,
            llm_response=response.llm_response,
            context_package=response.context_package,
            prompt_package=response.prompt_package,
            source_ids=response.source_ids,
            confidence_score=response.confidence_score,
            warnings=response.warnings,
            metadata_extra={
                **response.metadata_extra,
                "validation": record_to_dict(validation_record),
            },
        )

    def _decide(self, record: ValidationRecord) -> bool:
        if self._repository is not None:
            return self._repository.decide(record)
        with self._lock:
            current = self._records[record.validation_id]
            if current.status is not ValidationStatus.PENDING:
                return False
            self._records[record.validation_id] = record
            return True

    def _save(self, record: ValidationRecord) -> None:
        if self._repository is not None:
            self._repository.save(record)
        else:
            self._records[record.validation_id] = record


def record_to_dict(record: ValidationRecord) -> dict[str, Any]:
    """Convert a validation record into a JSON-friendly dictionary."""

    data = asdict(record)
    data["status"] = record.status.value
    if record.decision is not None:
        data["decision"]["status"] = record.decision.status.value
    return data


def _utc_now() -> str:
    return datetime.now(UTC).isoformat()
