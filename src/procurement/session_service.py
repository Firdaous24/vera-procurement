"""Backend-owned procurement session orchestration service."""

from __future__ import annotations

import hashlib
import json
import re
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

from src.procurement.models import (
    GenerationBlocker,
    GenerationGate,
    ProcurementAnswer,
    ProcurementAnswerInput,
    ProcurementAnswersUpdate,
    ProcurementAnswerUpdate,
    ProcurementAssumption,
    ProcurementAuditEvent,
    ProcurementCheckpointConfirmation,
    ProcurementClause,
    ProcurementContradiction,
    ProcurementDraft,
    ProcurementEvidence,
    ProcurementGenerationResult,
    ProcurementRequirement,
    ProcurementRequirementStatus,
    ProcurementRisk,
    ProcurementRiskStatus,
    ProcurementSession,
    ProcurementSessionCreate,
    ProcurementSessionResult,
    ProcurementSessionStatus,
    ProcurementSkipRequest,
    ProcurementTimeline,
    ProcurementReviewStatus,
    QualityScore,
    ValidationCheckpoint,
    ValidationCheckpointStatus,
    procurement_generation_result_to_dict,
    procurement_result_to_dict,
)

if TYPE_CHECKING:
    from src.persistence.procurement_session_repository import (
        SQLiteProcurementSessionRepository,
    )


class ProcurementSessionNotFoundError(LookupError):
    """Raised when a procurement session does not exist."""


class TenderReferenceUnavailableError(ValueError):
    """Raised when a tender reference already belongs to another tender."""

    def __init__(self, reference: str) -> None:
        super().__init__(f"Tender reference is already in use: {reference}")


class ProcurementRevisionConflictError(RuntimeError):
    """Raised when an update is based on a stale session revision."""

    def __init__(self, current_revision: int, submitted_revision: int) -> None:
        super().__init__("stale_procurement_revision")
        self.current_revision = current_revision
        self.submitted_revision = submitted_revision


CORE_QUESTION_QUEUE = [
    "project_overview_primary",
    "current_situation_primary",
    "scope_primary",
    "functional_requirements_primary",
    "technical_requirements_primary",
    "security_primary",
    "operations_primary",
    "commercial_primary",
    "project_execution_primary",
    "supplier_evaluation_primary",
    "risks_primary",
]

REQUIRED_QUESTIONS = set(CORE_QUESTION_QUEUE)

# References in this form are only ever assigned by the server.
ASSIGNED_REFERENCE = re.compile(r"AO-\d{4}-\d+", re.IGNORECASE)

QUESTION_LABELS = {
    "project_overview_primary": "Tell me about the project: title, department, owner, sponsor, strategic objective, business problem, and expected value.",
    "current_situation_primary": "What is the current situation, including existing solution, limitations, replacement reason, lessons learned, previous procurement, and current suppliers?",
    "scope_primary": "What is in scope: products or services, quantities, locations, users, deployment model, and contract duration?",
    "functional_requirements_primary": "What should the solution do in business terms, including key workflows, mandatory capabilities, optional capabilities, reporting, and usability expectations?",
    "technical_requirements_primary": "What technical constraints should suppliers respect: infrastructure, interoperability, APIs, performance, scalability, availability, backup, and recovery?",
    "security_primary": "What security, compliance, authentication, authorization, encryption, audit, certification, GDPR, hosting, and data residency requirements apply?",
    "operations_primary": "What operating model is expected: maintenance, SLA, support, monitoring, training, and documentation?",
    "commercial_primary": "What commercial terms matter: budget, pricing model, payment terms, warranty, penalties, and commercial assumptions?",
    "project_execution_primary": "How should the project be executed: milestones, deadlines, acceptance phases, deployment strategy, and dependencies?",
    "supplier_evaluation_primary": "How should suppliers be evaluated: mandatory criteria, weighted scoring, eliminatory criteria, references, certifications, and experience?",
    "risks_primary": "What business, technical, procurement, supplier, schedule, and compliance risks should be reflected, and how should they be mitigated?",
}


@dataclass(frozen=True)
class AgentRun:
    agent_name: str
    output: dict[str, Any]
    fallback_used: bool = True
    validation_errors: tuple[str, ...] = ()


