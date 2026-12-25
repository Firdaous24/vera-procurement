"""Central shared-state orchestrator for EVA's multi-agent architecture."""

from __future__ import annotations

import threading
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import replace
from datetime import UTC, datetime
from typing import Any, Protocol

from .agents import (
    AuditAgent,
    EVACentralAgent,
    HumanValidationAgent,
    KnowledgeRetrievalAgent,
    MailboxIntakeAgent,
    NeedAnalysisAgent,
    RecommendationAgent,
    SpecificationDraftingAgent,
    SupplierComparisonAgent,
    SupplierEvaluationAgent,
    SupplierResponseExtractionAgent,
    TenderSupportAgent,
)
from .shared_state import (
    EVAAgentExecutionEvent,
    EVASharedState,
    EVAWorkflowStage,
    EVAWorkflowStatus,
)


class EVAWorkflowNotFoundError(RuntimeError):
    """Raised when a central orchestration workflow cannot be found."""


class EVAWorkflowTransitionError(RuntimeError):
    """Raised when a requested workflow transition is not valid."""


class EVAWorkflowBusyError(EVAWorkflowTransitionError):
    """Raised when a workflow is already being executed by another request."""


class EVAWorkflowStageError(RuntimeError):
    """Raised when a stage failed. The workflow is stored and can be resumed."""

    def __init__(self, workflow_id: str, stage: EVAWorkflowStage) -> None:
        super().__init__(f"Workflow {workflow_id} failed at stage {stage.value}.")
        self.workflow_id = workflow_id
        self.stage = stage


class EVAWorkflowRepository(Protocol):
    """Persistence boundary for central EVA shared state and node events."""

    def save_state(self, state: EVASharedState) -> EVASharedState:
        """Persist state and return the canonical persisted state."""

    def get_state(self, workflow_id: str) -> EVASharedState | None:
        """Return one state by workflow ID."""

    def list_unfinished(self) -> list[EVASharedState]:
        """Return the states whose status says that a stage is running."""

    def save_event(self, event: EVAAgentExecutionEvent) -> None:
        """Persist one immutable execution event."""

    def get_events(self, workflow_id: str) -> list[EVAAgentExecutionEvent]:
        """Return ordered workflow events."""

    def next_sequence(self, workflow_id: str) -> int:
        """Return the next event sequence number."""


