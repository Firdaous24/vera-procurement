"""Enterprise AI procurement brain services."""

from __future__ import annotations

import json
import time
import uuid
from collections import Counter
from datetime import UTC, datetime
from typing import Any

from pydantic import ValidationError

from src.ai_brain.models import (
    AIGenerationJob,
    AIGenerationJobStatus,
    AISectionReviewRecord,
    AIQualityDashboard,
    AIQualityScore,
    AISpecificationRun,
    AISpecificationRunStatus,
    CriticIssue,
    DynamicPrompt,
    EnterpriseReport,
    EvidenceAwareParagraph,
    EvidenceReference,
    ExecutionMetric,
    ExplanationResult,
    GeneratedParagraphPayload,
    GeneratedSectionPayload,
    GlobalSpecificationIssue,
    GlobalSpecificationReview,
    MultiPassSpecification,
    ProcurementLearningObject,
    SectionReview,
    SpecificationSectionDraft,
    SpecificationSectionType,
    StructuredCriticPayload,
    SectionReviewDecision,
)
from src.llm.models import LLMResponse
from src.llm.llm_client import LLMClient
from src.procurement.models import GenerationGate, ProcurementSession
from src.rag.models import PromptMetadata, PromptPackage, RetrievalResult
from src.procurement.session_service import evaluate_generation_gate


SECTION_TITLES: dict[SpecificationSectionType, str] = {
    SpecificationSectionType.PROJECT_CONTEXT: "Project Context",
    SpecificationSectionType.BUSINESS_NEED: "Business Need",
    SpecificationSectionType.FUNCTIONAL_REQUIREMENTS: "Functional Requirements",
    SpecificationSectionType.TECHNICAL_REQUIREMENTS: "Technical Requirements",
    SpecificationSectionType.SECURITY: "Security And Compliance",
    SpecificationSectionType.ACCEPTANCE_CRITERIA: "Acceptance Criteria",
    SpecificationSectionType.EVALUATION: "Supplier Evaluation",
    SpecificationSectionType.COMMERCIAL_CLAUSES: "Commercial Clauses",
    SpecificationSectionType.ANNEXES: "Annexes",
}


class AIGenerationBlockedError(RuntimeError):
    """Raised when the authoritative procurement generation gate blocks AI work."""

    def __init__(self, gate: GenerationGate) -> None:
        super().__init__("ai_generation_blocked")
        self.gate = gate


class AIGenerationJobNotFoundError(RuntimeError):
    """Raised when an AI generation job cannot be found."""


class AIGenerationInvalidStateError(RuntimeError):
    """Raised when a generation job transition is invalid."""


