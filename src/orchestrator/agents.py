"""Agent wrappers for the central EVA orchestrator."""

from __future__ import annotations

import hashlib
import uuid
from dataclasses import replace
from datetime import UTC, datetime
from typing import Any, Protocol

from src.ai_brain.models import AISpecificationRunStatus
from src.procurement.models import ProcurementSessionStatus
from src.supplier_pipeline import (
    SupplierPipelineEvent,
    SupplierPipelineRun,
    SupplierPipelineRunStatus,
)
from src.validation import (
    ValidationRecord,
    ValidationRecordNotFoundError,
    ValidationRequest,
    ValidationService,
)

from .shared_state import EVASharedState, EVAWorkflowStatus


class EVACentralAgent(Protocol):
    """Thin orchestration wrapper around existing EVA services."""

    name: str

    def execute(self, state: EVASharedState) -> EVASharedState:
        """Run the agent idempotently and return updated shared state."""


class ReferenceAgent:
    """No-op agent for stages whose work is already handled by existing services."""

    def __init__(self, name: str, warning: str | None = None) -> None:
        self.name = name
        self._warning = warning

    def execute(self, state: EVASharedState) -> EVASharedState:
        if self._warning and self._warning not in state.warnings:
            return replace(state, warnings=[*state.warnings, self._warning])
        return state


class NeedAnalysisAgent:
    """Synchronize workflow state from the persisted Procurement Assistant session."""

    name = "need_analysis_agent"

    def __init__(self, procurement_session_service: Any | None = None) -> None:
        self._service = procurement_session_service

    def execute(self, state: EVASharedState) -> EVASharedState:
        session_id = state.procurement_project_id or state.metadata.get("session_id")
        if not session_id or self._service is None:
            return state
        session = self._service.get_session(session_id)
        metadata = {
            **state.metadata,
            "procurement_session_revision": session.revision_number,
            "procurement_readiness": session.readiness,
            "procurement_generation_allowed": session.generation_allowed,
            "procurement_category": session.procurement_category,
            "procurement_complexity": session.procurement_complexity,
        }
        warnings = list(state.warnings)
        if not session.generation_allowed:
            warnings = _add_once(
                warnings,
                "Procurement discovery is not ready for specification generation.",
            )
        return replace(
            state,
            procurement_project_id=session.session_id,
            request_id=session.session_id,
            need_profile_id=f"procurement-session:{session.session_id}:rev:{session.revision_number}",
            tender_reference=state.tender_reference or session.tender_reference,
            metadata=metadata,
            warnings=warnings,
        )


class KnowledgeRetrievalAgent:
    """Synchronize lightweight retrieval/evidence references from procurement memory."""

    name = "knowledge_retrieval_agent"

    def __init__(self, procurement_session_service: Any | None = None) -> None:
        self._service = procurement_session_service

    def execute(self, state: EVASharedState) -> EVASharedState:
        if not state.procurement_project_id or self._service is None:
            return state
        session = self._service.get_session(state.procurement_project_id)
        evidence_ids = [item.evidence_id for item in session.evidence[-20:]]
        metadata = {
            **state.metadata,
            "retrieval_source_ids": [item.source_id for item in session.evidence[-20:]],
            "retrieval_evidence_ids": evidence_ids,
        }
        return replace(state, audit_trace_ids=_dedupe([*state.audit_trace_ids, *evidence_ids]), metadata=metadata)


