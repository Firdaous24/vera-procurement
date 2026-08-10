"""Tender lifecycle aggregate read service."""

from __future__ import annotations

from dataclasses import asdict
from typing import Any, Protocol

from src.decision import AwardDecisionRecord, AwardDecisionStatus, award_decision_to_dict
from src.persistence import supplier_pipeline_event_to_dict, supplier_pipeline_run_to_dict
from src.supplier_pipeline import SupplierPipelineRun, SupplierPipelineRunStatus
from src.validation import (
    ValidationRecord,
    ValidationRecordNotFoundError,
    ValidationService,
    ValidationStatus,
    record_to_dict,
)

from .models import TenderLifecycleStatus, TenderLifecycleSummary, TenderLifecycleTrace


class TenderLifecycleNotFoundError(KeyError):
    """Raised when no tender-related lifecycle data exists."""


class InvalidTenderReferenceError(ValueError):
    """Raised when a tender reference cannot be used for lookup."""


class SupplierPipelineHistoryRepository(Protocol):
    """Read boundary for supplier pipeline history."""

    def list_runs_by_tender_reference_newest(
        self,
        tender_reference: str,
    ) -> list[SupplierPipelineRun]:
        """Return supplier pipeline runs for a tender, newest first."""

    def get_events(self, pipeline_run_id: str) -> list[Any]:
        """Return ordered events for a supplier pipeline run."""


class AwardDecisionRepository(Protocol):
    """Read boundary for final award decisions."""

    def get_latest_by_tender_reference(
        self,
        tender_reference: str,
    ) -> AwardDecisionRecord | None:
        """Return the latest final decision linked to a tender."""

    def get_by_pipeline_run_id(
        self,
        pipeline_run_id: str,
    ) -> AwardDecisionRecord | None:
        """Return the final decision linked to a pipeline run."""


class TenderLifecycleService:
    """Build a tender lifecycle aggregate from persisted procurement records."""

    def __init__(
        self,
        supplier_pipeline_repository: SupplierPipelineHistoryRepository,
        award_decision_repository: AwardDecisionRepository,
        validation_service: ValidationService,
    ) -> None:
        self._pipeline_repository = supplier_pipeline_repository
        self._award_repository = award_decision_repository
        self._validation_service = validation_service

    def get_lifecycle_summary(self, tender_reference: str) -> TenderLifecycleSummary:
        """Return the current lifecycle summary for a tender reference."""

        trace = self.get_lifecycle_trace(tender_reference)
        return trace.summary

    def get_lifecycle_trace(self, tender_reference: str) -> TenderLifecycleTrace:
        """Return a full lifecycle trace for a tender reference."""

        reference = _validate_tender_reference(tender_reference)
        runs = self._pipeline_repository.list_runs_by_tender_reference_newest(
            reference
        )
        if not runs:
            raise TenderLifecycleNotFoundError(reference)

        latest_run = runs[0]
        validation_record = _load_validation(
            self._validation_service,
            latest_run.validation_id,
        )
        final_decision = self._decision_for_run_or_tender(latest_run, reference)
        warnings = _warnings(latest_run, validation_record, final_decision)
        summary = TenderLifecycleSummary(
            tender_reference=reference,
            lifecycle_status=_resolve_status(
                latest_run,
                validation_record,
                final_decision,
                warnings,
            ),
            latest_pipeline_run_id=latest_run.pipeline_run_id,
            pipeline_run_count=len(runs),
            supplier_count=latest_run.supplier_count,
            best_supplier_name=latest_run.best_supplier_name,
            validation_id=latest_run.validation_id,
            validation_status=(
                validation_record.status.value if validation_record is not None else None
            ),
            final_decision_id=(
                final_decision.decision_id if final_decision is not None else None
            ),
            final_decision_status=(
                final_decision.decision_status.value
                if final_decision is not None
                else None
            ),
            selected_supplier_name=(
                final_decision.selected_supplier_name
                if final_decision is not None
                else None
            ),
            created_at=min(run.created_at for run in runs),
            updated_at=max(run.updated_at for run in runs),
            warnings=warnings,
        )
        events = []
        for run in runs:
            events.extend(
                supplier_pipeline_event_to_dict(event)
                for event in self._pipeline_repository.get_events(run.pipeline_run_id)
            )
        return TenderLifecycleTrace(
            summary=summary,
            pipeline_runs=[supplier_pipeline_run_to_dict(run) for run in runs],
            pipeline_events=events,
            ranking_snapshot=latest_run.ranking_snapshot,
            award_recommendation_snapshot=latest_run.award_recommendation_snapshot,
            validation_record=(
                record_to_dict(validation_record)
                if validation_record is not None
                else None
            ),
            final_decision=(
                award_decision_to_dict(final_decision)
                if final_decision is not None
                else None
            ),
        )

    def _decision_for_run_or_tender(
        self,
        latest_run: SupplierPipelineRun,
        tender_reference: str,
    ) -> AwardDecisionRecord | None:
        decision = self._award_repository.get_by_pipeline_run_id(
            latest_run.pipeline_run_id
        )
        if decision is not None:
            return decision
        return self._award_repository.get_latest_by_tender_reference(tender_reference)