class EnterpriseAIBrainService:
    """Generate, review, explain, learn, and report using procurement memory."""

    def __init__(
        self,
        *,
        retriever: Any | None = None,
        llm_client: LLMClient | None = None,
        learning_repository: Any | None = None,
        specification_repository: Any | None = None,
        minimum_section_quality_score: int = 80,
    ) -> None:
        self.retriever = retriever
        self.llm_client = llm_client
        self.learning_repository = learning_repository
        self.specification_repository = specification_repository
        self.minimum_section_quality_score = minimum_section_quality_score
        self.metrics: list[ExecutionMetric] = []

    def start_generation_job(self, session: ProcurementSession) -> AIGenerationJob:
        """Create and run a resumable generation job with persisted progress."""

        if self.specification_repository is None:
            specification = self.generate_specification(session)
            return AIGenerationJob(
                job_id=str(uuid.uuid4()),
                generation_id=specification.generation_id or str(uuid.uuid4()),
                session_id=session.session_id,
                status=AIGenerationJobStatus.COMPLETED,
                completed_sections=len(specification.sections),
                total_sections=len(SpecificationSectionType),
                progress_percent=100,
                started_at=specification.generated_at,
                updated_at=specification.generated_at,
                completed_at=specification.generated_at,
                last_successful_step="final_version_persisted",
                specification=specification,
            )
        active = self.specification_repository.get_active_job(session.session_id)
        if active is not None:
            return active
        now = _utc_now()
        job = AIGenerationJob(
            job_id=str(uuid.uuid4()),
            generation_id=str(uuid.uuid4()),
            session_id=session.session_id,
            status=AIGenerationJobStatus.QUEUED,
            completed_sections=0,
            total_sections=len(SpecificationSectionType),
            progress_percent=0,
            updated_at=now,
        )
        self.specification_repository.save_job(job)
        return self.run_generation_job(session, job.job_id)

    def run_generation_job(
        self,
        session: ProcurementSession,
        job_id: str,
    ) -> AIGenerationJob:
        """Run a queued/paused job to the next terminal state."""

        job = self._get_job(job_id)
        if job.status in {AIGenerationJobStatus.CANCELLED, AIGenerationJobStatus.COMPLETED}:
            return job
        if job.cancellation_requested:
            return self._update_job(
                job,
                status=AIGenerationJobStatus.CANCELLED,
                completed_at=_utc_now(),
                last_successful_step=job.last_successful_step or "cancelled_before_start",
            )
        try:
            job = self._update_job(
                job,
                status=AIGenerationJobStatus.RUNNING,
                started_at=job.started_at or _utc_now(),
                last_successful_step="generation_started",
            )
            specification = self.generate_specification(
                session,
                generation_id=job.generation_id,
                progress_callback=lambda step, section, completed: self._persist_job_progress(
                    job_id,
                    step,
                    section,
                    completed,
                ),
            )
            job = self._update_job(
                self._get_job(job_id),
                status=AIGenerationJobStatus.COMPLETED,
                completed_sections=len(specification.sections),
                progress_percent=100,
                completed_at=_utc_now(),
                last_successful_step="final_version_persisted",
                specification=specification,
            )
            return job
        except AIGenerationBlockedError:
            raise
        except Exception as exc:
            return self._update_job(
                self._get_job(job_id),
                status=AIGenerationJobStatus.FAILED,
                error_code=exc.__class__.__name__,
                error_message=str(exc),
                completed_at=_utc_now(),
            )

    def cancel_generation_job(self, job_id: str) -> AIGenerationJob:
        job = self._get_job(job_id)
        if job.status in {AIGenerationJobStatus.COMPLETED, AIGenerationJobStatus.FAILED}:
            raise AIGenerationInvalidStateError("Job cannot be cancelled from its current state.")
        return self._update_job(
            job,
            cancellation_requested=True,
            status=AIGenerationJobStatus.CANCELLED,
            completed_at=_utc_now(),
            last_successful_step=job.last_successful_step or "cancelled",
        )

    def retry_generation_job(
        self,
        session: ProcurementSession,
        job_id: str,
    ) -> AIGenerationJob:
        job = self._get_job(job_id)
        if job.status not in {AIGenerationJobStatus.FAILED, AIGenerationJobStatus.CANCELLED, AIGenerationJobStatus.PAUSED}:
            raise AIGenerationInvalidStateError("Only failed, cancelled, or paused jobs can be retried.")
        job = self._update_job(
            job,
            status=AIGenerationJobStatus.QUEUED,
            cancellation_requested=False,
            retry_count=job.retry_count + 1,
            error_code=None,
            error_message=None,
            completed_at=None,
        )
        return self.run_generation_job(session, job.job_id)

    def resume_generation_job(
        self,
        session: ProcurementSession,
        job_id: str,
    ) -> AIGenerationJob:
        job = self._get_job(job_id)
        if job.status not in {AIGenerationJobStatus.PAUSED, AIGenerationJobStatus.CANCELLED, AIGenerationJobStatus.FAILED}:
            raise AIGenerationInvalidStateError("Job cannot be resumed from its current state.")
        return self.retry_generation_job(session, job_id)

    def record_section_review(
        self,
        *,
        generation_id: str,
        section_id: str,
        reviewer_id: str,
        decision: SectionReviewDecision,
        comments: str = "",
        specification_version: int = 1,
    ) -> AISectionReviewRecord:
        if self.specification_repository is None:
            raise AIGenerationInvalidStateError("Specification repository is required.")
        record = AISectionReviewRecord(
            decision_id=str(uuid.uuid4()),
            generation_id=generation_id,
            section_id=section_id,
            reviewer_id=reviewer_id,
            decision=decision,
            comments=comments,
            reviewed_at=_utc_now(),
            specification_version=specification_version,
        )
        self.specification_repository.save_section_review(record)
        return record

    def final_approval_allowed(self, generation_id: str) -> tuple[bool, list[str]]:
        if self.specification_repository is None:
            return False, ["Specification repository is required."]
        run = self.specification_repository.get_run(generation_id)
        if run is None or run.specification is None:
            return False, ["Specification generation was not found."]
        blockers: list[str] = []
        specification = run.specification
        if specification.status == "review_required":
            blockers.append("Global review requires changes.")
        if specification.quality_dashboard.overall_score < self.minimum_section_quality_score:
            blockers.append("Overall quality score is below the minimum threshold.")
        reviews = self.specification_repository.list_section_reviews(generation_id)
        decisions = {review.section_id: review.decision for review in reviews}
        for section in specification.sections:
            decision = decisions.get(section.section_id)
            if decision != SectionReviewDecision.APPROVE:
                blockers.append(f"Section is not approved: {section.title}.")
        return not blockers, blockers

    def _get_job(self, job_id: str) -> AIGenerationJob:
        if self.specification_repository is None:
            raise AIGenerationJobNotFoundError(job_id)
        job = self.specification_repository.get_job(job_id)
        if job is None:
            raise AIGenerationJobNotFoundError(job_id)
        return job

    def _update_job(self, job: AIGenerationJob, **updates: Any) -> AIGenerationJob:
        if self.specification_repository is None:
            return job.model_copy(update=updates)
        updates.setdefault("updated_at", _utc_now())
        updated = job.model_copy(update=updates)
        self.specification_repository.save_job(updated)
        return updated

    def _persist_job_progress(
        self,
        job_id: str,
        step: str,
        section: str | None,
        completed: int,
    ) -> None:
        job = self._get_job(job_id)
        if job.cancellation_requested:
            self._update_job(job, status=AIGenerationJobStatus.CANCELLED, completed_at=_utc_now())
            raise AIGenerationInvalidStateError("Generation job was cancelled.")
        status = AIGenerationJobStatus.RUNNING
        if step == "critic_completed":
            status = AIGenerationJobStatus.REVIEWING
        elif step == "rewrite_completed":
            status = AIGenerationJobStatus.REWRITING
        progress = min(99, round(completed / max(1, job.total_sections) * 100))
        self._update_job(
            job,
            status=status,
            current_section=section,
            completed_sections=completed,
            progress_percent=progress,
            last_successful_step=step,
        )

    def retrieve_contextual_evidence(
        self,
        session: ProcurementSession,
        *,
        focus: str | None = None,
    ) -> list[EvidenceReference]:
        """Retrieve contextually relevant GraphRAG evidence for a session/focus."""

        query = _query_for_focus(session, focus)
        start = time.perf_counter()
        if self.retriever is None:
            result = _fallback_retrieval(query, session)
            fallback = True
        else:
            try:
                result = self.retriever.retrieve_complete_procurement_context(query)
                fallback = False
            except Exception:
                result = _fallback_retrieval(query, session)
                fallback = True
        evidence = _evidence_from_retrieval(session.session_id, result)
        self._record_metric(
            session=session,
            agent_name="knowledge_retrieval",
            node_name="GraphRAGRetrieval",
            started_at=start,
            fallback_used=fallback,
            retrieval_source_count=len(evidence),
            prompt_size=len(query),
            response_size=len(result.supporting_evidence),
        )
        return evidence

    def build_dynamic_prompt(
        self,
        session: ProcurementSession,
        *,
        agent_name: str,
        section_type: SpecificationSectionType | None = None,
        evidence: list[EvidenceReference] | None = None,
    ) -> DynamicPrompt:
        evidence = evidence or []
        relevant_memory = _section_memory(session, section_type)
        user_prompt = "\n".join(
            [
                f"Tender reference: {session.tender_reference}",
                f"Category: {session.procurement_category}",
                f"Readiness: {session.readiness}%",
                f"Target section: {section_type.value if section_type else 'whole_specification'}",
                f"Relevant memory:\n{relevant_memory}",
                "Current risks:",
                *[f"- {risk.title}: {risk.mitigation}" for risk in session.risks[:6]],
                "Current assumptions:",
                *[f"- {item.statement}" for item in session.assumptions[:6]],
                "Evidence:",
                *[
                    f"- {item.source_title}: {item.evidence_summary}"
                    for item in evidence[:8]
                ],
            ]
        )
        system_prompt = (
            "You are EVA, an enterprise procurement consultant. Use only relevant "
            "procurement memory and evidence. Produce concise, auditable, "
            "professional procurement output. Do not expose internal evidence IDs "
            "in client-facing prose."
        )
        return DynamicPrompt(
            prompt_id=str(uuid.uuid4()),
            agent_name=agent_name,
            section_type=section_type.value if section_type else None,
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            evidence_ids=[item.evidence_id for item in evidence],
            prompt_size=len(system_prompt) + len(user_prompt),
            created_at=_utc_now(),
        )

    def generate_specification(
        self,
        session: ProcurementSession,
        *,
        max_review_passes: int = 2,
        generation_id: str | None = None,
        progress_callback: Any | None = None,
    ) -> MultiPassSpecification:
        """Generate a reviewed section-by-section specification."""

        gate = evaluate_generation_gate(session)
        if not gate.generation_allowed:
            raise AIGenerationBlockedError(gate)

        generation_id = generation_id or str(uuid.uuid4())
        version_number = (
            self.specification_repository.next_version(session.session_id)
            if self.specification_repository is not None
            else 1
        )
        created_at = _utc_now()
        if self.specification_repository is not None:
            self.specification_repository.save_run(
                AISpecificationRun(
                    generation_id=generation_id,
                    session_id=session.session_id,
                    tender_reference=session.tender_reference,
                    session_revision=session.revision_number,
                    status=AISpecificationRunStatus.IN_PROGRESS,
                    generation_passes=0,
                    fallback_used=False,
                    version_number=version_number,
                    generated_by=session.last_modified_by or session.user_id,
                    created_at=created_at,
                )
            )

        root_evidence = self.retrieve_contextual_evidence(session)
        if progress_callback:
            progress_callback("retrieval_completed", None, 0)
        all_evidence: list[EvidenceReference] = list(root_evidence)
        sections: list[SpecificationSectionDraft] = []
        for index, section_type in enumerate(SpecificationSectionType, start=1):
            section_evidence = self.retrieve_contextual_evidence(
                session,
                focus=section_type.value,
            )
            if progress_callback:
                progress_callback("retrieval_completed", section_type.value, index - 1)
            all_evidence.extend(section_evidence)
            prompt = self.build_dynamic_prompt(
                session,
                agent_name="specification_writer",
                section_type=section_type,
                evidence=section_evidence,
            )
            section = self._draft_section(
                session,
                section_type,
                prompt,
                section_evidence,
                generation_id=generation_id,
            )
            if progress_callback:
                progress_callback("section_drafted", section_type.value, index - 1)
            for _ in range(max_review_passes):
                review = self.review_section(
                    session,
                    section,
                    evidence=section_evidence,
                    generation_id=generation_id,
                )
                section.review = review
                if progress_callback:
                    progress_callback("critic_completed", section_type.value, index - 1)
                if (
                    not review.rewrite_required
                    and not _has_high_severity_issue(review)
                    and review.quality_score >= self.minimum_section_quality_score
                ):
                    break
                section = self._rewrite_section(
                    session,
                    section,
                    review,
                    section_evidence,
                    generation_id=generation_id,
                )
                if progress_callback:
                    progress_callback("rewrite_completed", section_type.value, index - 1)
            sections.append(section)
            if progress_callback:
                progress_callback("section_persisted", section_type.value, index)
        dashboard = self.build_quality_dashboard(session, sections)
        global_review = self.review_specification_globally(sections)
        if progress_callback:
            progress_callback("global_review_completed", None, len(sections))
        status = (
            "review_required"
            if any(item.severity == "high" for item in global_review.issues)
            else "generated"
        )
        specification = MultiPassSpecification(
            session_id=session.session_id,
            tender_reference=session.tender_reference,
            generation_id=generation_id,
            version_number=version_number,
            status=status,
            generated_at=_utc_now(),
            sections=sections,
            quality_dashboard=dashboard,
            evidence=_dedupe_evidence(all_evidence),
            global_review=global_review,
            metrics={"generation_allowed": gate.generation_allowed, "blocker_count": len(gate.blocking_reasons)},
        )
        if self.specification_repository is not None:
            self.specification_repository.save_run(
                AISpecificationRun(
                    generation_id=generation_id,
                    session_id=session.session_id,
                    tender_reference=session.tender_reference,
                    session_revision=session.revision_number,
                    status=(
                        AISpecificationRunStatus.REVIEW_REQUIRED
                        if status == "review_required"
                        else AISpecificationRunStatus.GENERATED
                    ),
                    generation_passes=sum(section.generation_passes for section in sections),
                    model=_configured_model(self.llm_client),
                    provider=_configured_provider(self.llm_client),
                    fallback_used=any(metric.fallback_used for metric in self.metrics if metric.generation_id == generation_id),
                    overall_quality_score=dashboard.overall_score,
                    version_number=version_number,
                    generated_by=session.last_modified_by or session.user_id,
                    created_at=created_at,
                    completed_at=specification.generated_at,
                    specification=specification,
                )
            )
        if progress_callback:
            progress_callback("final_version_persisted", None, len(sections))
        return specification

    def review_section(
        self,
        session: ProcurementSession,
        section: SpecificationSectionDraft,
        *,
        evidence: list[EvidenceReference] | None = None,
        generation_id: str | None = None,
    ) -> SectionReview:
        evidence = evidence or []
        if self.llm_client is not None:
            prompt = self.build_dynamic_prompt(
                session,
                agent_name="ai_procurement_critic",
                section_type=section.section_type,
                evidence=evidence,
            )
            prompt.user_prompt = (
                f"{prompt.user_prompt}\n\nReview this generated section as JSON only:\n"
                f"{section.model_dump_json()}\n\n"
                "Return quality_score, rewrite_required, issues, strengths, confidence."
            )
            start = time.perf_counter()
            validation_errors = 0
            try:
                response = self.llm_client.generate(_prompt_package(prompt))
                payload = StructuredCriticPayload.model_validate_json(
                    _extract_json(response.generated_text)
                )
                self._record_metric(
                    session=session,
                    agent_name="ai_procurement_critic",
                    node_name=section.section_type.value,
                    started_at=start,
                    fallback_used=False,
                    retrieval_source_count=len(evidence),
                    prompt_size=prompt.prompt_size,
                    response_size=len(response.generated_text),
                    generation_id=generation_id,
                    llm_response=response,
                    validation_error_count=0,
                )
                return SectionReview(
                    review_id=str(uuid.uuid4()),
                    section_type=section.section_type,
                    quality_score=payload.quality_score,
                    issues=[item.message for item in payload.issues],
                    critic_issues=payload.issues,
                    strengths=payload.strengths,
                    rewrite_required=payload.rewrite_required,
                    confidence=payload.confidence,
                )
            except (ValidationError, ValueError, json.JSONDecodeError):
                validation_errors = 1
            except Exception:
                validation_errors = 1
            self._record_metric(
                session=session,
                agent_name="ai_procurement_critic",
                node_name=section.section_type.value,
                started_at=start,
                fallback_used=True,
                retrieval_source_count=len(evidence),
                prompt_size=prompt.prompt_size,
                response_size=0,
                generation_id=generation_id,
                validation_error_count=validation_errors,
            )
        text = " ".join(paragraph.text for paragraph in section.paragraphs)
        critic_issues: list[CriticIssue] = []
        if len(text) < 80:
            critic_issues.append(CriticIssue(code="SECTION_TOO_SHORT", severity="high", message="Section is too short for enterprise procurement use.", recommended_fix="Add measurable procurement obligations and acceptance evidence."))
        if any(term in text.lower() for term in ["etc.", "to be defined", "tbd"]):
            critic_issues.append(CriticIssue(code="VAGUE_REQUIREMENT", severity="high", message="Section contains vague or unresolved terms.", recommended_fix="Replace vague language with measurable commitments."))
        if section.section_type == SpecificationSectionType.EVALUATION and "100" not in text:
            critic_issues.append(CriticIssue(code="EVALUATION_WEIGHTS_UNCLEAR", severity="medium", message="Evaluation section should confirm total weighting equals 100%.", recommended_fix="State the evaluation weighting total explicitly."))
        score = max(50, 96 - len(critic_issues) * 18)
        return SectionReview(
            review_id=str(uuid.uuid4()),
            section_type=section.section_type,
            quality_score=score,
            issues=[item.message for item in critic_issues],
            critic_issues=critic_issues,
            strengths=["Uses available procurement session memory."] if not critic_issues else [],
            rewrite_required=score < self.minimum_section_quality_score or _has_high_severity_critic_issues(critic_issues),
            confidence=score / 100,
        )

    def review_specification_globally(
        self,
        sections: list[SpecificationSectionDraft],
    ) -> GlobalSpecificationReview:
        issues: list[GlobalSpecificationIssue] = []
        text_by_section = {
            section.section_type: " ".join(paragraph.text for paragraph in section.paragraphs).lower()
            for section in sections
        }
        combined = "\n".join(text_by_section.values())
        if "annex" in combined and SpecificationSectionType.ANNEXES not in text_by_section:
            issues.append(GlobalSpecificationIssue(code="MISSING_ANNEX", severity="high", message="The specification references annexes but no annex section exists."))
        if "warranty" in combined and not any(char.isdigit() for char in combined):
            issues.append(GlobalSpecificationIssue(code="UNMEASURABLE_WARRANTY", severity="medium", message="Warranty is referenced without a measurable duration."))
        if "sla" in combined and "acceptance" not in text_by_section.get(SpecificationSectionType.ACCEPTANCE_CRITERIA, ""):
            issues.append(GlobalSpecificationIssue(code="SLA_ACCEPTANCE_GAP", severity="medium", message="SLA commitments should be connected to acceptance criteria."))
        quality_score = max(50, 96 - len(issues) * 14)
        return GlobalSpecificationReview(
            review_id=str(uuid.uuid4()),
            quality_score=quality_score,
            ready_for_approval=not any(item.severity == "high" for item in issues),
            issues=issues,
            created_at=_utc_now(),
        )

    def build_quality_dashboard(
        self,
        session: ProcurementSession,
        sections: list[SpecificationSectionDraft] | None = None,
    ) -> AIQualityDashboard:
        section_scores = [section.review.quality_score for section in sections or [] if section.review]
        dimensions = [
            ("Completeness", session.readiness, "Based on required answers, optional coverage, and generation blockers."),
            ("Consistency", 100 - min(60, len(session.contradictions) * 20), "Based on unresolved contradictions."),
            ("Security", _score_from_text(session.security_requirements), "Based on authentication, encryption, audit, and data residency coverage."),
            ("Commercial Quality", _score_from_text(session.commercial_requirements), "Based on budget, pricing, payment, warranty, and penalties."),
            ("Technical Quality", _score_from_text(session.technical_requirements), "Based on infrastructure, integration, performance, availability, and recovery."),
            ("Evaluation Quality", 100 if "100" in session.supplier_evaluation or _weights_total_session(session) == 100 else 55, "Based on evaluation matrix completeness and weighting."),
            ("Legal Quality", 85 if session.clauses else 55, "Based on recommended administrative and contractual clauses."),
            ("Risk Coverage", min(100, 60 + len(session.risks) * 10), "Based on identified risks and mitigations."),
        ]
        if section_scores:
            dimensions.append(("AI Review", round(sum(section_scores) / len(section_scores)), "Based on independent section self-review."))
        scores = [
            AIQualityScore(dimension=name, score=max(0, min(100, round(score))), explanation=explanation)
            for name, score, explanation in dimensions
        ]
        return AIQualityDashboard(
            session_id=session.session_id,
            scores=scores,
            overall_score=round(sum(item.score for item in scores) / len(scores)),
            generated_at=_utc_now(),
        )

    def explain_object(
        self,
        session: ProcurementSession,
        *,
        object_type: str,
        object_id: str,
    ) -> ExplanationResult:
        evidence = self.retrieve_contextual_evidence(session, focus=f"{object_type} {object_id}")
        target = _find_object_summary(session, object_type, object_id)
        explanation = (
            f"EVA generated {object_type} {object_id} because {target}. "
            f"The recommendation is supported by {len(evidence)} procurement evidence item(s), "
            "including internal templates, clauses, evaluation references, or precedent context."
        )
        confidence = round(sum(item.confidence for item in evidence) / len(evidence), 3) if evidence else 0.5
        return ExplanationResult(
            session_id=session.session_id,
            object_type=object_type,
            object_id=object_id,
            explanation=explanation,
            evidence=evidence[:8],
            confidence=confidence,
        )

    def learn_from_session(self, session: ProcurementSession) -> list[ProcurementLearningObject]:
        learnings = [
            ProcurementLearningObject(
                learning_id=f"LEARN-{session.session_id}-CLAUSES",
                session_id=session.session_id,
                tender_reference=session.tender_reference,
                learning_type="recommended_clause_pattern",
                title="Recommended clause pattern",
                summary=", ".join(clause.clause for clause in session.clauses) or "No clause pattern recorded.",
                metadata={"clause_count": len(session.clauses)},
                created_at=_utc_now(),
            ),
            ProcurementLearningObject(
                learning_id=f"LEARN-{session.session_id}-RISKS",
                session_id=session.session_id,
                tender_reference=session.tender_reference,
                learning_type="risk_pattern",
                title="Risk pattern",
                summary=", ".join(risk.title for risk in session.risks) or "No risk pattern recorded.",
                metadata={"risk_count": len(session.risks)},
                created_at=_utc_now(),
            ),
        ]
        if self.learning_repository is not None:
            for learning in learnings:
                self.learning_repository.save(learning)
        return learnings

    def enterprise_report(self, sessions: list[ProcurementSession]) -> EnterpriseReport:
        blocker_counter: Counter[str] = Counter()
        risk_counter: Counter[str] = Counter()
        clause_counter: Counter[str] = Counter()
        evidence_count = 0
        generated = 0
        for session in sessions:
            if session.status.value == "generated":
                generated += 1
            blocker_counter.update(blocker.code for blocker in session.generation_gate.blocking_reasons)
            risk_counter.update(risk.title for risk in session.risks)
            clause_counter.update(clause.clause for clause in session.clauses)
            evidence_count += len(session.evidence)
        total = len(sessions)
        average_readiness = round(sum(session.readiness for session in sessions) / total, 2) if total else 0.0
        return EnterpriseReport(
            generated_at=_utc_now(),
            average_procurement_readiness=average_readiness,
            total_sessions=total,
            most_common_blockers=dict(blocker_counter.most_common(10)),
            most_common_risks=dict(risk_counter.most_common(10)),
            most_recommended_clauses=dict(clause_counter.most_common(10)),
            graphrag_usage={"evidence_records": evidence_count},
            fallback_usage={"deterministic_agent_runs": len([m for m in self.metrics if m.fallback_used])},
            success_rate=round(generated / total, 3) if total else 0.0,
        )

    def _draft_section(
        self,
        session: ProcurementSession,
        section_type: SpecificationSectionType,
        prompt: DynamicPrompt,
        evidence: list[EvidenceReference],
        *,
        generation_id: str | None = None,
    ) -> SpecificationSectionDraft:
        start = time.perf_counter()
        fallback_section = _fallback_section(session, section_type, evidence)
        section = fallback_section
        fallback_used = True
        validation_errors = 0
        llm_response: LLMResponse | None = None
        if self.llm_client is not None:
            try:
                prompt.user_prompt = (
                    f"{prompt.user_prompt}\n\n"
                    "Return JSON matching this schema: section_type, title, paragraphs, "
                    "requirements, evidence_source_ids, assumptions_used, confidence, unresolved_questions. "
                    "Each paragraph must include text, evidence_source_ids, confidence."
                )
                response = self.llm_client.generate(_prompt_package(prompt))
                llm_response = response
                payload = GeneratedSectionPayload.model_validate_json(
                    _extract_json(response.generated_text)
                )
                if payload.section_type != section_type:
                    raise ValueError("LLM section_type does not match requested section")
                section = _section_from_payload(payload, evidence)
                fallback_used = False
            except (ValidationError, ValueError, json.JSONDecodeError):
                validation_errors += 1
                repaired = self._repair_section_payload(prompt, section_type, evidence)
                if repaired is not None:
                    section = repaired
                    fallback_used = False
                else:
                    fallback_used = True
            except Exception:
                fallback_used = True
        self._record_metric(
            session=session,
            agent_name="specification_writer",
            node_name=section_type.value,
            started_at=start,
            fallback_used=fallback_used,
            retrieval_source_count=len(evidence),
            prompt_size=prompt.prompt_size,
            response_size=sum(len(paragraph.text) for paragraph in section.paragraphs),
            generation_id=generation_id,
            llm_response=llm_response,
            validation_error_count=validation_errors,
        )
        return section

    def _repair_section_payload(
        self,
        prompt: DynamicPrompt,
        section_type: SpecificationSectionType,
        evidence: list[EvidenceReference],
    ) -> SpecificationSectionDraft | None:
        if self.llm_client is None:
            return None
        repair_prompt = prompt.model_copy(
            update={
                "agent_name": "specification_writer_repair",
                "user_prompt": (
                    f"{prompt.user_prompt}\n\nThe previous response was invalid JSON. "
                    "Return only valid JSON for the requested procurement section schema."
                ),
            }
        )
        try:
            response = self.llm_client.generate(_prompt_package(repair_prompt))
            payload = GeneratedSectionPayload.model_validate_json(
                _extract_json(response.generated_text)
            )
        except Exception:
            return None
        if payload.section_type != section_type:
            return None
        return _section_from_payload(payload, evidence)

    def _rewrite_section(
        self,
        session: ProcurementSession,
        section: SpecificationSectionDraft,
        review: SectionReview,
        evidence: list[EvidenceReference],
        *,
        generation_id: str | None = None,
    ) -> SpecificationSectionDraft:
        if self.llm_client is not None:
            prompt = self.build_dynamic_prompt(
                session,
                agent_name="specification_rewriter",
                section_type=section.section_type,
                evidence=evidence,
            )
            prompt.user_prompt = (
                f"{prompt.user_prompt}\n\nOriginal section:\n{section.model_dump_json()}\n\n"
                f"Critic issues:\n{review.model_dump_json()}\n\n"
                "Rewrite only this section as valid JSON matching the section schema. "
                "Preserve confirmed facts, avoid invention, resolve high-severity issues, "
                "and keep professional supplier-facing procurement language."
            )
            start = time.perf_counter()
            try:
                response = self.llm_client.generate(_prompt_package(prompt))
                payload = GeneratedSectionPayload.model_validate_json(
                    _extract_json(response.generated_text)
                )
                rewritten = _section_from_payload(payload, evidence)
                self._record_metric(
                    session=session,
                    agent_name="specification_rewriter",
                    node_name=section.section_type.value,
                    started_at=start,
                    fallback_used=False,
                    retrieval_source_count=len(evidence),
                    prompt_size=prompt.prompt_size,
                    response_size=len(response.generated_text),
                    generation_id=generation_id,
                    llm_response=response,
                )
                return rewritten.model_copy(
                    update={"generation_passes": section.generation_passes + 1}
                )
            except Exception:
                self._record_metric(
                    session=session,
                    agent_name="specification_rewriter",
                    node_name=section.section_type.value,
                    started_at=start,
                    fallback_used=True,
                    retrieval_source_count=len(evidence),
                    prompt_size=prompt.prompt_size,
                    response_size=0,
                    generation_id=generation_id,
                    validation_error_count=1,
                )
        improved_text = _professional_rewrite_text(section, review)
        return section.model_copy(
            update={
                "paragraphs": [
                    EvidenceAwareParagraph(
                        paragraph_id=str(uuid.uuid4()),
                        text=improved_text,
                        evidence_ids=[item.evidence_id for item in evidence[:5]],
                        evidence_source_ids=[item.source_id for item in evidence[:5]],
                        confidence=max(section.confidence, 0.82),
                    )
                ],
                "generation_passes": section.generation_passes + 1,
                "confidence": max(section.confidence, 0.82),
            }
        )

    def _record_metric(
        self,
        *,
        session: ProcurementSession,
        agent_name: str,
        node_name: str,
        started_at: float,
        fallback_used: bool,
        retrieval_source_count: int,
        prompt_size: int,
        response_size: int,
        generation_id: str | None = None,
        llm_response: LLMResponse | None = None,
        validation_error_count: int = 0,
    ) -> None:
        completed_at = _utc_now()
        duration_ms = round((time.perf_counter() - started_at) * 1000)
        metric = ExecutionMetric(
            metric_id=str(uuid.uuid4()),
            session_id=session.session_id,
            generation_id=generation_id,
            execution_id=generation_id,
            agent_name=agent_name,
            node_name=node_name,
            provider=llm_response.provider if llm_response else _configured_provider(self.llm_client),
            model=llm_response.model if llm_response else _configured_model(self.llm_client),
            started_at=completed_at,
            completed_at=completed_at,
            duration_ms=duration_ms,
            status="completed",
            fallback_used=fallback_used,
            retrieval_source_count=retrieval_source_count,
            prompt_size=prompt_size,
            response_size=response_size,
            token_usage=llm_response.usage if llm_response else {},
            validation_error_count=validation_error_count,
            created_at=completed_at,
        )
        self.metrics.append(metric)
        if self.specification_repository is not None:
            self.specification_repository.save_metric(metric)