class SpecificationDraftingAgent:
    """Generate or reuse the canonical AI specification for a procurement session."""

    name = "specification_drafting_agent"

    def __init__(
        self,
        *,
        procurement_session_service: Any | None = None,
        specification_service: Any | None = None,
        specification_repository: Any | None = None,
    ) -> None:
        self._session_service = procurement_session_service
        self._specification_service = specification_service
        self._specification_repository = specification_repository

    def execute(self, state: EVASharedState) -> EVASharedState:
        if state.specification_document_id:
            return state
        if not state.procurement_project_id:
            return state
        if self._session_service is None or self._specification_service is None:
            return replace(
                state,
                warnings=_add_once(
                    state.warnings,
                    "Specification generation service is unavailable; using existing workflow references only.",
                ),
            )
        session = self._session_service.get_session(state.procurement_project_id)
        if not session.generation_allowed:
            return replace(
                state,
                status=EVAWorkflowStatus.BLOCKED,
                warnings=_add_once(
                    state.warnings,
                    "Procurement discovery is incomplete; specification generation is blocked.",
                ),
                metadata={
                    **state.metadata,
                    "procurement_generation_allowed": False,
                    "procurement_blocking_reasons": [
                        blocker.model_dump(mode="json")
                        for blocker in session.generation_gate.blocking_reasons
                    ],
                },
            )
        generation_id = _specification_id_for_session(session)
        existing = (
            self._specification_repository.get_run(generation_id)
            if self._specification_repository is not None
            else None
        )
        # An unfinished document keeps its written sections: only the others are written.
        if existing is None or existing.status in {
            AISpecificationRunStatus.FAILED,
            AISpecificationRunStatus.IN_PROGRESS,
        }:
            self._specification_service.generate_specification(
                session,
                generation_id=generation_id,
            )
        return replace(
            state,
            specification_document_id=generation_id,
            requirements_id=f"procurement-session:{session.session_id}:requirements:rev:{session.revision_number}",
            tender_reference=state.tender_reference or session.tender_reference,
            metadata={
                **state.metadata,
                "specification_generation_id": generation_id,
                "specification_session_revision": session.revision_number,
            },
        )


class TenderSupportAgent:
    """Validate that the workflow points at the canonical Tender Registry record."""

    name = "tender_support_agent"

    def __init__(
        self,
        tender_repository: Any | None = None,
        *,
        procurement_session_service: Any | None = None,
        specification_repository: Any | None = None,
        action_service: Any | None = None,
    ) -> None:
        self._tender_repository = tender_repository
        self._session_service = procurement_session_service
        self._specification_repository = specification_repository
        self._action_service = action_service

    def execute(self, state: EVASharedState) -> EVASharedState:
        if not state.tender_reference:
            return replace(
                state,
                status=EVAWorkflowStatus.BLOCKED,
                warnings=_add_once(state.warnings, "Tender reference is required before mailbox intake."),
            )
        if self._tender_repository is None:
            return state
        tender_exists = (
            self._tender_repository.count_runs(tender_reference=state.tender_reference)
            > 0
        )
        generated = state.procurement_project_id and state.specification_document_id
        if generated and (not tender_exists or self._is_partly_saved(state)):
            self._persist_generated_tender(state)
            tender_exists = (
                self._tender_repository.count_runs(tender_reference=state.tender_reference)
                > 0
            )
        if not tender_exists:
            return replace(
                state,
                status=EVAWorkflowStatus.BLOCKED,
                warnings=_add_once(state.warnings, "Tender reference is not present in the Tender Registry."),
            )
        return state

    def _is_partly_saved(self, state: EVASharedState) -> bool:
        """Say whether a stop left the tender of this workflow without its events."""

        run_id = _generated_tender_pipeline_run_id(state)
        return (
            self._tender_repository.get_run(run_id) is not None
            and len(self._tender_repository.get_events(run_id)) < 2
        )

    def _persist_generated_tender(self, state: EVASharedState) -> None:
        session = (
            self._session_service.get_session(state.procurement_project_id)
            if self._session_service is not None
            else None
        )
        specification = (
            self._specification_repository.get_run(state.specification_document_id)
            if self._specification_repository is not None
            else None
        )
        pipeline_run_id = _generated_tender_pipeline_run_id(state)
        now = _utc_now()
        existing = self._tender_repository.get_run(pipeline_run_id)
        run = existing or SupplierPipelineRun(
            pipeline_run_id=pipeline_run_id,
            email_count=0,
            procurement_email_count=0,
            detected_submission_count=0,
            ignored_email_count=0,
            supplier_count=0,
            best_supplier_name=None,
            best_supplier_email=None,
            tender_reference=state.tender_reference,
            ranking_snapshot=None,
            award_recommendation_snapshot=None,
            validation_requested=False,
            validation_id=None,
            status=SupplierPipelineRunStatus.COMPLETED,
            error_type=None,
            error_message=None,
            created_at=now,
            updated_at=now,
        )
        if existing is None:
            self._tender_repository.save_run(run)
        saved = {event.sequence for event in self._tender_repository.get_events(pipeline_run_id)}
        if 1 not in saved:
            self._event(
                pipeline_run_id,
                1,
                "generated_tender_saved",
                {
                    "tender_reference": state.tender_reference,
                    "title": _session_title(session),
                    "procurement_project_id": state.procurement_project_id,
                    "specification_document_id": state.specification_document_id,
                    "evaluation_matrix": state.metadata.get("evaluation_matrix"),
                    "metadata": {
                        "workflow_id": state.workflow_id,
                        "source": "central_eva_orchestrator",
                    },
                },
            )
        if 2 not in saved:
            self._event(
                pipeline_run_id,
                2,
                "generated_specification_snapshot",
                {
                    "procurement_request": _session_snapshot(session),
                    "specification": _specification_snapshot(specification),
                },
            )
        if len(saved) < 2 and self._action_service is not None:
            self._action_service.sync_generated_actions()

    def _event(
        self,
        pipeline_run_id: str,
        sequence: int,
        event_type: str,
        payload: dict[str, Any],
    ) -> None:
        self._tender_repository.save_event(
            SupplierPipelineEvent(
                event_id=f"{pipeline_run_id}:event:{sequence}:{event_type}",
                pipeline_run_id=pipeline_run_id,
                event_type=event_type,
                created_at=_utc_now(),
                sequence=sequence,
                payload=payload,
            )
        )