class CentralEVAOrchestrator:
    """Coordinate EVA agents using a persisted, resumable shared state."""

    def __init__(
        self,
        *,
        repository: EVAWorkflowRepository | None = None,
        agents: dict[EVAWorkflowStage, EVACentralAgent] | None = None,
        validation_service: Any | None = None,
    ) -> None:
        self.repository = repository
        self.agents = agents or default_agents()
        self.validation_service = validation_service or getattr(
            self.agents.get(EVAWorkflowStage.HUMAN_VALIDATION),
            "_validation_service",
            None,
        )

    def start(
        self,
        *,
        procurement_project_id: str | None = None,
        tender_reference: str | None = None,
        metadata: dict[str, Any] | None = None,
        run_until_checkpoint: bool = True,
    ) -> EVASharedState:
        """Start a workflow and optionally advance until a checkpoint or completion."""

        now = _utc_now()
        state = EVASharedState(
            workflow_id=f"EVA-WF-{uuid.uuid4().hex[:24]}",
            procurement_project_id=procurement_project_id,
            tender_reference=_clean_optional(tender_reference),
            metadata=dict(metadata or {}),
            current_stage=None,
            status=EVAWorkflowStatus.STARTED,
            created_at=now,
            updated_at=now,
        )
        state = self._save(state)
        if run_until_checkpoint:
            return self.run_until_checkpoint(state.workflow_id)
        return state

    def resume(
        self,
        workflow_id: str,
        *,
        updates: dict[str, Any] | None = None,
        human_action: dict[str, Any] | None = None,
    ) -> EVASharedState:
        """Resume a persisted workflow without restarting earlier completed stages.

        A failed or blocked workflow tries its stage again. An interrupted one
        goes on after the last completed stage.
        """

        self.get_state(workflow_id)
        with _executing(workflow_id):
            return self._resume(workflow_id, updates=updates, human_action=human_action)

    def interrupt_running_workflows(self) -> int:
        """Mark the workflows a stopped server left behind. Call it only at startup."""

        if self.repository is None:
            return 0
        interrupted = 0
        for state in self.repository.list_unfinished():
            if state.status is EVAWorkflowStatus.STARTED and not self.repository.get_events(
                state.workflow_id
            ):
                continue  # Created on purpose without being executed.
            state = self._save(
                replace(state, status=EVAWorkflowStatus.INTERRUPTED, updated_at=_utc_now())
            )
            self._event(
                state,
                agent_name="central_orchestrator",
                stage=state.current_stage.value if state.current_stage else "start",
                status="interrupted",
            )
            interrupted += 1
        return interrupted

    def _resume(
        self,
        workflow_id: str,
        *,
        updates: dict[str, Any] | None,
        human_action: dict[str, Any] | None,
    ) -> EVASharedState:
        state = self.get_state(workflow_id)
        if updates:
            state = self._apply_updates(state, updates)
            state = self._save(state)
        if human_action:
            self._event(
                state,
                agent_name="human_validation_agent",
                stage=state.current_stage.value if state.current_stage else "checkpoint",
                status="human_action",
                human_action=human_action,
            )
        if state.status is EVAWorkflowStatus.INTERRUPTED:
            self._save(replace(state, status=EVAWorkflowStatus.RUNNING, updated_at=_utc_now()))
        retried = _stage_to_retry(state)
        if retried is not None:
            # The events keep the errors and the warnings of the earlier attempt.
            state = self._execute_stage(replace(state, warnings=[], errors=[]), retried)
            if state.status in _STOP_STATUSES:
                return state
        return self._advance(state.workflow_id)

    def run_until_checkpoint(self, workflow_id: str) -> EVASharedState:
        """Advance the workflow through valid transitions until a stop state."""

        self.get_state(workflow_id)
        with _executing(workflow_id):
            return self._advance(workflow_id)

    def _advance(self, workflow_id: str) -> EVASharedState:
        state = self.get_state(workflow_id)
        for _index in range(30):
            state = self._refresh_validation_checkpoint(state)
            # What these two wait for is arranged elsewhere: look again.
            waiting = state.status in {
                EVAWorkflowStatus.AWAITING_TENDER_ASSIGNMENT,
                EVAWorkflowStatus.AWAITING_EVALUATION_MATRIX,
            }
            if state.status in _STOP_STATUSES and not waiting:
                return state
            next_stage = self._next_stage(state)
            if next_stage is None:
                return state
            state = self._execute_stage(state, next_stage)
            if state.status in _STOP_STATUSES:
                return state
        raise EVAWorkflowTransitionError("Workflow transition limit exceeded.")

    def get_state(self, workflow_id: str) -> EVASharedState:
        """Return persisted state or raise a clear not-found error."""

        if self.repository is None:
            raise EVAWorkflowNotFoundError(workflow_id)
        state = self.repository.get_state(workflow_id)
        if state is None:
            raise EVAWorkflowNotFoundError(workflow_id)
        return state

    def get_events(self, workflow_id: str) -> list[EVAAgentExecutionEvent]:
        """Return ordered agent execution events."""

        state = self.get_state(workflow_id)
        _ = state
        return self.repository.get_events(workflow_id) if self.repository else []

    def _execute_stage(
        self,
        state: EVASharedState,
        stage: EVAWorkflowStage,
    ) -> EVASharedState:
        agent = self.agents[stage]
        started = _utc_now()
        self._event(
            state,
            agent_name=agent.name,
            stage=stage.value,
            status="started",
            started_at=started,
        )
        input_refs = _state_refs(state)
        try:
            before_warnings = list(state.warnings)
            state = replace(
                state,
                current_stage=stage,
                status=EVAWorkflowStatus.RUNNING,
                updated_at=_utc_now(),
            )
            state = agent.execute(state)
            if state.status is EVAWorkflowStatus.RUNNING:
                state = replace(state, status=EVAWorkflowStatus.RUNNING)
            if stage is EVAWorkflowStage.COMPLETED:
                state = replace(state, status=EVAWorkflowStatus.COMPLETED)
            state = self._save(replace(state, updated_at=_utc_now()))
            self._event(
                state,
                agent_name=agent.name,
                stage=stage.value,
                status="completed",
                started_at=started,
                completed_at=_utc_now(),
                input_reference_ids=input_refs,
                output_reference_ids=_state_refs(state),
                warnings=[item for item in state.warnings if item not in before_warnings],
            )
            return state
        except Exception as exc:
            failed = replace(
                state,
                current_stage=stage,
                status=EVAWorkflowStatus.FAILED,
                errors=[*state.errors, type(exc).__name__],
                updated_at=_utc_now(),
            )
            failed = self._save(failed)
            self._event(
                failed,
                agent_name=agent.name,
                stage=stage.value,
                status="failed",
                started_at=started,
                completed_at=_utc_now(),
                input_reference_ids=input_refs,
                output_reference_ids=_state_refs(failed),
                errors=[type(exc).__name__],
            )
            raise EVAWorkflowStageError(state.workflow_id, stage) from exc

    def _next_stage(self, state: EVASharedState) -> EVAWorkflowStage | None:
        if state.status in {
            EVAWorkflowStatus.COMPLETED,
            EVAWorkflowStatus.BLOCKED,
            EVAWorkflowStatus.FAILED,
        }:
            return None
        if state.status is EVAWorkflowStatus.AWAITING_TENDER_ASSIGNMENT:
            return EVAWorkflowStage.SUPPLIER_RESPONSE_EXTRACTION
        if state.status is EVAWorkflowStatus.AWAITING_EVALUATION_MATRIX:
            if not self._has_usable_matrix(state):
                return None
            return EVAWorkflowStage.SUPPLIER_EVALUATION
        if state.status is EVAWorkflowStatus.AWAITING_AWARD_VALIDATION:
            return None
        if (
            state.current_stage is EVAWorkflowStage.HUMAN_VALIDATION
            and state.human_validation_status == "approved"
        ):
            return EVAWorkflowStage.COMPLETED
        if state.current_stage is None:
            return EVAWorkflowStage.NEED_ANALYSIS
        if state.current_stage is EVAWorkflowStage.NEED_ANALYSIS:
            return EVAWorkflowStage.KNOWLEDGE_RETRIEVAL
        if state.current_stage is EVAWorkflowStage.KNOWLEDGE_RETRIEVAL:
            return EVAWorkflowStage.SPECIFICATION_DRAFTING
        if state.current_stage is EVAWorkflowStage.SPECIFICATION_DRAFTING:
            return EVAWorkflowStage.TENDER_SUPPORT
        if state.current_stage is EVAWorkflowStage.TENDER_SUPPORT:
            return EVAWorkflowStage.MAILBOX_INTAKE
        if state.current_stage is EVAWorkflowStage.MAILBOX_INTAKE:
            return EVAWorkflowStage.SUPPLIER_RESPONSE_EXTRACTION
        if state.current_stage is EVAWorkflowStage.SUPPLIER_RESPONSE_EXTRACTION:
            if state.unresolved_supplier_response_ids:
                return None
            return EVAWorkflowStage.SUPPLIER_EVALUATION
        if state.current_stage is EVAWorkflowStage.SUPPLIER_EVALUATION:
            if len(state.evaluation_ids) >= 2:
                return EVAWorkflowStage.SUPPLIER_COMPARISON
            return EVAWorkflowStage.RECOMMENDATION
        if state.current_stage is EVAWorkflowStage.SUPPLIER_COMPARISON:
            return EVAWorkflowStage.RECOMMENDATION
        if state.current_stage is EVAWorkflowStage.RECOMMENDATION:
            return EVAWorkflowStage.HUMAN_VALIDATION
        if state.current_stage is EVAWorkflowStage.HUMAN_VALIDATION:
            return None
        if state.current_stage is EVAWorkflowStage.COMPLETED:
            return None
        return None

    def _has_usable_matrix(self, state: EVASharedState) -> bool:
        if not state.tender_reference:
            return False
        agent = self.agents.get(EVAWorkflowStage.SUPPLIER_EVALUATION)
        resolver = getattr(agent, "_tender_resolution_service", None)
        if resolver is not None:
            matrix = resolver.get_evaluation_matrix(state.tender_reference)
            return isinstance(matrix, dict) and bool(matrix)
        matrix = state.metadata.get("evaluation_matrix")
        return isinstance(matrix, dict) and bool(matrix)

    def _apply_updates(
        self,
        state: EVASharedState,
        updates: dict[str, Any],
    ) -> EVASharedState:
        allowed = {
            "metadata",
            "warnings",
            "errors",
            "audit_trace_ids",
        }
        clean = {key: value for key, value in updates.items() if key in allowed}
        if "metadata" in clean:
            clean["metadata"] = {**state.metadata, **dict(clean["metadata"])}
        return replace(state, **clean, updated_at=_utc_now())

    def _refresh_validation_checkpoint(self, state: EVASharedState) -> EVASharedState:
        if not _is_validation_checkpoint(state):
            return state
        if not state.human_validation_id:
            return replace(state, status=EVAWorkflowStatus.AWAITING_AWARD_VALIDATION)
        if self.validation_service is None:
            return self._block(
                state,
                "Validation service is unavailable; workflow cannot verify approval.",
            )
        try:
            record = self.validation_service.get_validation_record(state.human_validation_id)
        except Exception:
            return self._block(
                state,
                "Human validation record is missing; workflow cannot continue.",
            )
        if record.request.metadata.get("workflow_id") not in {None, state.workflow_id}:
            return self._block(
                state,
                "Human validation record does not belong to this workflow.",
            )
        status = record.status.value
        if status == "approved":
            return self._save(
                replace(
                    state,
                    human_validation_status=status,
                    status=EVAWorkflowStatus.RUNNING,
                    updated_at=_utc_now(),
                )
            )
        if status == "pending":
            return self._save(
                replace(
                    state,
                    human_validation_status=status,
                    status=EVAWorkflowStatus.AWAITING_AWARD_VALIDATION,
                    updated_at=_utc_now(),
                )
            )
        return self._block(
            replace(state, human_validation_status=status),
            f"Human validation status is {status}; workflow cannot complete.",
        )

    def _block(self, state: EVASharedState, warning: str) -> EVASharedState:
        warnings = list(state.warnings)
        if warning not in warnings:
            warnings.append(warning)
        blocked = replace(
            state,
            status=EVAWorkflowStatus.BLOCKED,
            warnings=warnings,
            updated_at=_utc_now(),
        )
        return self._save(blocked)

    def _save(self, state: EVASharedState) -> EVASharedState:
        if self.repository is None:
            return state
        return self.repository.save_state(state)

    def _event(
        self,
        state: EVASharedState,
        *,
        agent_name: str,
        stage: str,
        status: str,
        started_at: str | None = None,
        completed_at: str | None = None,
        input_reference_ids: dict[str, Any] | None = None,
        output_reference_ids: dict[str, Any] | None = None,
        warnings: list[str] | None = None,
        errors: list[str] | None = None,
        human_action: dict[str, Any] | None = None,
    ) -> None:
        if self.repository is None:
            return
        sequence = self.repository.next_sequence(state.workflow_id)
        self.repository.save_event(
            EVAAgentExecutionEvent(
                event_id=f"{state.workflow_id}:event:{sequence}",
                workflow_id=state.workflow_id,
                agent_name=agent_name,
                stage=stage,
                status=status,
                sequence=sequence,
                started_at=started_at or _utc_now(),
                completed_at=completed_at,
                input_reference_ids=input_reference_ids or {},
                output_reference_ids=output_reference_ids or {},
                warnings=warnings or [],
                errors=errors or [],
                human_action=human_action,
            )
        )