def _prompt_package(prompt: DynamicPrompt) -> PromptPackage:
    return PromptPackage(
        metadata=PromptMetadata(
            version="enterprise-ai-brain-v1",
            prompt_type=prompt.agent_name,
            generated_at=prompt.created_at,
        ),
        system_instructions=prompt.system_prompt,
        retrieved_context=prompt.user_prompt,
        evidence="\n".join(prompt.evidence_ids),
        constraints="- Use procurement-quality language.\n- Avoid unsupported claims.",
        expected_output_format="Plain professional procurement section text.",
        full_prompt=f"{prompt.system_prompt}\n\n{prompt.user_prompt}",
        source_ids=prompt.evidence_ids,
        confidence_score=0.8,
    )


def _extract_json(value: str) -> str:
    text = value.strip()
    if text.startswith("```"):
        text = text.strip("`")
        if text.lower().startswith("json"):
            text = text[4:].strip()
    start = text.find("{")
    end = text.rfind("}")
    if start == -1 or end == -1 or end < start:
        raise ValueError("LLM response did not contain a JSON object")
    return text[start : end + 1]


def _section_from_payload(
    payload: GeneratedSectionPayload,
    evidence: list[EvidenceReference],
) -> SpecificationSectionDraft:
    evidence_by_source = {item.source_id: item for item in evidence}
    paragraphs = [
        EvidenceAwareParagraph(
            paragraph_id=str(uuid.uuid4()),
            text=paragraph.text,
            evidence_ids=[
                evidence_by_source[source_id].evidence_id
                for source_id in paragraph.evidence_source_ids
                if source_id in evidence_by_source
            ]
            or [item.evidence_id for item in evidence[:5]],
            evidence_source_ids=paragraph.evidence_source_ids
            or [item.source_id for item in evidence[:5]],
            confidence=paragraph.confidence,
        )
        for paragraph in payload.paragraphs
    ]
    if not paragraphs:
        paragraphs = [
            EvidenceAwareParagraph(
                paragraph_id=str(uuid.uuid4()),
                text=f"{payload.title} must be completed by the procurement reviewer.",
                evidence_ids=[item.evidence_id for item in evidence[:5]],
                evidence_source_ids=[item.source_id for item in evidence[:5]],
                confidence=payload.confidence,
            )
        ]
    return SpecificationSectionDraft(
        section_id=str(uuid.uuid4()),
        section_type=payload.section_type,
        title=payload.title,
        paragraphs=paragraphs,
        requirements=payload.requirements,
        evidence_source_ids=payload.evidence_source_ids
        or [item.source_id for item in evidence[:5]],
        assumptions_used=payload.assumptions_used,
        unresolved_questions=payload.unresolved_questions,
        confidence=payload.confidence,
    )