class MailboxIntakeAgent:
    """Reuse the existing Gmail inbox-processing service when requested."""

    name = "mailbox_intake_agent"

    def __init__(
        self,
        gmail_processing_service: Any | None = None,
        processing_repository: Any | None = None,
    ) -> None:
        self._gmail_processing_service = gmail_processing_service
        self._processing_repository = processing_repository

    def execute(self, state: EVASharedState) -> EVASharedState:
        processing_run_id = state.gmail_processing_run_id or _clean_optional(
            state.metadata.get("gmail_processing_run_id")
        )
        if processing_run_id:
            run = (
                self._processing_repository.get_run(processing_run_id)
                if self._processing_repository is not None
                else None
            )
            hydrated = replace(state, gmail_processing_run_id=processing_run_id)
            return _state_from_gmail_run(hydrated, run) if run is not None else hydrated
        request = state.metadata.get("gmail_processing_request")
        if not request or self._gmail_processing_service is None:
            return state
        run = self._gmail_processing_service.process(request)
        return _state_from_gmail_run(replace(state, gmail_processing_run_id=run.processing_run_id), run)


class SupplierResponseExtractionAgent:
    """Inspect persisted Gmail responses for unresolved tender assignment state."""

    name = "supplier_response_extraction_agent"

    def __init__(self, response_repository: Any | None = None) -> None:
        self._response_repository = response_repository

    def execute(self, state: EVASharedState) -> EVASharedState:
        unresolved: list[str] = []
        resolved: list[str] = []
        tender_reference = state.tender_reference
        if self._response_repository is not None:
            for response_id in state.supplier_response_ids:
                response = self._response_repository.get_response(response_id)
                if response is not None and getattr(response, "requires_human_tender_assignment", False):
                    unresolved.append(response_id)
                elif response is not None:
                    resolved.append(response_id)
                    tender_reference = tender_reference or getattr(response, "resolved_tender_reference", None)
        else:
            unresolved = list(state.unresolved_supplier_response_ids)
        if unresolved:
            return replace(
                state,
                unresolved_supplier_response_ids=_dedupe(unresolved),
                status=EVAWorkflowStatus.AWAITING_TENDER_ASSIGNMENT,
            )
        return replace(
            state,
            tender_reference=tender_reference,
            supplier_response_ids=_dedupe([*state.supplier_response_ids, *resolved]),
            unresolved_supplier_response_ids=[],
        )