class ProcurementSessionService:
    """Manage persistent procurement sessions through typed backend state."""

    def __init__(
        self,
        repository: "SQLiteProcurementSessionRepository | None" = None,
    ) -> None:
        self.repository = repository
        self._sessions: dict[str, ProcurementSession] = {}
        self._events: dict[str, list[ProcurementAuditEvent]] = {}
        self._idempotency: dict[str, tuple[str, dict[str, Any]]] = {}
        self._references: dict[str, str | None] = {}

    def create_session(
        self,
        request: ProcurementSessionCreate | None = None,
    ) -> ProcurementSessionResult:
        request = request or ProcurementSessionCreate()
        existing = self._idempotent_result(request, ProcurementSessionResult)
        if existing is not None:
            return existing
        now = _utc_now()
        session_id = str(uuid.uuid4())
        reference = (request.tender_reference or "").strip()
        if reference:
            if ASSIGNED_REFERENCE.fullmatch(reference):
                raise ValueError("References in the form AO-YYYY-NNN are assigned by VERA.")
            self.claim_tender_reference(reference, session_id)
        else:
            reference = self._assign_reference(session_id, now)
        session = ProcurementSession(
            session_id=session_id,
            user_id=request.user_id or "local_user",
            tender_reference=reference,
            question_queue=list(CORE_QUESTION_QUEUE),
            validation_checkpoints=_default_checkpoints(),
            created_at=now,
            updated_at=now,
            created_by=request.created_by or request.user_id,
            last_modified_by=request.created_by or request.user_id,
        )
        self._save_session(session)
        event = self._append_event(
            session,
            "session_created",
            "Procurement discovery session created.",
            actor=request.created_by or request.user_id,
            metadata={"metadata": request.metadata},
        )
        result = ProcurementSessionResult(
            session=session,
            next_question_id=self._next_question_id(session),
            next_question=self._next_question_text(session),
            agents_run=[],
            audit_events=[event],
        )
        self._persist_result(result, request.idempotency_key, "create_session", request)
        return result

    def claim_tender_reference(self, reference: str, session_id: str | None) -> None:
        """Reserve a reference, or refuse it when another tender carries it."""

        if self.repository is not None:
            claimed = self.repository.claim_reference(reference, session_id, _utc_now())
        else:
            key = reference.upper()
            claimed = key not in self._references or (
                session_id is not None and self._references[key] == session_id
            )
            if claimed:
                self._references[key] = session_id
        if not claimed:
            raise TenderReferenceUnavailableError(reference)

    def _assign_reference(self, session_id: str, now: str) -> str:
        year = datetime.now(UTC).year
        if self.repository is not None:
            return self.repository.assign_reference(session_id, year, now)
        number = 1
        while f"AO-{year}-{number:03d}" in self._references:
            number += 1
        reference = f"AO-{year}-{number:03d}"
        self._references[reference] = session_id
        return reference

    def list_drafts(self, user_id: str, *, limit: int = 5) -> list[ProcurementDraft]:
        """Describe the interviews a user started and can resume."""

        if self.repository is not None:
            sessions = self.repository.list_drafts(user_id, limit)
        else:
            sessions = [
                session
                for session in self.list_sessions(user_id=user_id, limit=len(self._sessions))
                if session.answered_questions
            ][:limit]
        return [
            ProcurementDraft(
                session_id=session.session_id,
                tender_reference=session.tender_reference,
                title=_title_from_session(session),
                answered_count=len(session.answered_questions),
                updated_at=session.updated_at,
            )
            for session in sessions
        ]

    def save_answers(
        self,
        session_id: str,
        request: ProcurementAnswersUpdate,
    ) -> ProcurementSessionResult:
        """Save several answers in one revision."""

        existing = self._idempotent_result(request, ProcurementSessionResult, session_id)
        if existing is not None:
            return existing
        question_ids = [item.question_id for item in request.answers]
        if len(set(question_ids)) != len(question_ids):
            raise ValueError("A question can only be answered once per request.")
        session = self.get_session(session_id)
        self._check_revision(session, request.expected_revision)

        answers = dict(session.answered_questions)
        routed: list[str] = []
        events: list[ProcurementAuditEvent] = []
        for item in request.answers:
            events.append(self._answer_event(session, item, request.user_id))
            answers[item.question_id] = ProcurementAnswer(
                value="" if item.skipped else item.answer.strip(),
                skipped=item.skipped,
                data=None if item.skipped else item.data,
            )
            routed += route_procurement_agents(item.question_id, "answer_submitted")
        agents = _ordered_agents(routed)
        updated = self._recompute(
            session,
            answers=answers,
            skipped_questions=sorted(
                question_id for question_id, answer in answers.items() if answer.skipped
            ),
            changed_question_id=question_ids[0] if len(question_ids) == 1 else None,
            stage_question_id=question_ids[-1],
            agents=agents,
            actor=request.user_id,
            events=events,
        )
        result = ProcurementSessionResult(
            session=updated,
            next_question_id=self._next_question_id(updated),
            next_question=self._next_question_text(updated),
            agents_run=agents,
            audit_events=events,
        )
        self._persist_result(result, request.idempotency_key, "save_answers", request)
        return result

    def _answer_event(
        self,
        session: ProcurementSession,
        item: ProcurementAnswerInput,
        actor: str | None,
    ) -> ProcurementAuditEvent:
        if item.skipped:
            event_type = "question_skipped"
            summary = f"Question skipped with explicit human choice: {item.question_id}."
        else:
            edited = item.question_id in session.answered_questions
            event_type = "answer_edited" if edited else "answer_submitted"
            summary = f"Answer updated for {item.question_id}."
        return self._event_preview(
            session,
            event_type,
            summary,
            actor=actor,
            metadata={"question_id": item.question_id},
        )

    def get_session(self, session_id: str) -> ProcurementSession:
        session = self._get_session(session_id)
        if session is None:
            raise ProcurementSessionNotFoundError(session_id)
        return session

    def list_sessions(
        self,
        *,
        user_id: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> list[ProcurementSession]:
        if self.repository is not None:
            return self.repository.list_sessions(user_id=user_id, limit=limit, offset=offset)
        sessions = list(self._sessions.values())
        if user_id:
            sessions = [session for session in sessions if session.user_id == user_id]
        return sorted(sessions, key=lambda item: (item.updated_at, item.session_id), reverse=True)[
            offset : offset + limit
        ]

    def count_sessions(self, *, user_id: str | None = None) -> int:
        if self.repository is not None:
            return self.repository.count_sessions(user_id=user_id)
        return sum(user_id in (None, item.user_id) for item in self._sessions.values())

    def submit_answer(
        self,
        session_id: str,
        request: ProcurementAnswerUpdate,
    ) -> ProcurementSessionResult:
        existing = self._idempotent_result(request, ProcurementSessionResult, session_id)
        if existing is not None:
            return existing

        session = self.get_session(session_id)
        self._check_revision(session, request.expected_revision)
        previous_answer = session.answered_questions.get(request.changed_question_id)
        answers = dict(session.answered_questions)
        answers[request.changed_question_id] = ProcurementAnswer(
            value=request.answer.strip(),
            skipped=False,
            data=request.data,
        )
        skipped = [
            item for item in session.skipped_questions if item != request.changed_question_id
        ]
        agents = route_procurement_agents(
            request.changed_question_id,
            request.action,
        )
        events = [
            self._event_preview(
                session,
                "answer_edited" if previous_answer else "answer_submitted",
                f"Answer updated for {request.changed_question_id}.",
                actor=request.user_id,
                metadata={"question_id": request.changed_question_id},
            )
        ]
        updated = self._recompute(
            session,
            answers=answers,
            skipped_questions=skipped,
            changed_question_id=request.changed_question_id,
            agents=agents,
            actor=request.user_id,
            events=events,
        )
        result = ProcurementSessionResult(
            session=updated,
            next_question_id=self._next_question_id(updated),
            next_question=self._next_question_text(updated),
            agents_run=agents,
            audit_events=events,
        )
        self._persist_result(result, request.idempotency_key, "answer_update", request)
        return result

    def skip_question(
        self,
        session_id: str,
        request: ProcurementSkipRequest,
    ) -> ProcurementSessionResult:
        existing = self._idempotent_result(request, ProcurementSessionResult, session_id)
        if existing is not None:
            return existing
        session = self.get_session(session_id)
        self._check_revision(session, request.expected_revision)
        answers = dict(session.answered_questions)
        answers[request.question_id] = ProcurementAnswer(value="", skipped=True)
        skipped = sorted(set([*session.skipped_questions, request.question_id]))
        agents = route_procurement_agents(request.question_id, "answer_submitted")
        events = [
            self._event_preview(
                session,
                "question_skipped",
                f"Question skipped with explicit human choice: {request.question_id}.",
                actor=request.user_id,
                metadata={"question_id": request.question_id},
            )
        ]
        updated = self._recompute(
            session,
            answers=answers,
            skipped_questions=skipped,
            changed_question_id=request.question_id,
            agents=agents,
            actor=request.user_id,
            events=events,
        )
        result = ProcurementSessionResult(
            session=updated,
            next_question_id=self._next_question_id(updated),
            next_question=self._next_question_text(updated),
            agents_run=agents,
            audit_events=events,
        )
        self._persist_result(result, request.idempotency_key, "skip_question", request)
        return result

    def review_session(
        self,
        session_id: str,
        *,
        user_id: str | None = None,
    ) -> ProcurementSessionResult:
        session = self.get_session(session_id)
        agents = ["conflict_detection", "quality_review"]
        events = [
            self._event_preview(
                session,
                "review_completed",
                "Procurement quality review completed.",
                actor=user_id,
                metadata={"agents": agents},
            )
        ]
        updated = self._recompute(
            session,
            answers=session.answered_questions,
            skipped_questions=session.skipped_questions,
            changed_question_id=None,
            agents=agents,
            actor=user_id,
            events=events,
        )
        return ProcurementSessionResult(
            session=updated,
            next_question_id=self._next_question_id(updated),
            next_question=self._next_question_text(updated),
            agents_run=agents,
            audit_events=events,
        )

    def confirm_checkpoint(
        self,
        session_id: str,
        request: ProcurementCheckpointConfirmation,
    ) -> ProcurementSessionResult:
        existing = self._idempotent_result(request, ProcurementSessionResult, session_id)
        if existing is not None:
            return existing
        session = self.get_session(session_id)
        self._check_revision(session, request.expected_revision)
        now = _utc_now()
        found = False
        checkpoints: list[ValidationCheckpoint] = []
        for checkpoint in session.validation_checkpoints:
            if checkpoint.checkpoint_id == request.checkpoint_id:
                found = True
                checkpoints.append(
                    checkpoint.model_copy(
                        update={
                            "status": ValidationCheckpointStatus.CONFIRMED,
                            "confirmed_by": request.confirmed_by,
                            "confirmed_at": now,
                            "comments": request.comments,
                            "revision": session.revision_number + 1,
                        }
                    )
                )
            else:
                checkpoints.append(checkpoint)
        if not found:
            raise ValueError(f"Unknown checkpoint: {request.checkpoint_id}")
        updated = session.model_copy(
            update={
                "validation_checkpoints": checkpoints,
                "revision_number": session.revision_number + 1,
                "updated_at": now,
                "last_modified_by": request.confirmed_by,
            }
        )
        gate = evaluate_generation_gate(updated)
        updated = updated.model_copy(
            update={
                "generation_gate": gate,
                "generation_allowed": gate.generation_allowed,
                "status": ProcurementSessionStatus.GENERATION_READY
                if gate.generation_allowed
                else ProcurementSessionStatus.BLOCKED,
                "review_status": ProcurementReviewStatus.PASSED
                if gate.generation_allowed
                else updated.review_status,
            }
        )
        self._update_session(updated, session.revision_number)
        event = self._append_event(
            updated,
            "checkpoint_confirmed",
            f"Validation checkpoint confirmed: {request.checkpoint_id}.",
            actor=request.confirmed_by,
            metadata={"checkpoint_id": request.checkpoint_id},
        )
        result = ProcurementSessionResult(
            session=updated,
            next_question_id=self._next_question_id(updated),
            next_question=self._next_question_text(updated),
            agents_run=["human_validation", "quality_review"],
            audit_events=[event],
        )
        self._persist_result(result, request.idempotency_key, "confirm_checkpoint", request)
        return result

    def generate_specification(
        self,
        session_id: str,
        request: ProcurementRetryRequest,
    ) -> ProcurementGenerationResult:
        existing = self._idempotent_result(request, ProcurementGenerationResult, session_id)
        if existing is not None:
            return existing
        session = self.get_session(session_id)
        self._check_revision(session, request.expected_revision)
        gate = evaluate_generation_gate(session)
        if not gate.generation_allowed:
            event = self._append_event(
                session,
                "generation_blocked",
                "Specification generation blocked by backend gate.",
                actor=request.user_id,
                metadata={"blocking_reasons": [item.model_dump() for item in gate.blocking_reasons]},
            )
            result = ProcurementGenerationResult(
                session=session.model_copy(
                    update={
                        "generation_gate": gate,
                        "generation_allowed": False,
                        "status": ProcurementSessionStatus.BLOCKED,
                    }
                ),
                generation_allowed=False,
                blocking_reasons=gate.blocking_reasons,
                specification=None,
            )
            self._persist_result(result, request.idempotency_key, "generation", request)
            return result
        specification = _assemble_specification(session)
        now = _utc_now()
        updated = session.model_copy(
            update={
                "status": ProcurementSessionStatus.GENERATED,
                "generation_gate": gate,
                "generation_allowed": True,
                "revision_number": session.revision_number + 1,
                "updated_at": now,
                "last_modified_by": request.user_id,
            }
        )
        self._update_session(updated, session.revision_number)
        self._append_event(
            updated,
            "specification_generated",
            "Backend procurement specification generated.",
            actor=request.user_id,
            metadata={"section_count": len(specification.get("sections", []))},
        )
        result = ProcurementGenerationResult(
            session=updated,
            generation_allowed=True,
            blocking_reasons=[],
            specification=specification,
        )
        self._persist_result(result, request.idempotency_key, "generation", request)
        return result

    def retry(self, session_id: str, request: ProcurementRetryRequest) -> ProcurementSessionResult:
        session = self.get_session(session_id)
        self._check_revision(session, request.expected_revision)
        return self.review_session(session_id, user_id=request.user_id)

    def timeline(self, session_id: str) -> ProcurementTimeline:
        self.get_session(session_id)
        events = (
            self.repository.get_events(session_id)
            if self.repository is not None
            else self._events.get(session_id, [])
        )
        return ProcurementTimeline(session_id=session_id, events=events)

    def _recompute(
        self,
        session: ProcurementSession,
        *,
        answers: dict[str, ProcurementAnswer],
        skipped_questions: list[str],
        changed_question_id: str | None,
        agents: list[str],
        actor: str | None,
        events: list[ProcurementAuditEvent],
        stage_question_id: str | None = None,
    ) -> ProcurementSession:
        now = _utc_now()
        stage_question_id = stage_question_id or changed_question_id
        revision = session.revision_number + 1
        state = session.model_copy(
            update={
                "answered_questions": answers,
                "skipped_questions": skipped_questions,
                "current_stage": _stage_for_question(stage_question_id)
                if stage_question_id
                else session.current_stage,
                "revision_number": revision,
                "updated_at": now,
                "last_modified_by": actor,
            }
        )

        agent_outputs: dict[str, Any] = dict(state.last_agent_outputs)
        for agent in agents:
            events.append(
                self._event_preview(
                    state,
                    "agent_started",
                    f"{agent} started.",
                    actor=actor,
                    metadata={"agent_name": agent},
                )
            )
            run = _run_agent(agent, state, changed_question_id)
            agent_outputs[agent] = run.output
            state = _merge_agent_output(state, run, changed_question_id, now)
            events.append(
                self._event_preview(
                    state,
                    "agent_completed",
                    f"{agent} completed.",
                    actor=actor,
                    metadata={
                        "agent_name": agent,
                        "fallback_used": run.fallback_used,
                        "validation_errors": list(run.validation_errors),
                    },
                )
            )
        state = _refresh_sections(state)
        state = _refresh_quality(state)
        gate = evaluate_generation_gate(state)
        status = ProcurementSessionStatus.GENERATION_READY if gate.generation_allowed else ProcurementSessionStatus.ACTIVE
        if state.readiness >= 90 and not gate.generation_allowed:
            status = ProcurementSessionStatus.BLOCKED
        state = state.model_copy(
            update={
                "last_agent_outputs": agent_outputs,
                "generation_gate": gate,
                "generation_allowed": gate.generation_allowed,
                "status": status,
                "review_status": ProcurementReviewStatus.PASSED
                if gate.generation_allowed
                else ProcurementReviewStatus.BLOCKED,
            }
        )
        self._update_session(state, session.revision_number)
        next_sequence = (
            self.repository.next_sequence(state.session_id)
            if self.repository is not None
            else len(self._events.get(state.session_id, [])) + 1
        )
        normalized_events = [
            event.model_copy(
                update={
                    "revision": state.revision_number,
                    "sequence": next_sequence + index,
                }
            )
            for index, event in enumerate(events)
        ]
        events[:] = normalized_events
        for event in normalized_events:
            self._save_event(event)
        return state

    def _get_session(self, session_id: str) -> ProcurementSession | None:
        if self.repository is not None:
            return self.repository.get_session(session_id)
        return self._sessions.get(session_id)

    def _save_session(self, session: ProcurementSession) -> None:
        if self.repository is not None:
            self.repository.save_session(session)
        else:
            self._sessions[session.session_id] = session

    def _update_session(self, session: ProcurementSession, expected_revision: int) -> None:
        """Save a change unless another request changed the session meanwhile."""

        if self.repository is None:
            self._sessions[session.session_id] = session
        elif not self.repository.update_session(session, expected_revision):
            raise ProcurementRevisionConflictError(
                current_revision=self.get_session(session.session_id).revision_number,
                submitted_revision=expected_revision,
            )

    def _save_event(self, event: ProcurementAuditEvent) -> None:
        if self.repository is not None:
            self.repository.save_event(event)
        else:
            self._events.setdefault(event.session_id, []).append(event)

    def _append_event(
        self,
        session: ProcurementSession,
        event_type: str,
        summary: str,
        *,
        actor: str | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> ProcurementAuditEvent:
        event = self._event_preview(
            session,
            event_type,
            summary,
            actor=actor,
            metadata=metadata,
        )
        self._save_event(event)
        return event

    def _event_preview(
        self,
        session: ProcurementSession,
        event_type: str,
        summary: str,
        *,
        actor: str | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> ProcurementAuditEvent:
        sequence = (
            self.repository.next_sequence(session.session_id)
            if self.repository is not None
            else len(self._events.get(session.session_id, [])) + 1
        )
        return ProcurementAuditEvent(
            event_id=str(uuid.uuid4()),
            session_id=session.session_id,
            event_type=event_type,
            actor=actor,
            timestamp=_utc_now(),
            revision=session.revision_number,
            summary=summary,
            metadata=metadata or {},
            sequence=sequence,
        )

    def _next_question_id(self, session: ProcurementSession) -> str | None:
        for question_id in session.question_queue:
            if question_id not in session.answered_questions:
                return question_id
        return None

    def _next_question_text(self, session: ProcurementSession) -> str | None:
        question_id = self._next_question_id(session)
        if question_id is None:
            return None
        return QUESTION_LABELS.get(question_id, question_id.replace("_", " ").capitalize())

    def _check_revision(self, session: ProcurementSession, expected_revision: int) -> None:
        if session.revision_number != expected_revision:
            raise ProcurementRevisionConflictError(
                current_revision=session.revision_number,
                submitted_revision=expected_revision,
            )

    def _idempotent_result(
        self,
        request: Any,
        model: type[ProcurementSessionResult] | type[ProcurementGenerationResult],
        session_id: str | None = None,
    ) -> Any | None:
        key = request.idempotency_key
        if not key:
            return None
        stored = (
            self.repository.get_idempotency_result(key)
            if self.repository is not None
            else self._idempotency.get(key)
        )
        if stored is None:
            return None
        request_hash, raw = stored
        result = model.model_validate(raw)
        # Replaying a result for another request would hide a change that was not saved.
        if request_hash != _request_hash(request) or (
            session_id is not None and result.session.session_id != session_id
        ):
            raise ValueError("The idempotency key was already used for another request.")
        return result

    def _persist_result(
        self,
        result: ProcurementSessionResult | ProcurementGenerationResult,
        key: str | None,
        action_type: str,
        request: Any,
    ) -> None:
        if not key:
            return
        data = (
            procurement_result_to_dict(result)
            if isinstance(result, ProcurementSessionResult)
            else procurement_generation_result_to_dict(result)
        )
        request_hash = _request_hash(request)
        if self.repository is not None:
            self.repository.save_idempotency_result(
                key=key,
                session_id=result.session.session_id,
                action_type=action_type,
                request_hash=request_hash,
                response=data,
                created_at=_utc_now(),
            )
        else:
            self._idempotency[key] = (request_hash, data)


def _request_hash(request: Any) -> str:
    return hashlib.sha256(
        json.dumps(request.model_dump(mode="json"), sort_keys=True).encode("utf-8")
    ).hexdigest()


def route_procurement_agents(changed_question_id: str | None, action: str) -> list[str]:
    if action == "review_requested":
        return ["conflict_detection", "quality_review", "specification_assembly"]
    descriptor = changed_question_id or ""
    if re.search(r"commercial|budget|pricing|payment|warranty|penalties", descriptor, re.I):
        agents = ["need_analysis", "risk_analysis", "evaluation", "clause_recommendation", "quality_review"]
    elif re.search(r"security|authentication|authorization|encryption|audit|gdpr|certifications", descriptor, re.I):
        agents = ["knowledge_retrieval", "requirement_writer", "risk_analysis", "clause_recommendation", "quality_review"]
    elif re.search(r"quantity|locations|users|scope|products", descriptor, re.I):
        agents = ["need_analysis", "knowledge_retrieval", "requirement_writer", "risk_analysis", "evaluation", "quality_review"]
    elif re.search(r"deadline|milestones|acceptance|deployment", descriptor, re.I):
        agents = ["requirement_writer", "risk_analysis", "evaluation", "quality_review"]
    elif re.search(r"criteria|weighted|references|supplier", descriptor, re.I):
        agents = ["evaluation", "risk_analysis", "quality_review"]
    else:
        agents = ["need_analysis", "clarification", "requirement_writer", "quality_review"]
    return _ordered_agents(agents)


def evaluate_generation_gate(session: ProcurementSession) -> GenerationGate:
    blockers: list[GenerationBlocker] = []
    for question_id in sorted(REQUIRED_QUESTIONS):
        answer = session.answered_questions.get(question_id)
        if answer is None:
            blockers.append(GenerationBlocker(code="MANDATORY_FIELD_MISSING", message=f"Mandatory field is missing: {question_id}.", related_question_id=question_id))
    weights = session.answered_questions.get("supplier_evaluation_primary")
    total = _evaluation_total(weights.value if weights else "")
    if total is not None and total != 100:
        blockers.append(GenerationBlocker(code="EVALUATION_WEIGHTS_INVALID", message=f"Evaluation weights total {total}%, not 100%.", related_question_id="supplier_evaluation_primary"))
    if any(risk.severity == "critical" and not risk.mitigation.strip() for risk in session.risks):
        blockers.append(GenerationBlocker(code="CRITICAL_RISK_UNMITIGATED", message="A critical risk has no mitigation."))
    unique: dict[tuple[str, str | None], GenerationBlocker] = {}
    for blocker in blockers:
        unique[(blocker.code, blocker.related_question_id)] = blocker
    return GenerationGate(generation_allowed=not unique, blocking_reasons=list(unique.values()))


AGENT_DEPENDENCIES = {
    "need_analysis": [],
    "knowledge_retrieval": ["need_analysis"],
    "clarification": ["need_analysis", "knowledge_retrieval"],
    "requirement_writer": ["need_analysis", "knowledge_retrieval"],
    "risk_analysis": ["need_analysis", "requirement_writer"],
    "evaluation": ["need_analysis", "risk_analysis"],
    "clause_recommendation": ["knowledge_retrieval", "risk_analysis"],
    "conflict_detection": ["requirement_writer", "risk_analysis", "evaluation", "clause_recommendation"],
    "quality_review": ["requirement_writer", "risk_analysis", "evaluation", "clause_recommendation", "conflict_detection"],
    "specification_assembly": ["quality_review"],
}


def _ordered_agents(agents: list[str]) -> list[str]:
    ordered: list[str] = []

    def visit(agent: str) -> None:
        for dependency in AGENT_DEPENDENCIES.get(agent, []):
            visit(dependency)
        if agent not in ordered:
            ordered.append(agent)

    for agent in agents:
        visit(agent)
    return ordered


def _run_agent(agent: str, session: ProcurementSession, changed_question_id: str | None) -> AgentRun:
    output: dict[str, Any]
    if agent == "need_analysis":
        output = {
            "procurement_category": _infer_category(session),
            "complexity": _infer_complexity(session),
            "missing_information": _missing_required(session),
            "confidence": min(0.95, max(0.4, session.readiness / 100)),
        }
    elif agent == "knowledge_retrieval":
        category = _infer_category(session)
        output = {
            "source_ids": [f"KB-{category.upper().replace(' ', '_')}"],
            "source_titles": [f"{category} procurement references"],
            "source_types": ["GraphRAGContext"],
            "retrieval_scores": [0.78],
            "evidence_summaries": ["Supported by internal procurement knowledge and previous templates."],
            "recommended_templates": [category],
            "recommended_clauses": ["warranty", "delivery", "acceptance", "confidentiality"],
            "previous_tender_references": [],
        }
    elif agent == "requirement_writer":
        output = {"requirements": _derive_requirements(session, changed_question_id)}
    elif agent == "risk_analysis":
        output = {"risks": _derive_risks(session, changed_question_id)}
    elif agent == "evaluation":
        output = {"criteria": _derive_evaluation(session)}
    elif agent == "clause_recommendation":
        output = {"clauses": _derive_clauses(session)}
    elif agent == "conflict_detection":
        output = {"contradictions": _detect_contradictions(session)}
    elif agent == "quality_review":
        output = {
            "quality_scores": _quality_scores(session),
            "readiness": _readiness(session),
            "missing_information": _missing_required(session),
            "generation_allowed": False,
        }
    else:
        output = {"next_question_id": None}
    return AgentRun(agent_name=agent, output=output)


def _merge_agent_output(
    session: ProcurementSession,
    run: AgentRun,
    changed_question_id: str | None,
    now: str,
) -> ProcurementSession:
    if run.agent_name == "need_analysis":
        return session.model_copy(
            update={
                "procurement_category": run.output["procurement_category"],
                "procurement_complexity": run.output["complexity"],
                "missing_information": run.output["missing_information"],
            }
        )
    if run.agent_name == "knowledge_retrieval":
        evidence = list(session.evidence)
        for index, source_id in enumerate(run.output.get("source_ids", [])):
            evidence.append(
                ProcurementEvidence(
                    evidence_id=str(uuid.uuid4()),
                    session_id=session.session_id,
                    source_id=source_id,
                    source_type=run.output.get("source_types", ["GraphRAGContext"])[0],
                    source_title=run.output.get("source_titles", [source_id])[index],
                    retrieval_score=run.output.get("retrieval_scores", [0.78])[0],
                    evidence_summary=run.output.get("evidence_summaries", ["Internal procurement knowledge"])[0],
                    agent_name=run.agent_name,
                    generated_at=now,
                    confidence=0.78,
                    related_object_type="session",
                    related_object_id=session.session_id,
                )
            )
        return session.model_copy(update={"evidence": evidence[-50:]})
    if run.agent_name == "requirement_writer":
        return session.model_copy(
            update={
                "requirements": _merge_requirements(
                    session,
                    run.output.get("requirements", []),
                    changed_question_id,
                    now,
                )
            }
        )
    if run.agent_name == "risk_analysis":
        return session.model_copy(
            update={
                "risks": _merge_risks(
                    session,
                    run.output.get("risks", []),
                    changed_question_id,
                    now,
                )
            }
        )
    if run.agent_name == "evaluation":
        return session.model_copy(
            update={"supplier_evaluation": json.dumps(run.output.get("criteria", []))}
        )
    if run.agent_name == "clause_recommendation":
        return session.model_copy(update={"clauses": run.output.get("clauses", [])})
    if run.agent_name == "conflict_detection":
        return session.model_copy(update={"contradictions": run.output.get("contradictions", [])})
    if run.agent_name == "quality_review":
        return session.model_copy(
            update={
                "quality_scores": run.output["quality_scores"],
                "readiness": run.output["readiness"],
                "missing_information": run.output["missing_information"],
            }
        )
    return session


def _refresh_sections(session: ProcurementSession) -> ProcurementSession:
    answers = session.answered_questions

    def section(ids: list[str]) -> str:
        return "\n".join(answers[item].value for item in ids if item in answers and answers[item].value.strip())

    return session.model_copy(
        update={
            "business_context": section(["project_overview_primary"]),
            "current_situation": section(["current_situation_primary"]),
            "scope": section(["scope_primary"]),
            "functional_requirements": section(["functional_requirements_primary"]),
            "technical_requirements": section(["technical_requirements_primary"]),
            "security_requirements": section(["security_primary"]),
            "operational_requirements": section(["operations_primary"]),
            "commercial_requirements": section(["commercial_primary"]),
            "execution_plan": section(["project_execution_primary"]),
            "supplier_evaluation": section(["supplier_evaluation_primary"]),
        }
    )


def _refresh_quality(session: ProcurementSession) -> ProcurementSession:
    return session.model_copy(update={"quality_scores": _quality_scores(session), "readiness": _readiness(session)})


def _derive_requirements(session: ProcurementSession, changed_question_id: str | None) -> list[dict[str, Any]]:
    requirements = []
    for question_id in [
        "scope_primary",
        "functional_requirements_primary",
        "technical_requirements_primary",
        "security_primary",
        "operations_primary",
        "commercial_primary",
        "project_execution_primary",
    ]:
        answer = session.answered_questions.get(question_id)
        if answer and answer.value.strip():
            requirements.append(
                {
                    "title": question_id.replace("_", " ").title(),
                    "statement": answer.value.strip(),
                    "category": _stage_for_question(question_id),
                    "source_question_ids": [question_id],
                }
            )
    return requirements


def _derive_risks(session: ProcurementSession, changed_question_id: str | None) -> list[dict[str, Any]]:
    risks = []
    budget = session.answered_questions.get("commercial_primary")
    scope = session.answered_questions.get("scope_primary")
    if budget and scope and _mentions_low_budget(budget, scope):
        risks.append(
            {
                "title": "Budget may be unrealistic for requested quantities",
                "description": "The stated budget appears low compared with the scope or quantity.",
                "category": "commercial",
                "probability": "medium",
                "impact": "high",
                "mitigation": "Validate market pricing, adjust quantities, or revise the budget before tender launch.",
                "source_question_ids": ["commercial_primary", "scope_primary"],
            }
        )
    deadline = session.answered_questions.get("project_execution_primary")
    if deadline and re.search(r"\b(urgent|asap|immediate|one week|7 days)\b", deadline.value, re.I):
        risks.append(
            {
                "title": "Compressed delivery timeline",
                "description": "The requested timeline may restrict competition or increase delivery risk.",
                "category": "delivery",
                "probability": "medium",
                "impact": "medium",
                "mitigation": "Confirm acceptable phased delivery and clarify realistic milestones.",
                "source_question_ids": ["project_execution_primary"],
            }
        )
    if not risks:
        risks.append(
            {
                "title": "Incomplete procurement assumptions",
                "description": "Some assumptions may require human validation before generation.",
                "category": "operational",
                "probability": "low",
                "impact": "medium",
                "mitigation": "Confirm assumptions through validation checkpoints.",
                "source_question_ids": [changed_question_id] if changed_question_id else [],
            }
        )
    return risks


def _derive_evaluation(session: ProcurementSession) -> list[dict[str, Any]]:
    answer = session.answered_questions.get("supplier_evaluation_primary")
    total = _evaluation_total(answer.value if answer else "")
    return [
        {
            "criterion": "User-defined weighted scoring",
            "weight_total": total or 0,
            "rationale": "Supplier evaluation must total 100% before generation.",
        }
    ]


def _derive_clauses(session: ProcurementSession) -> list[ProcurementClause]:
    now_sources = [item.source_id for item in session.evidence[-3:]]
    clauses = [
        ("CLAUSE-WARRANTY", "Warranty and support obligations", "Protects service continuity."),
        ("CLAUSE-ACCEPTANCE", "Acceptance and conformity checks", "Defines objective acceptance conditions."),
        ("CLAUSE-CONFIDENTIALITY", "Confidentiality and data protection", "Protects procurement and business data."),
    ]
    return [
        ProcurementClause(
            clause_id=clause_id,
            clause=clause,
            rationale=rationale,
            evidence_source_ids=now_sources,
        )
        for clause_id, clause, rationale in clauses
    ]


def _detect_contradictions(session: ProcurementSession) -> list[ProcurementContradiction]:
    contradictions: list[ProcurementContradiction] = []
    budget = session.answered_questions.get("commercial_primary")
    scope = session.answered_questions.get("scope_primary")
    if budget and scope and _mentions_low_budget(budget, scope):
        contradictions.append(
            ProcurementContradiction(
                contradiction_id="CONTRADICTION-BUDGET-SCOPE",
                title="Budget and quantity may be inconsistent",
                description="The requested quantity appears high compared with the stated budget.",
                severity="high",
                related_question_ids=["commercial_primary", "scope_primary"],
            )
        )
    return contradictions


def _merge_requirements(
    session: ProcurementSession,
    incoming: list[dict[str, Any]],
    changed_question_id: str | None,
    now: str,
) -> list[ProcurementRequirement]:
    existing = {_normal_key(item.title): item for item in session.requirements}
    for item in incoming:
        key = _normal_key(item["title"])
        previous = existing.get(key)
        status = ProcurementRequirementStatus.MODIFIED if previous else ProcurementRequirementStatus.DRAFT
        existing[key] = ProcurementRequirement(
            requirement_id=previous.requirement_id if previous else f"REQ-{uuid.uuid4().hex[:8].upper()}",
            session_id=session.session_id,
            title=item["title"],
            statement=item["statement"],
            category=item["category"],
            priority="high",
            mandatory=True,
            status=status,
            source_question_ids=sorted(set([*(previous.source_question_ids if previous else []), *item.get("source_question_ids", []), *([changed_question_id] if changed_question_id else [])])),
            evidence_source_ids=[evidence.source_id for evidence in session.evidence[-5:]],
            confidence=0.78,
            revision=session.revision_number + 1,
            created_by_agent="requirement_writer",
            created_at=previous.created_at if previous else now,
            updated_at=now,
        )
    return list(existing.values())


def _merge_risks(
    session: ProcurementSession,
    incoming: list[dict[str, Any]],
    changed_question_id: str | None,
    now: str,
) -> list[ProcurementRisk]:
    existing = {_normal_key(item.title): item for item in session.risks}
    for item in incoming:
        key = _normal_key(item["title"])
        previous = existing.get(key)
        probability = item.get("probability", "medium")
        impact = item.get("impact", "medium")
        existing[key] = ProcurementRisk(
            risk_id=previous.risk_id if previous else f"RISK-{uuid.uuid4().hex[:8].upper()}",
            session_id=session.session_id,
            category=item.get("category", "operational"),
            title=item["title"],
            description=item["description"],
            cause="Identified from procurement discovery answers.",
            consequence=item["description"],
            probability=probability,
            impact=impact,
            severity=_severity(probability, impact),
            mitigation=item["mitigation"],
            owner="Procurement team",
            status=ProcurementRiskStatus.IDENTIFIED,
            source_question_ids=sorted(set([*(previous.source_question_ids if previous else []), *item.get("source_question_ids", []), *([changed_question_id] if changed_question_id else [])])),
            evidence_source_ids=[evidence.source_id for evidence in session.evidence[-5:]],
            confidence=0.76,
            revision=session.revision_number + 1,
            created_at=previous.created_at if previous else now,
            updated_at=now,
        )
    return list(existing.values())


def _default_checkpoints() -> list[ValidationCheckpoint]:
    return [
        ValidationCheckpoint(checkpoint_id="scope_confirmation"),
        ValidationCheckpoint(checkpoint_id="technical_requirements_confirmation"),
        ValidationCheckpoint(checkpoint_id="security_confirmation"),
        ValidationCheckpoint(checkpoint_id="commercial_confirmation"),
        ValidationCheckpoint(checkpoint_id="evaluation_matrix_confirmation"),
        ValidationCheckpoint(checkpoint_id="assumptions_confirmation"),
        ValidationCheckpoint(checkpoint_id="final_procurement_review"),
    ]


def _quality_scores(session: ProcurementSession) -> list[QualityScore]:
    groups = {
        "project_overview": ["project_overview_primary"],
        "current_situation": ["current_situation_primary"],
        "scope": ["scope_primary"],
        "functional": ["functional_requirements_primary"],
        "technical": ["technical_requirements_primary"],
        "security": ["security_primary"],
        "operations": ["operations_primary"],
        "commercial": ["commercial_primary"],
        "execution": ["project_execution_primary"],
        "evaluation": ["supplier_evaluation_primary"],
        "risks": ["risks_primary"],
    }
    scores = []
    for section_id, ids in groups.items():
        answered = [
            item
            for item in ids
            if session.answered_questions.get(item)
            and (
                session.answered_questions[item].skipped
                or session.answered_questions[item].value.strip()
            )
        ]
        missing = [item for item in ids if item not in answered]
        scores.append(QualityScore(section_id=section_id, label=section_id.replace("_", " ").title(), score=round(len(answered) / len(ids) * 100), missing=missing))
    return scores


def _readiness(session: ProcurementSession) -> int:
    completed_required = [
        item
        for item in REQUIRED_QUESTIONS
        if session.answered_questions.get(item)
        and (
            session.answered_questions[item].skipped
            or session.answered_questions[item].value.strip()
        )
    ]
    required_score = len(completed_required) / len(REQUIRED_QUESTIONS) * 90
    optional_answered = [
        item
        for item, answer in session.answered_questions.items()
        if item not in REQUIRED_QUESTIONS and (answer.skipped or answer.value.strip())
    ]
    optional_score = min(10, len(optional_answered) * 2)
    return min(100, round(required_score + optional_score))


def _missing_required(session: ProcurementSession) -> list[str]:
    return [
        item
        for item in sorted(REQUIRED_QUESTIONS)
        if not session.answered_questions.get(item)
        or (
            not session.answered_questions[item].skipped
            and not session.answered_questions[item].value.strip()
        )
    ]


def _infer_category(session: ProcurementSession) -> str:
    text = " ".join(answer.value for answer in session.answered_questions.values()).lower()
    if any(token in text for token in ["laptop", "server", "hardware", "computer", "ordinateur", "serveur", "imprimante"]):
        return "IT Equipment"
    if any(token in text for token in ["security", "siem", "endpoint", "firewall", "gdpr"]):
        return "Cybersecurity Software"
    if "cloud" in text:
        return "Cloud Services"
    if "consult" in text or "conseil" in text:
        return "Consulting Services"
    return "General Procurement"


def _infer_complexity(session: ProcurementSession) -> str:
    answered = len([answer for answer in session.answered_questions.values() if answer.value.strip()])
    if answered > 9 or session.risks:
        return "high"
    if answered > 4:
        return "medium"
    return "low"


def _stage_for_question(question_id: str | None) -> str:
    if not question_id:
        return "review"
    if question_id.startswith("project_overview"):
        return "project_overview"
    if question_id.startswith("current_situation"):
        return "current_situation"
    if question_id.startswith("scope"):
        return "scope"
    if question_id.startswith("functional"):
        return "functional"
    if question_id.startswith("technical"):
        return "technical"
    if question_id.startswith("security"):
        return "security"
    if question_id.startswith("operations"):
        return "operations"
    if question_id.startswith("commercial"):
        return "commercial"
    if question_id.startswith("project_execution"):
        return "execution"
    if question_id.startswith("supplier_evaluation"):
        return "supplier_evaluation"
    if question_id.startswith("risks"):
        return "risks"
    return "requirements"


def _evaluation_total(value: str) -> float | None:
    values = [
        float(match.replace(",", "."))
        for match in re.findall(r"(\d+(?:[.,]\d+)?)\s*%", value)
    ]
    if not values:
        return None
    total = round(sum(values), 2)
    return int(total) if total.is_integer() else total


def _mentions_low_budget(budget: ProcurementAnswer, scope: ProcurementAnswer) -> bool:
    amount = _largest_number(budget, "amount")
    quantity = _largest_number(scope, "quantity")
    return bool(amount and quantity) and amount / quantity < 300


def _largest_number(answer: ProcurementAnswer, field: str) -> float:
    """Read a figure from the typed answer, or else from its text."""

    typed = (answer.data or {}).get(field)
    if isinstance(typed, (int, float)):
        return float(typed)
    if answer.data is not None:
        return 0  # The buyer stated no such figure: a year or a floor is not one.
    # French texts separate thousands with a space, others with a comma.
    numbers = re.findall(r"\d{1,3}(?:[ \u00a0\u202f,]\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?", answer.value)
    return max((float(re.sub(r"[ \u00a0\u202f,]", "", item)) for item in numbers), default=0)


def _severity(probability: str, impact: str) -> str:
    if probability == "high" and impact == "high":
        return "critical"
    if probability == "high" or impact == "high":
        return "high"
    if probability == "medium" or impact == "medium":
        return "medium"
    return "low"


def _normal_key(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", value.lower()).strip()


def _assemble_specification(session: ProcurementSession) -> dict[str, Any]:
    return {
        "title": _title_from_session(session),
        "tender_reference": session.tender_reference,
        "version": f"rev-{session.revision_number}",
        "generated_at": _utc_now(),
        "sections": {
            "context": session.business_context,
            "scope": session.scope,
            "functional_requirements": session.functional_requirements,
            "technical_requirements": session.technical_requirements,
            "security_requirements": session.security_requirements,
            "service_levels": session.operational_requirements,
            "commercial_requirements": session.commercial_requirements,
            "execution_plan": session.execution_plan,
            "supplier_evaluation": session.supplier_evaluation,
            "requirements": [item.model_dump(mode="json") for item in session.requirements],
            "risks": [item.model_dump(mode="json") for item in session.risks],
            "clauses": [item.model_dump(mode="json") for item in session.clauses],
        },
    }


def _title_from_session(session: ProcurementSession) -> str:
    answer = session.answered_questions.get("project_overview_primary")
    if answer and answer.value.strip():
        first_line = answer.value.strip().splitlines()[0]
        return first_line[:120]
    return "Cahier des charges"


def _utc_now() -> str:
    return datetime.now(UTC).isoformat()