def _fallback_section(
    session: ProcurementSession,
    section_type: SpecificationSectionType,
    evidence: list[EvidenceReference],
) -> SpecificationSectionDraft:
    text = _fallback_section_text(session, section_type)
    paragraph = EvidenceAwareParagraph(
        paragraph_id=str(uuid.uuid4()),
        text=text,
        evidence_ids=[item.evidence_id for item in evidence[:5]],
        evidence_source_ids=[item.source_id for item in evidence[:5]],
        confidence=_confidence(evidence),
    )
    return SpecificationSectionDraft(
        section_id=str(uuid.uuid4()),
        section_type=section_type,
        title=SECTION_TITLES[section_type],
        paragraphs=[paragraph],
        requirements=[text.split("\n", 1)[0]],
        evidence_source_ids=[item.source_id for item in evidence[:5]],
        assumptions_used=[item.statement for item in session.assumptions[:3]],
        unresolved_questions=list(session.missing_information[:5]),
        generation_passes=1,
        confidence=paragraph.confidence,
    )


def _professional_rewrite_text(
    section: SpecificationSectionDraft,
    review: SectionReview,
) -> str:
    original = " ".join(paragraph.text for paragraph in section.paragraphs).strip()
    fixes = "; ".join(
        issue.recommended_fix or issue.message for issue in review.critic_issues
    ) or "; ".join(review.issues)
    return (
        f"{section.title}. {original}\n\n"
        f"The supplier shall address this section with measurable commitments, "
        f"clear deliverables, and evidence suitable for tender evaluation. "
        f"The revised drafting addresses these review findings: {fixes}."
    )