class SupplierEvaluationAgent:
    """Gate supplier evaluation on resolved tenders and tender-specific matrix data."""

    name = "supplier_evaluation_agent"

    def __init__(
        self,
        *,
        tender_resolution_service: Any | None = None,
        response_repository: Any | None = None,
        evaluation_service: Any | None = None,
        evaluation_repository: Any | None = None,
    ) -> None:
        self._tender_resolution_service = tender_resolution_service
        self._response_repository = response_repository
        self._evaluation_service = evaluation_service
        self._evaluation_repository = evaluation_repository

    def execute(self, state: EVASharedState) -> EVASharedState:
        if not state.tender_reference:
            return replace(state, status=EVAWorkflowStatus.AWAITING_TENDER_ASSIGNMENT)
        matrix = (
            self._tender_resolution_service.get_evaluation_matrix(state.tender_reference)
            if self._tender_resolution_service is not None
            else state.metadata.get("evaluation_matrix")
        )
        if not isinstance(matrix, dict) or not matrix:
            return replace(state, status=EVAWorkflowStatus.AWAITING_EVALUATION_MATRIX)
        if not (
            self._response_repository
            and self._evaluation_service
            and self._evaluation_repository
            and state.supplier_response_ids
        ):
            return state
        evaluation_ids: list[str] = list(state.evaluation_ids)
        for response_id in state.supplier_response_ids:
            existing = (
                self._evaluation_repository.get_latest_for_response(response_id)
                if hasattr(self._evaluation_repository, "get_latest_for_response")
                else None
            )
            if existing is not None:
                evaluation_ids.append(existing.evaluation_id)
                continue
            response = self._response_repository.get_response(response_id)
            if response is None or getattr(response, "requires_human_tender_assignment", False):
                continue
            evaluation = self._evaluation_service.evaluate(response, matrix)
            persisted = self._evaluation_repository.save_evaluation(evaluation)
            evaluation_ids.append(persisted.evaluation_id)
        return replace(state, evaluation_ids=_dedupe([*state.evaluation_ids, *evaluation_ids]))


class SupplierComparisonAgent:
    """Reuse deterministic Gmail supplier comparison when enough evaluations exist."""

    name = "supplier_comparison_agent"

    def __init__(
        self,
        *,
        comparison_service: Any | None = None,
        evaluation_repository: Any | None = None,
        comparison_repository: Any | None = None,
    ) -> None:
        self._comparison_service = comparison_service
        self._evaluation_repository = evaluation_repository
        self._comparison_repository = comparison_repository

    def execute(self, state: EVASharedState) -> EVASharedState:
        comparison_id = state.comparison_id
        if (
            comparison_id is None
            and len(state.evaluation_ids) >= 2
            and self._comparison_service
            and self._comparison_repository
            and self._evaluation_repository
        ):
            evaluations = _load_evaluations(self._evaluation_repository, state.evaluation_ids)
            existing = _latest_matching_comparison(
                self._comparison_repository,
                state.tender_reference,
                [item.evaluation_id for item in evaluations],
            )
            if existing is not None:
                return replace(state, comparison_id=existing.comparison_id)
            comparison = self._comparison_service.compare(
                evaluations,
                tender_reference=state.tender_reference,
            )
            comparison = self._comparison_repository.save_comparison(comparison)
            comparison_id = comparison.comparison_id
        return replace(state, comparison_id=comparison_id)