def default_agents(**dependencies: Any) -> dict[EVAWorkflowStage, EVACentralAgent]:
    """Build the default explicit agent map using existing services when supplied."""

    return {
        EVAWorkflowStage.NEED_ANALYSIS: NeedAnalysisAgent(
            dependencies.get("procurement_session_service")
        ),
        EVAWorkflowStage.KNOWLEDGE_RETRIEVAL: KnowledgeRetrievalAgent(
            dependencies.get("procurement_session_service")
        ),
        EVAWorkflowStage.SPECIFICATION_DRAFTING: SpecificationDraftingAgent(
            procurement_session_service=dependencies.get("procurement_session_service"),
            specification_service=dependencies.get("specification_service"),
            specification_repository=dependencies.get("specification_repository"),
        ),
        EVAWorkflowStage.TENDER_SUPPORT: TenderSupportAgent(
            dependencies.get("tender_repository"),
            procurement_session_service=dependencies.get("procurement_session_service"),
            specification_repository=dependencies.get("specification_repository"),
            action_service=dependencies.get("tender_action_service"),
        ),
        EVAWorkflowStage.MAILBOX_INTAKE: MailboxIntakeAgent(
            dependencies.get("gmail_processing_service"),
            dependencies.get("gmail_processing_repository"),
        ),
        EVAWorkflowStage.SUPPLIER_RESPONSE_EXTRACTION: SupplierResponseExtractionAgent(
            dependencies.get("response_repository")
        ),
        EVAWorkflowStage.SUPPLIER_EVALUATION: SupplierEvaluationAgent(
            tender_resolution_service=dependencies.get("tender_resolution_service"),
            response_repository=dependencies.get("response_repository"),
            evaluation_service=dependencies.get("evaluation_service"),
            evaluation_repository=dependencies.get("evaluation_repository"),
        ),
        EVAWorkflowStage.SUPPLIER_COMPARISON: SupplierComparisonAgent(
            comparison_service=dependencies.get("comparison_service"),
            evaluation_repository=dependencies.get("evaluation_repository"),
            comparison_repository=dependencies.get("comparison_repository"),
        ),
        EVAWorkflowStage.RECOMMENDATION: RecommendationAgent(
            comparison_service=dependencies.get("comparison_service"),
            recommendation_service=dependencies.get("recommendation_service"),
            evaluation_repository=dependencies.get("evaluation_repository"),
            comparison_repository=dependencies.get("comparison_repository"),
            recommendation_repository=dependencies.get("recommendation_repository"),
        ),
        EVAWorkflowStage.HUMAN_VALIDATION: HumanValidationAgent(
            dependencies.get("validation_service")
        ),
        EVAWorkflowStage.COMPLETED: AuditAgent(),
    }