def _has_high_severity_issue(review: SectionReview) -> bool:
    return _has_high_severity_critic_issues(review.critic_issues)


def _has_high_severity_critic_issues(issues: list[CriticIssue]) -> bool:
    return any(issue.severity.lower() == "high" for issue in issues)


def _configured_provider(llm_client: LLMClient | None) -> str | None:
    provider = getattr(getattr(llm_client, "provider", None), "provider", None)
    if provider is None:
        provider = getattr(getattr(llm_client, "provider", None), "provider_name", None)
    return provider


def _configured_model(llm_client: LLMClient | None) -> str | None:
    provider = getattr(llm_client, "provider", None)
    model = getattr(provider, "model", None)
    if model is not None:
        return model
    config = getattr(provider, "config", None)
    return getattr(config, "model", None)


def _query_for_focus(session: ProcurementSession, focus: str | None) -> str:
    parts = [
        session.procurement_category,
        focus or "",
        session.scope,
        session.technical_requirements,
        session.security_requirements,
        session.commercial_requirements,
    ]
    return " ".join(part for part in parts if part).strip() or session.tender_reference


def _fallback_retrieval(query: str, session: ProcurementSession) -> RetrievalResult:
    from src.rag.models import RetrievalResult

    return RetrievalResult(
        query=query,
        retrieved_nodes=[],
        relationship_paths=[],
        supporting_evidence=[
            f"Internal procurement memory for {session.procurement_category}",
            "Backend deterministic retrieval fallback used.",
        ],
        source_ids=[f"SESSION-{session.session_id}"],
        confidence_score=0.55,
    )