class RecommendationAgent:
    """Reuse deterministic recommendation support where available."""

    name = "recommendation_agent"

    def __init__(
        self,
        *,
        comparison_service: Any | None = None,
        recommendation_service: Any | None = None,
        evaluation_repository: Any | None = None,
        comparison_repository: Any | None = None,
        recommendation_repository: Any | None = None,
    ) -> None:
        self._comparison_service = comparison_service
        self._recommendation_service = recommendation_service
        self._evaluation_repository = evaluation_repository
        self._comparison_repository = comparison_repository
        self._recommendation_repository = recommendation_repository

    def execute(self, state: EVASharedState) -> EVASharedState:
        if not state.evaluation_ids:
            return replace(
                state,
                status=EVAWorkflowStatus.BLOCKED,
                warnings=_add_once(
                    state.warnings,
                    "No valid supplier evaluations are available for recommendation.",
                ),
            )
        comparison_id = state.comparison_id
        comparison = (
            self._comparison_repository.get_comparison(comparison_id)
            if comparison_id and self._comparison_repository is not None
            else None
        )
        evaluations = self._load_evaluations(state.evaluation_ids)
        if comparison is None and evaluations and self._comparison_service and self._comparison_repository:
            comparison = self._comparison_service.compare(
                evaluations,
                tender_reference=state.tender_reference,
            )
            comparison = self._comparison_repository.save_comparison(comparison)
            comparison_id = comparison.comparison_id
        recommendation_id = state.recommendation_id
        if recommendation_id is None and comparison is not None and self._recommendation_repository:
            existing = self._recommendation_repository.get_by_comparison_id(comparison.comparison_id)
            if existing is not None:
                recommendation_id = existing.recommendation_id
        if (
            recommendation_id is None
            and comparison is not None
            and self._recommendation_service
            and self._recommendation_repository
        ):
            recommendation = self._recommendation_service.recommend(comparison, evaluations)
            recommendation = self._recommendation_repository.save_recommendation(recommendation)
            recommendation_id = recommendation.recommendation_id
        return replace(
            state,
            comparison_id=comparison_id,
            recommendation_id=recommendation_id,
        )

    def _load_evaluations(self, evaluation_ids: list[str]) -> list[Any]:
        if self._evaluation_repository is None:
            return []
        return _load_evaluations(self._evaluation_repository, evaluation_ids)


class HumanValidationAgent:
    """Create or reuse an explicit human validation checkpoint."""

    name = "human_validation_agent"

    def __init__(self, validation_service: ValidationService | None = None) -> None:
        self._validation_service = validation_service

    def execute(self, state: EVASharedState) -> EVASharedState:
        if state.human_validation_status == "approved":
            return state
        if state.human_validation_id or self._validation_service is None:
            return replace(state, status=EVAWorkflowStatus.AWAITING_AWARD_VALIDATION)
        # The same workflow always has the same request, even if a stop came before
        # its number could be stored.
        validation_id = str(uuid.uuid5(uuid.NAMESPACE_URL, f"eva-workflow:{state.workflow_id}"))
        try:
            record = self._validation_service.get_validation_record(validation_id)
        except ValidationRecordNotFoundError:
            record = self._create_record(state, validation_id)
        return replace(
            state,
            human_validation_id=record.validation_id,
            human_validation_status=record.status.value,
            status=EVAWorkflowStatus.AWAITING_AWARD_VALIDATION,
        )

    def _create_record(self, state: EVASharedState, validation_id: str) -> ValidationRecord:
        target_id = state.recommendation_id or state.comparison_id or state.tender_reference or state.workflow_id
        return self._validation_service.create_validation_record(
            ValidationRequest(
                target_id=target_id,
                validation_type="eva_central_orchestration_checkpoint",
                requested_by=state.metadata.get("started_by"),
                summary="Human validation required before final supplier decision.",
                metadata={
                    "workflow_id": state.workflow_id,
                    "tender_reference": state.tender_reference,
                    "recommendation_id": state.recommendation_id,
                    "requested_by_user_id": state.metadata.get("started_by_user_id"),
                },
            ),
            validation_id=validation_id,
        )


class AuditAgent(ReferenceAgent):
    """Marker agent for traceability; persistence is owned by the orchestrator."""

    def __init__(self) -> None:
        super().__init__("audit_agent")


def _add_once(values: list[str], value: str) -> list[str]:
    if value in values:
        return values
    return [*values, value]


