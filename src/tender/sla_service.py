"""Synchronous SLA management for managed tender actions."""

from __future__ import annotations

import uuid
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any, Protocol

from .action_audit_service import TenderActionAuditService
from .action_due_dates import (
    is_closed_action,
    normalize_datetime,
    parse_due_at,
)
from .models import (
    TenderActionPriority,
    TenderActionRecord,
    TenderActionSLA,
    TenderActionType,
    TenderSLAEscalationEvent,
    TenderSLAPolicy,
    TenderSLAStatus,
    TenderSLASummary,
)
from .sla_serialization import (
    tender_action_escalation_to_dict,
    tender_action_sla_to_dict,
    tender_sla_policy_to_dict,
    tender_sla_summary_to_dict,
)


class TenderSLARepository(Protocol):
    """Persistence boundary for SLA records."""

    def create(self, record: TenderActionSLA) -> None:
        """Create an SLA record."""

    def update(self, record: TenderActionSLA) -> None:
        """Update an SLA record."""

    def get(self, action_id: str) -> TenderActionSLA | None:
        """Return one SLA record."""

    def get_many(self, action_ids: list[str]) -> dict[str, TenderActionSLA]:
        """Return SLA records keyed by action ID."""

    def list(
        self,
        *,
        tender_reference: str | None = None,
        priority: TenderActionPriority | None = None,
        status: TenderSLAStatus | None = None,
        overdue_only: bool = False,
        warning_only: bool = False,
        assigned_to: str | None = None,
        assigned_role: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> list[TenderActionSLA]:
        """Return filtered SLA records."""

    def count(
        self,
        *,
        tender_reference: str | None = None,
        priority: TenderActionPriority | None = None,
        status: TenderSLAStatus | None = None,
        overdue_only: bool = False,
        warning_only: bool = False,
        assigned_to: str | None = None,
        assigned_role: str | None = None,
    ) -> int:
        """Count filtered SLA records."""

    def save_escalation(self, event: TenderSLAEscalationEvent) -> None:
        """Append one escalation event."""

    def update_with_escalations(
        self,
        record: TenderActionSLA,
        escalation_events: list[TenderSLAEscalationEvent],
    ) -> None:
        """Persist an SLA record and escalation events atomically."""

    def list_escalations(self, action_id: str) -> list[TenderSLAEscalationEvent]:
        """Return escalation events."""


class TenderSLAActionRepository(Protocol):
    """Read boundary for managed tender actions."""

    def get(self, action_id: str) -> TenderActionRecord | None:
        """Return one action."""

    def list(
        self,
        *,
        state: Any = None,
        priority: TenderActionPriority | None = None,
        action_type: TenderActionType | None = None,
        assigned_to: str | None = None,
        assigned_role: str | None = None,
        tender_reference: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> list[TenderActionRecord]:
        """Return action records."""


class TenderSLAError(ValueError):
    """Raised when an SLA operation is invalid."""


class TenderSLAPolicyService:
    """Return SLA policies for managed tender actions."""

    def __init__(self, policies: list[TenderSLAPolicy] | None = None) -> None:
        self._policies = policies or _default_policies()

    def get_policy(
        self,
        *,
        priority: TenderActionPriority,
        action_type: TenderActionType | None = None,
    ) -> TenderSLAPolicy:
        """Return the enabled matching policy for action type and priority."""

        for policy in self._policies:
            if (
                policy.enabled
                and policy.priority is priority
                and policy.action_type is action_type
            ):
                return policy
        for policy in self._policies:
            if (
                policy.enabled
                and policy.priority is priority
                and policy.action_type is None
            ):
                return policy
        raise TenderSLAError(f"No enabled SLA policy for priority {priority.value}.")

    def list_policies(self) -> list[TenderSLAPolicy]:
        """Return available policies."""

        return list(self._policies)


class TenderSLAService:
    """Create, refresh, complete, and inspect managed action SLAs."""

    def __init__(
        self,
        action_repository: TenderSLAActionRepository,
        sla_repository: TenderSLARepository,
        policy_service: TenderSLAPolicyService | None = None,
        audit_service: TenderActionAuditService | None = None,
    ) -> None:
        self._action_repository = action_repository
        self._sla_repository = sla_repository
        self._policy_service = policy_service or TenderSLAPolicyService()
        self._audit_service = audit_service

    def sync_action_sla(
        self,
        action: TenderActionRecord,
        *,
        now: datetime | None = None,
    ) -> TenderActionSLA:
        """Create or refresh the SLA record for an action."""

        effective_now = normalize_datetime(now or datetime.now(UTC))
        existing = self._sla_repository.get(action.action_id)
        policy = self._policy_service.get_policy(
            priority=action.priority,
            action_type=action.action_type,
        )
        due_at = _action_due_at(action, policy)
        if (
            existing is not None
            and existing.status is TenderSLAStatus.COMPLETED
            and existing.completed_at is not None
            and _opened_at(action) > _parse_dt(existing.completed_at)
        ):
            # The action was opened again: its delay starts over.
            existing = replace(
                existing,
                status=TenderSLAStatus.HEALTHY,
                completed_at=None,
                breached_at=None,
                escalation_level=0,
            )
        if existing is None:
            record = _compute_sla(
                action=action,
                policy=policy,
                due_at=due_at,
                now=effective_now,
                existing=None,
            )
            escalations = _due_escalation_events(
                existing=None,
                refreshed=record,
                policy=policy,
                now=effective_now,
            )
            if escalations:
                record = replace(record, escalation_level=escalations[-1].new_level)
            self._sla_repository.update_with_escalations(record, escalations)
            self._audit(action, "sla_created", payload=tender_action_sla_to_dict(record))
            if record.status is TenderSLAStatus.BREACHED:
                self._audit(
                    action,
                    "sla_breached",
                    payload=tender_action_sla_to_dict(record),
                )
            for escalation in escalations:
                self._audit(
                    action,
                    "sla_escalated",
                    payload=tender_action_escalation_to_dict(escalation),
                )
            return record

        record = _compute_sla(
            action=action,
            policy=policy,
            due_at=due_at,
            now=effective_now,
            existing=existing,
        )
        escalations = _due_escalation_events(
            existing=existing,
            refreshed=record,
            policy=policy,
            now=effective_now,
        )
        if escalations:
            record = replace(record, escalation_level=escalations[-1].new_level)
        self._sla_repository.update_with_escalations(record, escalations)
        if existing.status is not TenderSLAStatus.BREACHED and record.status is TenderSLAStatus.BREACHED:
            self._audit(action, "sla_breached", payload=tender_action_sla_to_dict(record))
        for escalation in escalations:
            self._audit(
                action,
                "sla_escalated",
                payload=tender_action_escalation_to_dict(escalation),
            )
        return record

    def complete_action_sla(
        self,
        action: TenderActionRecord,
        *,
        now: datetime | None = None,
    ) -> TenderActionSLA:
        """Mark an action SLA completed."""

        effective_now = normalize_datetime(now or datetime.now(UTC))
        existing = self._sla_repository.get(action.action_id)
        was_missing = existing is None
        if existing is None:
            existing = self.sync_action_sla(action, now=effective_now)
        if existing.status is TenderSLAStatus.COMPLETED:
            if was_missing:
                self._audit(
                    action,
                    "sla_completed",
                    payload=tender_action_sla_to_dict(existing),
                )
            return existing
        completed = replace(
            existing,
            status=TenderSLAStatus.COMPLETED,
            completed_at=effective_now.isoformat(),
            remaining_seconds=max(
                0,
                int((_parse_dt(existing.due_at) - effective_now).total_seconds()),
            ),
            elapsed_seconds=max(
                0,
                int((effective_now - _parse_dt(existing.created_at)).total_seconds()),
            ),
        )
        self._sla_repository.update(completed)
        self._audit(action, "sla_completed", payload=tender_action_sla_to_dict(completed))
        return completed

    def refresh_all(
        self,
        *,
        now: datetime | None = None,
    ) -> list[TenderActionSLA]:
        """Refresh SLA status for all managed actions."""

        records = self._action_repository.list(limit=10_000, offset=0)
        return [self.sync_action_sla(record, now=now) for record in records]

    def get_sla(
        self,
        action_id: str,
        *,
        refresh: bool = True,
        now: datetime | None = None,
    ) -> TenderActionSLA | None:
        """Return one SLA record, optionally refreshing from the action."""

        action = self._action_repository.get(action_id)
        if action is not None and refresh:
            return self.sync_action_sla(action, now=now)
        return self._sla_repository.get(action_id)

    def get_many_slas(self, action_ids: list[str]) -> dict[str, TenderActionSLA]:
        """Return persisted SLA records for action IDs without refreshing them."""

        return self._sla_repository.get_many(action_ids)

    def list_slas(
        self,
        *,
        tender_reference: str | None = None,
        priority: TenderActionPriority | None = None,
        status: TenderSLAStatus | None = None,
        overdue_only: bool = False,
        warning_only: bool = False,
        assigned_to: str | None = None,
        assigned_role: str | None = None,
        limit: int = 50,
        offset: int = 0,
        refresh: bool = True,
        now: datetime | None = None,
    ) -> tuple[list[TenderActionSLA], int]:
        """Return filtered SLA records and total count."""

        if refresh:
            self.refresh_all(now=now)
        records = self._sla_repository.list(
            tender_reference=tender_reference,
            priority=priority,
            status=status,
            overdue_only=overdue_only,
            warning_only=warning_only,
            assigned_to=assigned_to,
            assigned_role=assigned_role,
            limit=limit,
            offset=offset,
        )
        total = self._sla_repository.count(
            tender_reference=tender_reference,
            priority=priority,
            status=status,
            overdue_only=overdue_only,
            warning_only=warning_only,
            assigned_to=assigned_to,
            assigned_role=assigned_role,
        )
        return records, total

    def list_escalations(self, action_id: str) -> list[TenderSLAEscalationEvent]:
        """Return SLA escalation events for an action."""

        return self._sla_repository.list_escalations(action_id)

    def get_summary(
        self,
        *,
        tender_reference: str | None = None,
        priority: TenderActionPriority | None = None,
        status: TenderSLAStatus | None = None,
        overdue_only: bool = False,
        warning_only: bool = False,
        assigned_to: str | None = None,
        assigned_role: str | None = None,
        now: datetime | None = None,
    ) -> TenderSLASummary:
        """Return aggregate SLA metrics."""

        self.refresh_all(now=now)
        total = self._sla_repository.count(
            tender_reference=tender_reference,
            priority=priority,
            status=status,
            overdue_only=overdue_only,
            warning_only=warning_only,
            assigned_to=assigned_to,
            assigned_role=assigned_role,
        )
        records = (
            self._sla_repository.list(
                tender_reference=tender_reference,
                priority=priority,
                status=status,
                overdue_only=overdue_only,
                warning_only=warning_only,
                assigned_to=assigned_to,
                assigned_role=assigned_role,
                limit=total,
                offset=0,
            )
            if total
            else []
        )
        counts = {status.value: 0 for status in TenderSLAStatus}
        remaining_hours: list[float] = []
        overdue_hours: list[float] = []
        highest_level = 0
        for record in records:
            counts[record.status.value] += 1
            highest_level = max(highest_level, record.escalation_level)
            if record.status in {TenderSLAStatus.HEALTHY, TenderSLAStatus.WARNING}:
                remaining_hours.append(record.remaining_seconds / 3600)
            if record.status is TenderSLAStatus.BREACHED:
                overdue_hours.append(abs(record.remaining_seconds) / 3600)
        return TenderSLASummary(
            total_sla_records=total,
            healthy=counts[TenderSLAStatus.HEALTHY.value],
            warning=counts[TenderSLAStatus.WARNING.value],
            breached=counts[TenderSLAStatus.BREACHED.value],
            completed=counts[TenderSLAStatus.COMPLETED.value],
            average_remaining_hours=_average(remaining_hours),
            average_overdue_hours=_average(overdue_hours),
            highest_escalation_level=highest_level,
        )

    def _audit(
        self,
        action: TenderActionRecord,
        event_type: str,
        *,
        payload: dict[str, Any],
    ) -> None:
        if self._audit_service is None:
            return
        self._audit_service.append_event(
            action_id=action.action_id,
            tender_reference=action.tender_reference,
            event_type=event_type,
            performed_by="system",
            performed_role="system",
            payload=payload,
        )

def _compute_sla(
    *,
    action: TenderActionRecord,
    policy: TenderSLAPolicy,
    due_at: datetime,
    now: datetime,
    existing: TenderActionSLA | None,
) -> TenderActionSLA:
    created_at = _parse_dt(existing.created_at) if existing else _parse_dt(action.created_at)
    completed_at = existing.completed_at if existing else None
    status = (
        TenderSLAStatus.COMPLETED
        if existing and existing.status is TenderSLAStatus.COMPLETED
        else _status(action, due_at, now, policy)
    )
    if status is TenderSLAStatus.COMPLETED and completed_at is None:
        completed_at = now.isoformat()
    breached_at = existing.breached_at if existing else None
    if status is TenderSLAStatus.BREACHED and breached_at is None:
        breached_at = now.isoformat()
    remaining = int((due_at - now).total_seconds())
    return TenderActionSLA(
        action_id=action.action_id,
        tender_reference=action.tender_reference,
        priority=action.priority,
        action_type=action.action_type,
        sla_policy_id=policy.policy_id,
        created_at=created_at.isoformat(),
        due_at=due_at.isoformat(),
        status=status,
        breached_at=breached_at,
        completed_at=completed_at,
        remaining_seconds=remaining,
        elapsed_seconds=max(0, int((now - created_at).total_seconds())),
        escalation_level=existing.escalation_level if existing else 0,
    )


def _status(
    action: TenderActionRecord,
    due_at: datetime,
    now: datetime,
    policy: TenderSLAPolicy,
) -> TenderSLAStatus:
    if is_closed_action(action):
        return TenderSLAStatus.COMPLETED
    if now > due_at:
        return TenderSLAStatus.BREACHED
    warning_start = due_at - timedelta(hours=policy.warning_hours_before)
    if now >= warning_start:
        return TenderSLAStatus.WARNING
    return TenderSLAStatus.HEALTHY


def _action_due_at(action: TenderActionRecord, policy: TenderSLAPolicy) -> datetime:
    # Only a date given by hand: the calculated one is kept beside it for reading.
    explicit_due_at = parse_due_at(action.metadata.get("due_at"))
    if explicit_due_at is not None:
        return explicit_due_at
    return _opened_at(action) + timedelta(hours=policy.target_hours)


def _opened_at(action: TenderActionRecord) -> datetime:
    """Return when the action was last opened."""

    return parse_due_at(action.metadata.get("opened_at")) or _parse_dt(action.created_at)


def _due_escalation_events(
    *,
    existing: TenderActionSLA | None,
    refreshed: TenderActionSLA,
    policy: TenderSLAPolicy,
    now: datetime,
) -> list[TenderSLAEscalationEvent]:
    if refreshed.status is not TenderSLAStatus.BREACHED:
        return []
    current_level = existing.escalation_level if existing else 0
    target_level = _target_escalation_level(refreshed, policy, now)
    events = []
    for new_level in range(current_level + 1, target_level + 1):
        events.append(
            TenderSLAEscalationEvent(
                event_id=str(uuid.uuid4()),
                action_id=refreshed.action_id,
                tender_reference=refreshed.tender_reference,
                previous_level=new_level - 1,
                new_level=new_level,
                reason=_escalation_reason(new_level),
                created_at=now.isoformat(),
                performed_by="system",
            )
        )
    return events


def _target_escalation_level(
    record: TenderActionSLA,
    policy: TenderSLAPolicy,
    now: datetime,
) -> int:
    if policy.max_escalation_level < 1:
        return 0
    due_at = _parse_dt(record.due_at)
    overdue_seconds = max(0, int((now - due_at).total_seconds()))
    if overdue_seconds <= 0:
        return min(1, policy.max_escalation_level)
    target_seconds = policy.target_hours * 3600
    level = 1
    if overdue_seconds >= target_seconds * 0.5:
        level = 2
    if overdue_seconds >= target_seconds:
        level = 3
    return min(level, policy.max_escalation_level)


def _escalation_reason(level: int) -> str:
    if level == 1:
        return "SLA breached."
    return f"SLA overdue escalation level {level} reached."


def _default_policies() -> list[TenderSLAPolicy]:
    return [
        TenderSLAPolicy(
            policy_id="SLA_DEFAULT_CRITICAL",
            action_type=None,
            priority=TenderActionPriority.CRITICAL,
            target_hours=4,
            warning_hours_before=1,
            max_escalation_level=3,
            enabled=True,
        ),
        TenderSLAPolicy(
            policy_id="SLA_DEFAULT_HIGH",
            action_type=None,
            priority=TenderActionPriority.HIGH,
            target_hours=24,
            warning_hours_before=4,
            max_escalation_level=3,
            enabled=True,
        ),
        TenderSLAPolicy(
            policy_id="SLA_DEFAULT_MEDIUM",
            action_type=None,
            priority=TenderActionPriority.MEDIUM,
            target_hours=72,
            warning_hours_before=12,
            max_escalation_level=2,
            enabled=True,
        ),
        TenderSLAPolicy(
            policy_id="SLA_DEFAULT_LOW",
            action_type=None,
            priority=TenderActionPriority.LOW,
            target_hours=120,
            warning_hours_before=24,
            max_escalation_level=1,
            enabled=True,
        ),
    ]


def _parse_dt(value: str) -> datetime:
    return normalize_datetime(datetime.fromisoformat(value.replace("Z", "+00:00")))


def _average(values: list[float]) -> float | None:
    if not values:
        return None
    return round(sum(values) / len(values), 4)