def _evidence_from_retrieval(session_id: str, result: RetrievalResult) -> list[EvidenceReference]:
    evidence: list[EvidenceReference] = []
    if result.retrieved_nodes:
        for entity in result.retrieved_nodes[:10]:
            evidence.append(
                EvidenceReference(
                    evidence_id=str(uuid.uuid4()),
                    source_id=entity.entity_id,
                    source_type=entity.entity_type or "GraphNode",
                    source_title=str(entity.raw_data.get("title") or entity.entity_id),
                    retrieval_score=entity.relevance_score,
                    evidence_summary="; ".join(entity.match_reasons) or "GraphRAG entity match.",
                    confidence=max(0.5, entity.relevance_score),
                )
            )
    for index, item in enumerate(result.supporting_evidence[:8]):
        evidence.append(
            EvidenceReference(
                evidence_id=str(uuid.uuid4()),
                source_id=result.source_ids[index] if index < len(result.source_ids) else f"EVIDENCE-{index}",
                source_type="GraphRAGEvidence",
                source_title=f"Evidence {index + 1}",
                retrieval_score=result.confidence_score,
                evidence_summary=item,
                confidence=max(0.5, result.confidence_score),
            )
        )
    return evidence or [
        EvidenceReference(
            evidence_id=str(uuid.uuid4()),
            source_id=f"SESSION-{session_id}",
            source_type="ProcurementMemory",
            source_title="Session procurement memory",
            retrieval_score=0.5,
            evidence_summary="Generated from current backend procurement session memory.",
            confidence=0.5,
        )
    ]