def _dedupe(values: list[str]) -> list[str]:
    result: list[str] = []
    seen: set[str] = set()
    for value in values:
        if value not in seen:
            seen.add(value)
            result.append(value)
    return result


def _load_evaluations(repository: Any, evaluation_ids: list[str]) -> list[Any]:
    return [
        evaluation
        for evaluation in (
            repository.get_evaluation(evaluation_id)
            for evaluation_id in evaluation_ids
        )
        if evaluation is not None
    ]


def _latest_matching_comparison(
    repository: Any,
    tender_reference: str | None,
    evaluation_ids: list[str],
) -> Any | None:
    if not hasattr(repository, "list_comparisons"):
        return None
    expected = sorted(evaluation_ids)
    for comparison in repository.list_comparisons(
        limit=10,
        offset=0,
        tender_reference=tender_reference,
    ):
        if sorted(getattr(comparison, "evaluation_ids", [])) == expected:
            return comparison
    return None


def _state_from_gmail_run(state: EVASharedState, run: Any) -> EVASharedState:
    response_ids = [
        item.response_id
        for item in getattr(run, "message_results", [])
        if getattr(item, "response_id", None)
    ]
    evaluation_ids = [
        item.evaluation_id
        for item in getattr(run, "message_results", [])
        if getattr(item, "evaluation_id", None)
    ]
    tender_reference = state.tender_reference
    comparison_id = state.comparison_id
    recommendation_id = state.recommendation_id
    for tender in getattr(run, "tender_results", []):
        tender_reference = tender_reference or getattr(tender, "tender_reference", None)
        comparison_id = comparison_id or getattr(tender, "comparison_id", None)
        recommendation_id = recommendation_id or getattr(tender, "recommendation_id", None)
        evaluation_ids.extend(getattr(tender, "evaluation_ids", []))
    return replace(
        state,
        tender_reference=tender_reference,
        supplier_response_ids=_dedupe([*state.supplier_response_ids, *response_ids]),
        evaluation_ids=_dedupe([*state.evaluation_ids, *evaluation_ids]),
        comparison_id=comparison_id,
        recommendation_id=recommendation_id,
    )


def _specification_id_for_session(session: Any) -> str:
    payload = {
        "session_id": session.session_id,
        "revision_number": session.revision_number,
        "tender_reference": session.tender_reference,
    }
    digest = hashlib.sha256(repr(sorted(payload.items())).encode("utf-8")).hexdigest()[:24]
    return f"EVA-SPEC-{digest}"


def _generated_tender_pipeline_run_id(state: EVASharedState) -> str:
    digest = hashlib.sha256(
        repr(
            sorted(
                {
                    "tender_reference": state.tender_reference,
                    "procurement_project_id": state.procurement_project_id,
                    "specification_document_id": state.specification_document_id,
                }.items()
            )
        ).encode("utf-8")
    ).hexdigest()[:24]
    return f"SPR-GENERATED-{digest}"


def _session_title(session: Any | None) -> str:
    if session is None:
        return "Generated procurement specification"
    answer = session.answered_questions.get("project_overview_primary")
    if answer and answer.value.strip():
        return answer.value.strip().splitlines()[0][:120]
    return session.tender_reference


def _clean_optional(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _session_snapshot(session: Any | None) -> dict[str, Any]:
    if session is None:
        return {}
    return {
        "session_id": session.session_id,
        "tender_reference": session.tender_reference,
        "revision_number": session.revision_number,
        "readiness": session.readiness,
        "procurement_category": session.procurement_category,
        "status": session.status.value if isinstance(session.status, ProcurementSessionStatus) else str(session.status),
    }


def _specification_snapshot(run: Any | None) -> dict[str, Any]:
    if run is None:
        return {}
    return {
        "generation_id": run.generation_id,
        "session_id": run.session_id,
        "tender_reference": run.tender_reference,
        "session_revision": run.session_revision,
        "status": run.status.value,
        "version_number": run.version_number,
        "overall_quality_score": run.overall_quality_score,
    }


def _utc_now() -> str:
    return datetime.now(UTC).isoformat()
