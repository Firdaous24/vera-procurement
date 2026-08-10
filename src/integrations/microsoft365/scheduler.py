"""Simple Microsoft 365 integration scheduler hooks."""

from __future__ import annotations

from src.integrations.microsoft365.audit import ExternalAuditService
from src.integrations.microsoft365.models import (
    ExternalAuditEventType,
    ScheduledJob,
    SchedulerRunResult,
)


class Microsoft365SchedulerService:
    """Deterministic scheduler facade for enterprise background jobs.

    This first implementation does not run background workers. It provides a
    testable execution hook for reminder emails, SLA monitoring, deadline
    checks, pending reviews, and learning approval notifications.
    """

    def __init__(
        self,
        jobs: list[ScheduledJob] | None = None,
        *,
        audit_service: ExternalAuditService | None = None,
    ) -> None:
        self.jobs = jobs or []
        self.audit_service = audit_service

    def register_job(self, job: ScheduledJob) -> None:
        """Register or replace a scheduled job definition."""

        self.jobs = [existing for existing in self.jobs if existing.job_id != job.job_id]
        self.jobs.append(job)

    def run_due_jobs(self) -> SchedulerRunResult:
        """Execute enabled job hooks and audit the scheduler tick."""

        executed: list[str] = []
        skipped: list[str] = []
        audit_ids: list[str] = []
        for job in sorted(self.jobs, key=lambda item: item.job_id):
            if not job.enabled:
                skipped.append(job.job_id)
                continue
            executed.append(job.job_id)
            if self.audit_service is not None:
                event = self.audit_service.append(
                    ExternalAuditEventType.SCHEDULER_EXECUTION,
                    target=job.job_type,
                    payload={
                        "job_id": job.job_id,
                        "schedule": job.schedule,
                        "metadata": job.metadata,
                    },
                )
                audit_ids.append(event.audit_event_id)
        return SchedulerRunResult(
            executed_jobs=tuple(executed),
            skipped_jobs=tuple(skipped),
            audit_event_ids=tuple(audit_ids),
        )