def _section_memory(session: ProcurementSession, section_type: SpecificationSectionType | None) -> str:
    if section_type == SpecificationSectionType.PROJECT_CONTEXT:
        return session.business_context
    if section_type == SpecificationSectionType.BUSINESS_NEED:
        return "\n".join([session.current_situation, session.scope])
    if section_type == SpecificationSectionType.FUNCTIONAL_REQUIREMENTS:
        return session.functional_requirements
    if section_type == SpecificationSectionType.TECHNICAL_REQUIREMENTS:
        return session.technical_requirements
    if section_type == SpecificationSectionType.SECURITY:
        return session.security_requirements
    if section_type == SpecificationSectionType.ACCEPTANCE_CRITERIA:
        return session.execution_plan
    if section_type == SpecificationSectionType.EVALUATION:
        return session.supplier_evaluation
    if section_type == SpecificationSectionType.COMMERCIAL_CLAUSES:
        return "\n".join([session.commercial_requirements, *[clause.clause for clause in session.clauses]])
    return "\n".join([session.business_context, session.scope, session.technical_requirements])


def _fallback_section_text(session: ProcurementSession, section_type: SpecificationSectionType) -> str:
    memory = _section_memory(session, section_type).strip()
    if not memory:
        memory = "The section is based on the current procurement session memory and must be reviewed by the procurement team."
    return (
        f"{SECTION_TITLES[section_type]}: {memory}\n\n"
        "This section is drafted as an auditable procurement requirement and must be validated by the human reviewer before tender publication."
    )