_STOP_STATUSES = {
    EVAWorkflowStatus.AWAITING_TENDER_ASSIGNMENT,
    EVAWorkflowStatus.AWAITING_EVALUATION_MATRIX,
    EVAWorkflowStatus.AWAITING_SUPPLIER_VALIDATION,
    EVAWorkflowStatus.AWAITING_AWARD_VALIDATION,
    EVAWorkflowStatus.COMPLETED,
    EVAWorkflowStatus.BLOCKED,
    EVAWorkflowStatus.FAILED,
}


# The workflows this server is executing. They do not survive a restart.
_active_ids: set[str] = set()
_active_lock = threading.Lock()


@contextmanager
def _executing(workflow_id: str) -> Iterator[None]:
    """Keep two requests from executing the same workflow at the same time."""

    with _active_lock:
        if workflow_id in _active_ids:
            raise EVAWorkflowBusyError("The workflow is already running.")
        _active_ids.add(workflow_id)
    try:
        yield
    finally:
        with _active_lock:
            _active_ids.discard(workflow_id)


def _stage_to_retry(state: EVASharedState) -> EVAWorkflowStage | None:
    """Return the stage a failed or blocked workflow starts again from.

    Every stage reuses what it already recorded, so that going back is safe.
    """

    if state.status not in {EVAWorkflowStatus.FAILED, EVAWorkflowStatus.BLOCKED}:
        return None
    stage = state.current_stage
    if stage is EVAWorkflowStage.HUMAN_VALIDATION and state.human_validation_id:
        return None  # Only the recorded decision can unblock it.
    if state.status is EVAWorkflowStatus.BLOCKED:
        # The missing information is read by an earlier stage.
        if stage in {EVAWorkflowStage.SPECIFICATION_DRAFTING, EVAWorkflowStage.TENDER_SUPPORT}:
            return EVAWorkflowStage.NEED_ANALYSIS
        if stage is EVAWorkflowStage.RECOMMENDATION:
            return EVAWorkflowStage.MAILBOX_INTAKE
    return stage or EVAWorkflowStage.NEED_ANALYSIS


def _state_refs(state: EVASharedState) -> dict[str, Any]:
    return {
        "procurement_project_id": state.procurement_project_id,
        "request_id": state.request_id,
        "tender_reference": state.tender_reference,
        "gmail_processing_run_id": state.gmail_processing_run_id,
        "supplier_response_ids": list(state.supplier_response_ids),
        "unresolved_supplier_response_ids": list(state.unresolved_supplier_response_ids),
        "evaluation_ids": list(state.evaluation_ids),
        "comparison_id": state.comparison_id,
        "recommendation_id": state.recommendation_id,
        "human_validation_id": state.human_validation_id,
    }


def _is_validation_checkpoint(state: EVASharedState) -> bool:
    return (
        state.status is EVAWorkflowStatus.AWAITING_AWARD_VALIDATION
        or state.current_stage is EVAWorkflowStage.HUMAN_VALIDATION
    )


def _clean_optional(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _utc_now() -> str:
    return datetime.now(UTC).isoformat()