def tender_lifecycle_summary_to_dict(
    summary: TenderLifecycleSummary,
) -> dict[str, Any]:
    """Convert a lifecycle summary into a JSON-friendly dictionary."""

    data = asdict(summary)
    data["lifecycle_status"] = summary.lifecycle_status.value
    return data


def tender_lifecycle_trace_to_dict(trace: TenderLifecycleTrace) -> dict[str, Any]:
    """Convert a lifecycle trace into a JSON-friendly dictionary."""

    return {
        "summary": tender_lifecycle_summary_to_dict(trace.summary),
        "pipeline_runs": trace.pipeline_runs,
        "pipeline_events": trace.pipeline_events,
        "ranking_snapshot": trace.ranking_snapshot,
        "award_recommendation_snapshot": trace.award_recommendation_snapshot,
        "validation_record": trace.validation_record,
        "final_decision": trace.final_decision,
    }


def _validate_tender_reference(tender_reference: str) -> str:
    reference = tender_reference.strip()
    if not reference:
        raise InvalidTenderReferenceError("tender_reference must not be empty.")
    return reference


def _load_validation(
    validation_service: ValidationService,
    validation_id: str | None,
) -> ValidationRecord | None:
    if not validation_id:
        return None
    try:
        return validation_service.get_validation_record(validation_id)
    except ValidationRecordNotFoundError:
        return None


def _resolve_status(
    latest_run: SupplierPipelineRun,
    validation_record: ValidationRecord | None,
    final_decision: AwardDecisionRecord | None,
    warnings: list[str],
) -> TenderLifecycleStatus:
    if latest_run.status is SupplierPipelineRunStatus.FAILED:
        return TenderLifecycleStatus.FAILED
    if latest_run.status is SupplierPipelineRunStatus.STARTED:
        return TenderLifecycleStatus.INTAKE_STARTED
    if final_decision is not None:
        return _status_from_final_decision(final_decision)
    if validation_record is not None:
        if validation_record.status is ValidationStatus.PENDING:
            return TenderLifecycleStatus.PENDING_VALIDATION
        if validation_record.status is ValidationStatus.CHANGES_REQUESTED:
            return TenderLifecycleStatus.CHANGES_REQUESTED
        if validation_record.status is ValidationStatus.REJECTED:
            return TenderLifecycleStatus.VALIDATION_REJECTED
        if validation_record.status is ValidationStatus.APPROVED:
            return TenderLifecycleStatus.APPROVED_FOR_DECISION
    if latest_run.supplier_count == 0:
        return TenderLifecycleStatus.RESPONSES_RECEIVED
    if latest_run.ranking_snapshot:
        return TenderLifecycleStatus.RECOMMENDATION_READY
    if latest_run.detected_submission_count > 0:
        return TenderLifecycleStatus.EVALUATED
    if warnings:
        return TenderLifecycleStatus.RESPONSES_RECEIVED
    return TenderLifecycleStatus.RESPONSES_RECEIVED


def _status_from_final_decision(
    decision: AwardDecisionRecord,
) -> TenderLifecycleStatus:
    if decision.decision_status is AwardDecisionStatus.AWARDED:
        return TenderLifecycleStatus.AWARDED
    if decision.decision_status is AwardDecisionStatus.NEGOTIATION_REQUIRED:
        return TenderLifecycleStatus.NEGOTIATION_REQUIRED
    if decision.decision_status is AwardDecisionStatus.TENDER_RELAUNCHED:
        return TenderLifecycleStatus.TENDER_RELAUNCHED
    if decision.decision_status is AwardDecisionStatus.CANCELLED:
        return TenderLifecycleStatus.CANCELLED
    return TenderLifecycleStatus.VALIDATION_REJECTED


def _warnings(
    latest_run: SupplierPipelineRun,
    validation_record: ValidationRecord | None,
    final_decision: AwardDecisionRecord | None,
) -> list[str]:
    warnings: list[str] = []
    if latest_run.validation_id and validation_record is None:
        warnings.append("validation_record_missing")
    if (
        final_decision is not None
        and final_decision.pipeline_run_id
        and final_decision.pipeline_run_id != latest_run.pipeline_run_id
    ):
        warnings.append("final_decision_linked_to_non_latest_pipeline_run")
    if latest_run.status is SupplierPipelineRunStatus.COMPLETED and (
        latest_run.ranking_snapshot is None
    ):
        warnings.append("completed_pipeline_without_ranking_snapshot")
    return warnings