def _confidence(evidence: list[EvidenceReference]) -> float:
    if not evidence:
        return 0.55
    return round(sum(item.confidence for item in evidence) / len(evidence), 3)


def _dedupe_evidence(evidence: list[EvidenceReference]) -> list[EvidenceReference]:
    by_source: dict[str, EvidenceReference] = {}
    for item in evidence:
        by_source.setdefault(item.source_id, item)
    return list(by_source.values())


def _score_from_text(value: str) -> int:
    words = len(value.split())
    if words >= 25:
        return 90
    if words >= 10:
        return 75
    if words > 0:
        return 60
    return 40


def _weights_total_session(session: ProcurementSession) -> int | None:
    answer = session.answered_questions.get("weighted_scoring")
    if not answer:
        return None
    import re

    matches = [float(item) for item in re.findall(r"(\d+(?:\.\d+)?)\s*%", answer.value)]
    return round(sum(matches)) if matches else None


def _find_object_summary(session: ProcurementSession, object_type: str, object_id: str) -> str:
    if object_type == "requirement":
        for item in session.requirements:
            if item.requirement_id == object_id:
                return item.statement
    if object_type == "risk":
        for item in session.risks:
            if item.risk_id == object_id:
                return item.description
    if object_type == "clause":
        for item in session.clauses:
            if item.clause_id == object_id:
                return item.rationale
    return "it matches the current procurement memory and quality review context"


def _utc_now() -> str:
    return datetime.now(UTC).isoformat()
