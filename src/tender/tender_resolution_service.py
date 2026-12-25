"""Deterministic tender resolution for supplier responses."""

from __future__ import annotations

import re
from dataclasses import replace
from datetime import UTC, datetime
from typing import Any, Protocol

from src.tender.models import TenderResolutionResult, TenderResolutionStatus


class TenderResolutionError(RuntimeError):
    """Raised when tender resolution or assignment cannot complete safely."""


class TenderMetadataRepository(Protocol):
    """Canonical Tender Registry read boundary backed by supplier pipeline runs."""

    def count_runs(self, *, tender_reference: str | None = None, **filters: Any) -> int:
        """Count persisted tender pipeline runs."""

    def list_distinct_tender_references(
        self,
        limit: int,
        offset: int,
        *,
        search: str | None = None,
    ) -> list[str]:
        """List known tender references."""

    def list_runs_by_tender_reference_newest(self, tender_reference: str) -> list[Any]:
        """Return the pipeline runs of a tender, newest first."""

    def get_events(self, pipeline_run_id: str) -> list[Any]:
        """Return events for a supplier pipeline run."""

    def save_event(self, event: Any) -> None:
        """Persist an audit event."""


class TenderResolutionService:
    """Resolve Gmail supplier responses to existing EVA tender references."""

    def __init__(self, repository: TenderMetadataRepository) -> None:
        self.repository = repository

    def resolve(
        self,
        *,
        tender_reference: str | None,
        subject: str | None = None,
        quotation_reference: str | None = None,
    ) -> TenderResolutionResult:
        """Resolve a supplier response using trusted deterministic tender evidence."""

        explicit = _normalize_reference(tender_reference)
        if explicit:
            if self._exists(explicit):
                return TenderResolutionResult(
                    status=TenderResolutionStatus.RESOLVED,
                    tender_reference=explicit,
                    evidence=["explicit_tender_reference"],
                )
            candidates = self._candidates(explicit)
            if len(candidates) == 1:
                return TenderResolutionResult(
                    status=TenderResolutionStatus.RESOLVED,
                    tender_reference=candidates[0],
                    evidence=["explicit_tender_reference_partial_match"],
                    warnings=[
                        "Tender reference was normalized from supplier evidence to an existing tender."
                    ],
                    candidate_tender_references=candidates,
                )
            if len(candidates) > 1:
                return TenderResolutionResult(
                    status=TenderResolutionStatus.AMBIGUOUS,
                    tender_reference=None,
                    evidence=["explicit_tender_reference_partial_match"],
                    warnings=["Multiple existing tenders matched the supplier reference."],
                    candidate_tender_references=candidates,
                )
            return TenderResolutionResult(
                status=TenderResolutionStatus.UNRESOLVED,
                tender_reference=None,
                evidence=["explicit_tender_reference"],
                warnings=["Supplier referenced a tender that is not present in the VERA Tender Registry."],
                candidate_tender_references=[],
            )

        text = " ".join(item for item in [subject, quotation_reference] if item)
        discovered = _reference_tokens(text)
        matched: list[str] = []
        evidence: list[str] = []
        for token in discovered:
            if self._exists(token):
                matched.append(token)
                evidence.append("subject_or_quotation_reference")
        matched = _dedupe(matched)
        if len(matched) == 1:
            return TenderResolutionResult(
                status=TenderResolutionStatus.RESOLVED,
                tender_reference=matched[0],
                evidence=_dedupe(evidence),
            )
        if len(matched) > 1:
            return TenderResolutionResult(
                status=TenderResolutionStatus.AMBIGUOUS,
                tender_reference=None,
                evidence=_dedupe(evidence),
                warnings=["Multiple existing tenders were detected in supplier evidence."],
                candidate_tender_references=matched,
            )
        return TenderResolutionResult(
            status=TenderResolutionStatus.UNRESOLVED,
            tender_reference=None,
            evidence=[],
            warnings=["No existing VERA tender could be resolved from supplier evidence."],
        )

    def get_evaluation_matrix(self, tender_reference: str) -> dict[str, Any] | None:
        """Return tender-specific evaluation matrix parameters when available."""

        # The offers received by email add runs that do not repeat the matrix.
        for run in self.repository.list_runs_by_tender_reference_newest(tender_reference):
            for event in reversed(self.repository.get_events(run.pipeline_run_id)):
                payload = getattr(event, "payload", {})
                if not isinstance(payload, dict):
                    continue
                matrix = _matrix_from_payload(payload)
                if matrix:
                    return matrix
        return None

    def assign_response(
        self,
        response: Any,
        *,
        tender_reference: str,
        assigned_by: str,
        reason: str | None = None,
    ) -> tuple[Any, TenderResolutionResult]:
        """Return a response copy manually assigned to an existing tender."""

        normalized = _normalize_reference(tender_reference)
        if not normalized:
            raise TenderResolutionError("tender_reference is required.")
        if not assigned_by or not assigned_by.strip():
            raise TenderResolutionError("assigned_by is required.")
        if not self._exists(normalized):
            raise TenderResolutionError("Tender reference does not exist.")
        assigned_at = datetime.now(UTC).isoformat()
        result = TenderResolutionResult(
            status=TenderResolutionStatus.RESOLVED,
            tender_reference=normalized,
            evidence=["manual_assignment"],
            warnings=list(getattr(response, "tender_resolution_warnings", [])),
            candidate_tender_references=list(getattr(response, "candidate_tender_references", [])),
            manually_assigned=True,
            assigned_by=assigned_by.strip(),
            assigned_at=assigned_at,
        )
        fields = list(getattr(response, "extracted_fields", []))
        fields = _upsert_field(fields, "tender_reference", normalized)
        previous_warnings = list(getattr(response, "warnings", []))
        assignment_warning = f"Supplier response was manually assigned to tender {normalized}."
        if reason:
            assignment_warning = f"{assignment_warning} Reason: {reason.strip()}"
        assignment_history = _assignment_history(response)
        updated = replace(
            response,
            extracted_fields=fields,
            missing_fields=[item for item in response.missing_fields if item != "tender_reference"],
            warnings=_dedupe([*previous_warnings, assignment_warning]),
            tender_resolution_status=result.status.value,
            resolved_tender_reference=normalized,
            tender_resolution_evidence=list(result.evidence),
            tender_resolution_warnings=list(result.warnings),
            candidate_tender_references=list(result.candidate_tender_references),
            requires_human_tender_assignment=False,
            manual_assignment={
                "assigned_by": assigned_by.strip(),
                "assigned_at": assigned_at,
                "reason": reason,
                "previous_resolution_status": getattr(response, "tender_resolution_status", None),
                "previous_resolved_tender_reference": getattr(response, "resolved_tender_reference", None),
                "assignment_history": assignment_history,
            },
        )
        return updated, result

    def _exists(self, tender_reference: str) -> bool:
        return self.repository.count_runs(tender_reference=tender_reference) > 0

    def _candidates(self, tender_reference: str) -> list[str]:
        return sorted(
            self.repository.list_distinct_tender_references(
                limit=20,
                offset=0,
                search=tender_reference,
            )
        )


