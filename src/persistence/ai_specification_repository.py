"""SQLite repository for AI-generated procurement specifications."""

from __future__ import annotations

import json
from typing import Any

from src.ai_brain.models import (
    SECTION_TITLES,
    AIGenerationJob,
    AIGenerationJobStatus,
    AISectionReviewRecord,
    AISpecificationRun,
    AISpecificationRunStatus,
    ExecutionMetric,
    MultiPassSpecification,
    SectionReviewDecision,
    SpecificationNotReadyError,
    SpecificationSectionDraft,
    SpecificationSubmittedError,
)
from src.persistence.database import EVADatabase
from src.persistence.validation_repository import write_validation_record
from src.validation.models import ValidationRecord


# Written out for SQL: these jobs have a thread working on them.
ACTIVE_JOB_STATUSES = "('queued', 'running', 'reviewing', 'rewriting')"


class SQLiteAISpecificationRepository:
    """Persist AI specification versions and execution metrics."""

    def __init__(self, database: EVADatabase) -> None:
        self.database = database

    def create_run(
        self, run: AISpecificationRun, *, expected_latest: str | None = None
    ) -> AISpecificationRun | None:
        """Store a new version under the next number, or reopen a stopped one.

        With `expected_latest`, None means another version was created since.
        """

        connection = self.database.connect()
        try:
            # Take the write lock first, so two versions never get the same number.
            connection.execute("BEGIN IMMEDIATE")
            existing = connection.execute(
                "SELECT * FROM ai_specification_runs WHERE generation_id = ?",
                (run.generation_id,),
            ).fetchone()
            if existing is not None:
                run = self._run_from_row(existing).model_copy(update={"status": run.status})
            else:
                self._refuse_if_submitted(connection, run.session_id)
                latest = self._latest_row(connection, run.session_id)
                if expected_latest is not None and (
                    latest is None or latest["generation_id"] != expected_latest
                ):
                    return None
                number = connection.execute(
                    """
                    SELECT COALESCE(MAX(version_number), 0) + 1 AS next_version
                    FROM ai_specification_runs WHERE session_id = ?
                    """,
                    (run.session_id,),
                ).fetchone()["next_version"]
                run = run.model_copy(update={"version_number": int(number)})
                if run.specification is not None:
                    run.specification.version_number = run.version_number
                    self._supersede_older(connection, run)
            self._write_run(connection, run)
            connection.commit()
            return run
        finally:
            connection.close()

    def submit_run(
        self, run: AISpecificationRun, request: ValidationRecord, *, submitted_by: str
    ) -> AISpecificationRun:
        """Freeze the latest version and store its validation request, together."""

        connection = self.database.connect()
        try:
            connection.execute("BEGIN IMMEDIATE")
            latest = self._latest_row(connection, run.session_id)
            if (
                latest is None
                or latest["generation_id"] != run.generation_id
                or self._active_job_row(connection, run.session_id) is not None
            ):
                raise SpecificationNotReadyError(
                    "Une version plus récente existe ou est en cours de rédaction."
                )
            _require_ready(self._run_from_row(latest))
            write_validation_record(connection, request)
            connection.execute(
                """
                UPDATE ai_specification_runs
                SET status = 'submitted', validation_id = ?, submitted_at = ?,
                    submitted_by_name = ?
                WHERE generation_id = ?
                """,
                (request.validation_id, request.created_at, submitted_by, run.generation_id),
            )
            connection.commit()
        finally:
            connection.close()
        return self.get_run(run.generation_id)

    def _latest_row(self, connection: Any, session_id: str) -> Any:
        return connection.execute(
            """
            SELECT * FROM ai_specification_runs
            WHERE session_id = ? AND status != 'failed'
            ORDER BY version_number DESC LIMIT 1
            """,
            (session_id,),
        ).fetchone()

    def _refuse_if_submitted(self, connection: Any, session_id: str) -> None:
        if connection.execute(
            "SELECT 1 FROM ai_specification_runs WHERE session_id = ? AND status = 'submitted'",
            (session_id,),
        ).fetchone():
            raise SpecificationSubmittedError

    def complete_run(self, run: AISpecificationRun) -> None:
        """Store a finished version. Older ones stay readable as superseded."""

        connection = self.database.connect()
        try:
            self._write_run(connection, run)
            self._supersede_older(connection, run)
            connection.commit()
        finally:
            connection.close()

    def _supersede_older(self, connection: Any, run: AISpecificationRun) -> None:
        connection.execute(
            """
            UPDATE ai_specification_runs SET status = 'superseded'
            WHERE session_id = ? AND version_number < ?
              AND status IN ('generated', 'review_required')
            """,
            (run.session_id, run.version_number),
        )

    def save_section(
        self, generation_id: str, session_id: str, section: SpecificationSectionDraft
    ) -> None:
        """Keep a finished section, so a stopped job can continue after it."""

        connection = self.database.connect()
        try:
            connection.execute(
                "DELETE FROM ai_specification_sections WHERE generation_id = ? AND section_type = ?",
                (generation_id, section.section_type.value),
            )
            self._write_section(connection, generation_id, session_id, section)
            connection.commit()
        finally:
            connection.close()

    def list_sections(self, generation_id: str) -> list[SpecificationSectionDraft]:
        connection = self.database.connect()
        try:
            rows = connection.execute(
                "SELECT section_json FROM ai_specification_sections WHERE generation_id = ?",
                (generation_id,),
            ).fetchall()
        finally:
            connection.close()
        return [SpecificationSectionDraft.model_validate_json(row["section_json"]) for row in rows]

    def save_run(self, run: AISpecificationRun) -> None:
        connection = self.database.connect()
        try:
            self._write_run(connection, run)
            connection.commit()
        finally:
            connection.close()

    def _write_run(self, connection: Any, run: AISpecificationRun) -> None:
        connection.execute(
            """
            INSERT INTO ai_specification_runs (
                generation_id,
                session_id,
                tender_reference,
                session_revision,
                status,
                generation_passes,
                model,
                provider,
                fallback_used,
                overall_quality_score,
                version_number,
                parent_generation_id,
                change_summary,
                generated_by,
                created_at,
                completed_at,
                specification_json
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(generation_id) DO UPDATE SET
                status = excluded.status,
                generation_passes = excluded.generation_passes,
                model = excluded.model,
                provider = excluded.provider,
                fallback_used = excluded.fallback_used,
                overall_quality_score = excluded.overall_quality_score,
                completed_at = excluded.completed_at,
                specification_json = excluded.specification_json
            """,
            (
                run.generation_id,
                run.session_id,
                run.tender_reference,
                run.session_revision,
                run.status.value,
                run.generation_passes,
                run.model,
                run.provider,
                1 if run.fallback_used else 0,
                run.overall_quality_score,
                run.version_number,
                run.parent_generation_id,
                run.change_summary,
                run.generated_by,
                run.created_at,
                run.completed_at,
                run.specification.model_dump_json() if run.specification else None,
            ),
        )
        if run.specification is not None:
            self._save_specification_parts(connection, run.generation_id, run.specification)

    def create_job(self, job: AIGenerationJob) -> tuple[AIGenerationJob, bool]:
        """Store a job unless its session already has an active one, then returned."""

        connection = self.database.connect()
        try:
            connection.execute("BEGIN IMMEDIATE")
            active = self._active_job_row(connection, job.session_id)
            if active is not None:
                return self._job_from_row(active), False
            self._refuse_if_submitted(connection, job.session_id)
            self._write_job(connection, job)
            connection.commit()
            return job, True
        finally:
            connection.close()

    def update_active_job(self, job: AIGenerationJob) -> bool:
        """Record progress. False when the job was stopped or restarted meanwhile."""

        connection = self.database.connect()
        try:
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute(
                f"""
                SELECT 1 FROM ai_generation_jobs
                WHERE job_id = ? AND retry_count = ? AND status IN {ACTIVE_JOB_STATUSES}
                """,
                (job.job_id, job.retry_count),
            ).fetchone()
            if row is None:
                return False
            self._write_job(connection, job)
            connection.commit()
            return True
        finally:
            connection.close()

    def finish_job(self, job: AIGenerationJob) -> bool:
        """Stop an active job without a result, along with its unfinished version."""

        if not self.update_active_job(job):
            return False
        self._fail_unfinished_runs(job.generation_id)
        return True

    def restart_job(self, job: AIGenerationJob) -> bool:
        """Reopen a stopped job, if it is the latest and nothing else is running."""

        connection = self.database.connect()
        try:
            connection.execute("BEGIN IMMEDIATE")
            self._refuse_if_submitted(connection, job.session_id)
            latest = connection.execute(
                """
                SELECT job_id, status, retry_count FROM ai_generation_jobs
                WHERE session_id = ? ORDER BY rowid DESC LIMIT 1
                """,
                (job.session_id,),
            ).fetchone()
            if (
                latest is None
                or latest["job_id"] != job.job_id
                or latest["retry_count"] != job.retry_count - 1
                or latest["status"] not in {"failed", "cancelled", "interrupted", "paused"}
            ):
                return False
            self._write_job(connection, job)
            connection.commit()
            return True
        finally:
            connection.close()

    def interrupt_active_jobs(self, now: str) -> int:
        """Mark the jobs a stopped server left behind. Call it only at startup."""

        connection = self.database.connect()
        try:
            cursor = connection.execute(
                f"""
                UPDATE ai_generation_jobs
                SET status = 'interrupted', updated_at = ?, completed_at = ?
                WHERE status IN {ACTIVE_JOB_STATUSES}
                """,
                (now, now),
            )
            connection.commit()
        finally:
            connection.close()
        self._fail_unfinished_runs(None)
        return cursor.rowcount

    def latest_job(self, session_id: str) -> AIGenerationJob | None:
        connection = self.database.connect()
        try:
            row = connection.execute(
                """
                SELECT * FROM ai_generation_jobs
                WHERE session_id = ? ORDER BY rowid DESC LIMIT 1
                """,
                (session_id,),
            ).fetchone()
        finally:
            connection.close()
        return self._job_from_row(row) if row else None

    def _fail_unfinished_runs(self, generation_id: str | None) -> None:
        connection = self.database.connect()
        try:
            connection.execute(
                """
                UPDATE ai_specification_runs SET status = 'failed'
                WHERE status = 'in_progress' AND (? IS NULL OR generation_id = ?)
                """,
                (generation_id, generation_id),
            )
            connection.commit()
        finally:
            connection.close()

    def save_job(self, job: AIGenerationJob) -> None:
        connection = self.database.connect()
        try:
            self._write_job(connection, job)
            connection.commit()
        finally:
            connection.close()

    def _write_job(self, connection: Any, job: AIGenerationJob) -> None:
        connection.execute(
            """
            INSERT INTO ai_generation_jobs (
                job_id,
                generation_id,
                session_id,
                status,
                current_section,
                completed_sections,
                total_sections,
                progress_percent,
                started_at,
                updated_at,
                completed_at,
                error_code,
                error_message,
                retry_count,
                cancellation_requested,
                last_successful_step,
                specification_json
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(job_id) DO UPDATE SET
                generation_id = excluded.generation_id,
                status = excluded.status,
                current_section = excluded.current_section,
                completed_sections = excluded.completed_sections,
                total_sections = excluded.total_sections,
                progress_percent = excluded.progress_percent,
                started_at = excluded.started_at,
                updated_at = excluded.updated_at,
                completed_at = excluded.completed_at,
                error_code = excluded.error_code,
                error_message = excluded.error_message,
                retry_count = excluded.retry_count,
                cancellation_requested = excluded.cancellation_requested,
                last_successful_step = excluded.last_successful_step,
                specification_json = excluded.specification_json
            """,
            (
                job.job_id,
                job.generation_id,
                job.session_id,
                job.status.value,
                job.current_section,
                job.completed_sections,
                job.total_sections,
                job.progress_percent,
                job.started_at,
                job.updated_at,
                job.completed_at,
                job.error_code,
                job.error_message,
                job.retry_count,
                1 if job.cancellation_requested else 0,
                job.last_successful_step,
                job.specification.model_dump_json() if job.specification else None,
            ),
        )

    def get_job(self, job_id: str) -> AIGenerationJob | None:
        connection = self.database.connect()
        try:
            row = connection.execute(
                "SELECT * FROM ai_generation_jobs WHERE job_id = ?",
                (job_id,),
            ).fetchone()
        finally:
            connection.close()
        return self._job_from_row(row) if row else None

    def get_active_job(self, session_id: str) -> AIGenerationJob | None:
        connection = self.database.connect()
        try:
            row = self._active_job_row(connection, session_id)
        finally:
            connection.close()
        return self._job_from_row(row) if row else None

    def _active_job_row(self, connection: Any, session_id: str) -> Any:
        return connection.execute(
            f"""
            SELECT * FROM ai_generation_jobs
            WHERE session_id = ? AND status IN {ACTIVE_JOB_STATUSES}
            ORDER BY updated_at DESC, job_id ASC LIMIT 1
            """,
            (session_id,),
        ).fetchone()

    def save_section_review(self, review: AISectionReviewRecord) -> None:
        connection = self.database.connect()
        try:
            connection.execute(
                """
                INSERT INTO ai_section_review_decisions (
                    decision_id,
                    generation_id,
                    section_id,
                    reviewer_id,
                    decision,
                    comments,
                    reviewed_at,
                    specification_version
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(decision_id) DO UPDATE SET
                    decision = excluded.decision,
                    comments = excluded.comments,
                    reviewed_at = excluded.reviewed_at
                """,
                (
                    review.decision_id,
                    review.generation_id,
                    review.section_id,
                    review.reviewer_id,
                    review.decision.value,
                    review.comments,
                    review.reviewed_at,
                    review.specification_version,
                ),
            )
            connection.commit()
        finally:
            connection.close()

    def list_section_reviews(self, generation_id: str) -> list[AISectionReviewRecord]:
        connection = self.database.connect()
        try:
            rows = connection.execute(
                """
                SELECT *
                FROM ai_section_review_decisions
                WHERE generation_id = ?
                ORDER BY reviewed_at ASC, decision_id ASC
                """,
                (generation_id,),
            ).fetchall()
        finally:
            connection.close()
        return [self._section_review_from_row(row) for row in rows]

    def get_run(self, generation_id: str) -> AISpecificationRun | None:
        connection = self.database.connect()
        try:
            row = connection.execute(
                """
                SELECT *
                FROM ai_specification_runs
                WHERE generation_id = ?
                """,
                (generation_id,),
            ).fetchone()
        finally:
            connection.close()
        return self._run_from_row(row) if row else None

    def list_runs(self, session_id: str) -> list[AISpecificationRun]:
        connection = self.database.connect()
        try:
            rows = connection.execute(
                """
                SELECT *
                FROM ai_specification_runs
                WHERE session_id = ?
                ORDER BY version_number DESC, created_at DESC, generation_id ASC
                """,
                (session_id,),
            ).fetchall()
        finally:
            connection.close()
        return [self._run_from_row(row) for row in rows]

    def save_metric(self, metric: ExecutionMetric) -> None:
        connection = self.database.connect()
        try:
            connection.execute(
                """
                INSERT INTO ai_execution_metrics (
                    metric_id,
                    session_id,
                    generation_id,
                    execution_id,
                    agent_name,
                    node_name,
                    provider,
                    model,
                    started_at,
                    completed_at,
                    duration_ms,
                    status,
                    fallback_used,
                    retrieval_source_count,
                    prompt_size,
                    response_size,
                    input_tokens,
                    output_tokens,
                    total_tokens,
                    retry_count,
                    validation_error_count,
                    estimated_cost,
                    error_code
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(metric_id) DO NOTHING
                """,
                (
                    metric.metric_id,
                    metric.session_id,
                    getattr(metric, "generation_id", None),
                    getattr(metric, "execution_id", None),
                    metric.agent_name,
                    metric.node_name,
                    getattr(metric, "provider", None),
                    getattr(metric, "model", None),
                    getattr(metric, "started_at", metric.created_at),
                    getattr(metric, "completed_at", metric.created_at),
                    metric.duration_ms,
                    metric.status,
                    1 if metric.fallback_used else 0,
                    metric.retrieval_source_count,
                    metric.prompt_size,
                    metric.response_size,
                    metric.token_usage.get("input_tokens", 0),
                    metric.token_usage.get("output_tokens", 0),
                    metric.token_usage.get("total_tokens", 0),
                    metric.retry_count,
                    getattr(metric, "validation_error_count", 0),
                    metric.cost_estimate,
                    getattr(metric, "error_code", None),
                ),
            )
            connection.commit()
        finally:
            connection.close()

    def list_metrics(
        self,
        *,
        session_id: str | None = None,
        agent_name: str | None = None,
        provider: str | None = None,
        model: str | None = None,
        fallback_used: bool | None = None,
        status: str | None = None,
        start_at: str | None = None,
        end_at: str | None = None,
    ) -> list[dict[str, Any]]:
        clauses: list[str] = []
        params: list[Any] = []
        for column, value in [
            ("session_id", session_id),
            ("agent_name", agent_name),
            ("provider", provider),
            ("model", model),
            ("status", status),
        ]:
            if value is not None:
                clauses.append(f"{column} = ?")
                params.append(value)
        if fallback_used is not None:
            clauses.append("fallback_used = ?")
            params.append(1 if fallback_used else 0)
        if start_at is not None:
            clauses.append("started_at >= ?")
            params.append(start_at)
        if end_at is not None:
            clauses.append("started_at <= ?")
            params.append(end_at)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        connection = self.database.connect()
        try:
            rows = connection.execute(
                f"""
                SELECT *
                FROM ai_execution_metrics
                {where}
                ORDER BY started_at DESC, metric_id ASC
                """,
                params,
            ).fetchall()
        finally:
            connection.close()
        return [dict(row) for row in rows]

    def _write_section(
        self,
        connection: Any,
        generation_id: str,
        session_id: str,
        section: SpecificationSectionDraft,
    ) -> None:
        connection.execute(
            """
            INSERT OR REPLACE INTO ai_specification_sections (
                section_id,
                generation_id,
                session_id,
                section_type,
                title,
                generation_passes,
                confidence,
                section_json
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                section.section_id,
                generation_id,
                session_id,
                section.section_type.value,
                section.title,
                section.generation_passes,
                section.confidence,
                section.model_dump_json(),
            ),
        )

    def _save_specification_parts(
        self,
        connection: Any,
        generation_id: str,
        specification: MultiPassSpecification,
    ) -> None:
        for section in specification.sections:
            self._write_section(connection, generation_id, specification.session_id, section)
            if section.review is not None:
                connection.execute(
                    """
                    INSERT OR IGNORE INTO ai_section_reviews (
                        review_id,
                        generation_id,
                        section_id,
                        section_type,
                        quality_score,
                        rewrite_required,
                        review_json,
                        created_at
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        section.review.review_id,
                        generation_id,
                        section.section_id,
                        section.section_type.value,
                        section.review.quality_score,
                        1 if section.review.rewrite_required else 0,
                        section.review.model_dump_json(),
                        specification.generated_at,
                    ),
                )
        for evidence in specification.evidence:
            connection.execute(
                """
                INSERT OR IGNORE INTO ai_generation_evidence (
                    evidence_id,
                    generation_id,
                    session_id,
                    source_id,
                    source_type,
                    confidence,
                    evidence_json
                )
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    evidence.evidence_id,
                    generation_id,
                    specification.session_id,
                    evidence.source_id,
                    evidence.source_type,
                    evidence.confidence,
                    evidence.model_dump_json(),
                ),
            )

    def _run_from_row(self, row: Any) -> AISpecificationRun:
        specification = (
            MultiPassSpecification.model_validate_json(row["specification_json"])
            if row["specification_json"]
            else None
        )
        return AISpecificationRun(
            generation_id=row["generation_id"],
            session_id=row["session_id"],
            tender_reference=row["tender_reference"],
            session_revision=row["session_revision"],
            status=AISpecificationRunStatus(row["status"]),
            generation_passes=row["generation_passes"],
            model=row["model"],
            provider=row["provider"],
            fallback_used=bool(row["fallback_used"]),
            overall_quality_score=row["overall_quality_score"],
            version_number=row["version_number"],
            parent_generation_id=row["parent_generation_id"],
            change_summary=row["change_summary"],
            generated_by=row["generated_by"],
            created_at=row["created_at"],
            completed_at=row["completed_at"],
            validation_id=row["validation_id"],
            submitted_at=row["submitted_at"],
            submitted_by_name=row["submitted_by_name"],
            approved_by_user_id=row["approved_by_user_id"],
            approved_by_name=row["approved_by_name"],
            approved_at=row["approved_at"],
            specification=specification,
        )

    def _job_from_row(self, row: Any) -> AIGenerationJob:
        specification = (
            MultiPassSpecification.model_validate_json(row["specification_json"])
            if row["specification_json"]
            else None
        )
        return AIGenerationJob(
            job_id=row["job_id"],
            generation_id=row["generation_id"],
            session_id=row["session_id"],
            status=AIGenerationJobStatus(row["status"]),
            current_section=row["current_section"],
            completed_sections=row["completed_sections"],
            total_sections=row["total_sections"],
            progress_percent=row["progress_percent"],
            started_at=row["started_at"],
            updated_at=row["updated_at"],
            completed_at=row["completed_at"],
            error_code=row["error_code"],
            error_message=row["error_message"],
            retry_count=row["retry_count"],
            cancellation_requested=bool(row["cancellation_requested"]),
            last_successful_step=row["last_successful_step"],
            specification=specification,
        )

    def _section_review_from_row(self, row: Any) -> AISectionReviewRecord:
        return AISectionReviewRecord(
            decision_id=row["decision_id"],
            generation_id=row["generation_id"],
            section_id=row["section_id"],
            reviewer_id=row["reviewer_id"],
            decision=SectionReviewDecision(row["decision"]),
            comments=row["comments"],
            reviewed_at=row["reviewed_at"],
            specification_version=row["specification_version"],
        )


def _require_ready(run: AISpecificationRun) -> None:
    """Refuse a version nobody should be asked to approve."""

    if run.status is not AISpecificationRunStatus.GENERATED or run.specification is None:
        raise SpecificationNotReadyError(
            {
                AISpecificationRunStatus.IN_PROGRESS: "Cette version est en cours de rédaction.",
                AISpecificationRunStatus.SUBMITTED: "Cette version attend déjà une décision.",
                AISpecificationRunStatus.APPROVED: "Cette version est déjà approuvée.",
                AISpecificationRunStatus.SUPERSEDED: "Cette version a été remplacée.",
                AISpecificationRunStatus.REVIEW_REQUIRED: "Cette version contient un problème à corriger.",
                AISpecificationRunStatus.CHANGES_REQUESTED: "Corrigez le document avant de le soumettre de nouveau.",
                AISpecificationRunStatus.REJECTED: "Cette version a été refusée. Corrigez-la avant de la soumettre de nouveau.",
            }.get(run.status, "Cette version n'a pas de texte.")
        )
    sections = run.specification.sections
    written = {section.section_type for section in sections}
    missing = [title for kind, title in SECTION_TITLES.items() if kind not in written]
    if missing:
        raise SpecificationNotReadyError(f"Sections absentes : {', '.join(missing)}.")
    to_review = sum(
        paragraph.needs_review for section in sections for paragraph in section.paragraphs
    )
    if to_review:
        raise SpecificationNotReadyError(f"Passages encore à vérifier : {to_review}.")


def ai_specification_run_summary(run: AISpecificationRun) -> dict[str, Any]:
    """Describe a version without its text."""

    return json.loads(run.model_dump_json(exclude={"specification"}))


def ai_specification_run_to_dict(run: AISpecificationRun) -> dict[str, Any]:
    return json.loads(run.model_dump_json())


def ai_generation_job_to_dict(job: AIGenerationJob) -> dict[str, Any]:
    return {
        **json.loads(job.model_dump_json()),
        "sections": [
            {"section_type": section_type.value, "title": title}
            for section_type, title in SECTION_TITLES.items()
        ],
    }


def ai_section_review_to_dict(review: AISectionReviewRecord) -> dict[str, Any]:
    return json.loads(review.model_dump_json())