def tender_resolution_result_to_dict(result: TenderResolutionResult) -> dict[str, Any]:
    """Serialize tender resolution metadata."""

    return {
        "status": result.status.value,
        "tender_reference": result.tender_reference,
        "evidence": list(result.evidence),
        "warnings": list(result.warnings),
        "candidate_tender_references": list(result.candidate_tender_references),
        "manually_assigned": result.manually_assigned,
        "assigned_by": result.assigned_by,
        "assigned_at": result.assigned_at,
    }


def _matrix_from_payload(payload: dict[str, Any]) -> dict[str, Any] | None:
    for key in ("evaluation_matrix", "matrix"):
        value = payload.get(key)
        if isinstance(value, dict) and value:
            return dict(value)
    metadata = payload.get("metadata")
    if isinstance(metadata, dict):
        matrix = metadata.get("evaluation_matrix")
        if isinstance(matrix, dict) and matrix:
            return dict(matrix)
    procurement_request = payload.get("procurement_request")
    if isinstance(procurement_request, dict):
        matrix = procurement_request.get("evaluation_matrix")
        if isinstance(matrix, dict) and matrix:
            return dict(matrix)
    specification = payload.get("specification")
    if isinstance(specification, dict):
        matrix = specification.get("evaluation_matrix")
        if isinstance(matrix, dict) and matrix:
            return dict(matrix)
    return None


def _upsert_field(fields: list[Any], field_name: str, value: Any) -> list[Any]:
    from src.integrations.gmail.models import GmailSupplierResponseField

    result = [field for field in fields if getattr(field, "field", None) != field_name]
    result.append(
        GmailSupplierResponseField(
            field=field_name,
            value=value,
            confidence=1.0,
            source_type="manual_assignment",
            source_attachment_id=None,
            evidence="Human tender assignment",
        )
    )
    return result


def _assignment_history(response: Any) -> list[dict[str, Any]]:
    previous = getattr(response, "manual_assignment", None)
    if not isinstance(previous, dict):
        return []
    history = previous.get("assignment_history", [])
    result = [dict(item) for item in history if isinstance(item, dict)]
    previous_entry = {
        key: value
        for key, value in previous.items()
        if key != "assignment_history"
    }
    if previous_entry:
        result.append(previous_entry)
    return result


def _normalize_reference(value: str | None) -> str | None:
    if not isinstance(value, str):
        return None
    text = " ".join(value.strip().split()).upper()
    return text or None


def _reference_tokens(text: str) -> list[str]:
    return _dedupe(
        token.upper()
        for token in re.findall(r"\b(?:RFP|RFQ|AO|TENDER)[-_A-Z0-9]{2,}\b", text, flags=re.IGNORECASE)
    )


def _dedupe(values: list[str]) -> list[str]:
    result: list[str] = []
    seen: set[str] = set()
    for value in values:
        if value not in seen:
            seen.add(value)
            result.append(value)
    return result
