"""Managed tender action assignment and acknowledgement service."""

from __future__ import annotations

import threading
import uuid
from dataclasses import replace
from datetime import UTC, datetime
from typing import Protocol

from .action_assignment import AUTOMATIC, ActionAssigner
from .action_queue_service import TenderActionQueueService
from .models import (
    TenderActionAssignment,
    TenderActionHistoryEvent,
    TenderActionItem,
    TenderActionPriority,
    TenderActionRecord,
    TenderActionState,
    TenderActionType,
    TenderLifecycleStatus,
)
from .action_audit_service import TenderActionAuditService
from .sla_service import TenderSLAService


_OPEN_STATES = (
    TenderActionState.OPEN,
    TenderActionState.ACKNOWLEDGED,
    TenderActionState.IN_PROGRESS,
)


class TenderActionNotFoundError(KeyError):
    """Raised when a managed tender action cannot be found."""


class TenderActionInvalidTransitionError(ValueError):
    """Raised when a managed tender action transition is not allowed."""


class TenderActionConflictError(RuntimeError):
    """Raised when an idempotent operation conflicts with existing state."""


class TenderActionRepository(Protocol):
    """Persistence boundary for managed tender actions."""

    def save(self, record: TenderActionRecord) -> None:
        """Persist a record."""

    def get(self, action_id: str) -> TenderActionRecord | None:
        """Return one record by ID."""

    def list(
        self,
        *,
        state: TenderActionState | None = None,
        priority: TenderActionPriority | None = None,
        action_type: TenderActionType | None = None,
        assigned_to: str | None = None,
        assigned_role: str | None = None,
        tender_reference: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> list[TenderActionRecord]:
        """Return filtered records."""

    def count(
        self,
        *,
        state: TenderActionState | None = None,
        priority: TenderActionPriority | None = None,
        action_type: TenderActionType | None = None,
        assigned_to: str | None = None,
        assigned_role: str | None = None,
        tender_reference: str | None = None,
    ) -> int:
        """Count filtered records."""

    def save_event(self, event: TenderActionHistoryEvent) -> None:
        """Persist one event."""

    def get_events(self, action_id: str) -> list[TenderActionHistoryEvent]:
        """Return events for an action."""

    def next_event_sequence(self, action_id: str) -> int:
        """Return the next event sequence."""


class TenderActionManagementService:
    """Manage assignment and acknowledgement state for generated tender actions."""

    def __init__(
        self,
        action_queue_service: TenderActionQueueService,
        repository: TenderActionRepository,
        audit_service: TenderActionAuditService | None = None,
        sla_service: TenderSLAService | None = None,
        assigner: ActionAssigner | None = None,
    ) -> None:
        self._action_queue_service = action_queue_service
        self._repository = repository
        self._audit_service = audit_service
        self._sla_service = sla_service
        self._assigner = assigner
        # Two alignments at once could close what the other has just opened.
        self._aligning = threading.Lock()

    def sync_generated_actions(
        self, *, performed_by: str | None = None
    ) -> list[TenderActionRecord]:
        """Align managed actions with the current state of the tenders.

        An action whose reason has disappeared is resolved, with a trace. It opens
        again if its reason comes back. What a person closed stays closed for as
        long as it concerns the same offers and the same request. Nothing is deleted.
        """

        with self._aligning:
            return self._align(performed_by)

    def _align(self, performed_by: str | None) -> list[TenderActionRecord]:
        first_page = self._action_queue_service.list_actions(limit=1, offset=0)
        generated = self._action_queue_service.list_actions(
            limit=first_page.total,
            offset=0,
        ).actions
        records = []
        for action in generated:
            existing = self._repository.get(action.action_id)
            if existing is None:
                record = _record_from_action(action)
                self._save_with_event(record, "action_created", _event_payload(record))
                self._audit(
                    record,
                    "action_generated",
                    performed_by="system",
                    performed_role="system",
                    payload=_event_payload(record),
                )
                records.append(self._sync_sla(record))
            elif existing.state is TenderActionState.OPEN:
                priority_changed = existing.priority != action.priority
                metadata_changed = any(
                    (
                        existing.metadata.get("best_supplier_name") != action.best_supplier_name,
                        existing.metadata.get("warning_count") != action.warning_count,
                        existing.metadata.get("reason") != action.reason,
                    )
                )
                record = replace(
                    existing,
                    priority=action.priority,
                    lifecycle_status=action.lifecycle_status,
                    source_pipeline_run_id=action.latest_pipeline_run_id,
                    validation_id=action.validation_id,
                    updated_at=_utc_now(),
                    metadata={
                        **existing.metadata,
                        "best_supplier_name": action.best_supplier_name,
                        "warning_count": action.warning_count,
                        "reason": action.reason,
                    },
                )
                self._repository.save(record)
                if priority_changed:
                    self._audit(
                        record,
                        "priority_changed",
                        performed_by="system",
                        performed_role="system",
                        payload={
                            "old_priority": existing.priority.value,
                            "new_priority": action.priority.value,
                        },
                    )
                if metadata_changed:
                    self._audit(
                        record,
                        "metadata_updated",
                        performed_by="system",
                        performed_role="system",
                        payload={"metadata": record.metadata},
                    )
                records.append(self._sync_sla(record))
            elif _is_needed_again(existing, action):
                records.append(self._reopen_for(existing, action))
            elif existing.state in _OPEN_STATES:
                records.append(self._sync_sla(existing))
            else:
                records.append(existing)
        self._close_outdated({action.action_id for action in generated}, performed_by)
        return self._assign_automatically(
            records, {action.tender_reference: action.owner_user_id for action in generated}
        )

    def _assign_automatically(
        self, records: list[TenderActionRecord], owners: dict[str, str | None]
    ) -> list[TenderActionRecord]:
        """Name somebody for each open action that nobody was given."""

        if self._assigner is None:
            return records
        changes = self._assigner.propose(
            [record for record in records if record.state in _OPEN_STATES], owners
        )
        result = []
        for record in records:
            chosen = changes.get(record.action_id)
            if chosen is None:
                result.append(record)
                continue
            updated = replace(
                record,
                assigned_to=chosen.assigned_to,
                assigned_role=chosen.assigned_role,
                updated_at=_utc_now(),
                metadata={**record.metadata, AUTOMATIC: True},
            )
            details = {
                "from_assigned_to": record.assigned_to,
                "from_assigned_role": record.assigned_role,
                "assigned_to": chosen.assigned_to,
                "assigned_role": chosen.assigned_role,
                "assigned_by": "system",
            }
            self._save_with_event(updated, "action_assigned", details)
            self._audit(
                updated,
                "action_reassigned"
                if record.assigned_to or record.assigned_role
                else "action_assigned",
                performed_by="system",
                performed_role="system",
                payload=details,
            )
            result.append(updated)
        return result

    def _reopen_for(
        self, existing: TenderActionRecord, action: TenderActionItem
    ) -> TenderActionRecord:
        fresh = _record_from_action(action)
        return self._transition(
            replace(
                existing,
                priority=fresh.priority,
                lifecycle_status=fresh.lifecycle_status,
                source_pipeline_run_id=fresh.source_pipeline_run_id,
                validation_id=fresh.validation_id,
                acknowledged_by=None,
                acknowledged_at=None,
                metadata={**fresh.metadata, "opened_at": _utc_now()},
            ),
            TenderActionState.OPEN,
            "action_reopened",
            resolution_note="",
            performed_by="system",
        )

    def _close_outdated(self, needed: set[str], performed_by: str | None) -> None:
        for state in _OPEN_STATES:
            total = self._repository.count(state=state)
            for record in self._repository.list(state=state, limit=total, offset=0):
                if record.action_id in needed:
                    continue
                self._transition(
                    replace(record, metadata={**record.metadata, "closed_automatically": True}),
                    TenderActionState.RESOLVED,
                    "action_resolved",
                    resolution_note="Fermée automatiquement : l'état du dossier a changé.",
                    performed_by=performed_by or "system",
                )

    def get_action(self, action_id: str) -> TenderActionRecord:
        """Return a managed action by ID."""

        record = self._repository.get(action_id)
        if record is None:
            raise TenderActionNotFoundError(action_id)
        return record

    def list_actions(
        self,
        *,
        state: TenderActionState | None = None,
        priority: TenderActionPriority | None = None,
        action_type: TenderActionType | None = None,
        assigned_to: str | None = None,
        assigned_role: str | None = None,
        tender_reference: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[list[TenderActionRecord], int]:
        """Return a filtered page and total count."""

        return (
            self._repository.list(
                state=state,
                priority=priority,
                action_type=action_type,
                assigned_to=assigned_to,
                assigned_role=assigned_role,
                tender_reference=tender_reference,
                limit=limit,
                offset=offset,
            ),
            self._repository.count(
                state=state,
                priority=priority,
                action_type=action_type,
                assigned_to=assigned_to,
                assigned_role=assigned_role,
                tender_reference=tender_reference,
            ),
        )

    def assign_action(
        self,
        action_id: str,
        assignment: TenderActionAssignment,
        *,
        assigned_by: str | None = None,
    ) -> TenderActionRecord:
        """Assign or reassign an action."""

        if not (assignment.assigned_to or assignment.assigned_role):
            raise TenderActionInvalidTransitionError(
                "assigned_to or assigned_role is required."
            )
        record = self.get_action(action_id)
        _ensure_not_closed(record, "assign")
        assigned_to = (
            assignment.assigned_to
            if assignment.assigned_to is not None
            else record.assigned_to
        )
        assigned_role = (
            assignment.assigned_role
            if assignment.assigned_role is not None
            else record.assigned_role
        )
        if not (assigned_to or assigned_role):
            raise TenderActionInvalidTransitionError(
                "assigned_to or assigned_role is required."
            )
        updated = replace(
            record,
            assigned_to=assigned_to,
            assigned_role=assigned_role,
            updated_at=_utc_now(),
            metadata={**record.metadata, AUTOMATIC: False},
        )
        event_type = (
            "action_reassigned"
            if record.assigned_to is not None or record.assigned_role is not None
            else "action_assigned"
        )
        self._save_with_event(
            updated,
            "action_assigned",
            {
                "assigned_to": assigned_to,
                "assigned_role": assigned_role,
                "assigned_by": assigned_by,
            },
        )
        self._audit(
            updated,
            event_type,
            performed_by=assigned_by or assigned_to,
            performed_role=assigned_role,
            payload={
                "from_assigned_to": record.assigned_to,
                "from_assigned_role": record.assigned_role,
                "assigned_to": assigned_to,
                "assigned_role": assigned_role,
                "assigned_by": assigned_by,
            },
        )
        return updated

    def acknowledge_action(
        self,
        action_id: str,
        *,
        acknowledged_by: str,
    ) -> TenderActionRecord:
        """Acknowledge an open action without executing procurement work."""

        if not acknowledged_by.strip():
            raise TenderActionInvalidTransitionError("acknowledged_by is required.")
        record = self.get_action(action_id)
        if record.acknowledged_by is not None:
            if record.acknowledged_by == acknowledged_by:
                return record
            raise TenderActionConflictError(
                "Action was already acknowledged by a different user."
            )
        if record.state is not TenderActionState.OPEN:
            raise TenderActionInvalidTransitionError(
                "Only open actions can be acknowledged."
            )
        now = _utc_now()
        updated = replace(
            record,
            state=TenderActionState.ACKNOWLEDGED,
            acknowledged_by=acknowledged_by,
            acknowledged_at=now,
            updated_at=now,
        )
        self._save_with_event(
            updated,
            "action_acknowledged",
            {"acknowledged_by": acknowledged_by},
        )
        self._audit(
            updated,
            "action_acknowledged",
            performed_by=acknowledged_by,
            payload={"acknowledged_by": acknowledged_by},
        )
        self._audit(
            updated,
            "state_changed",
            performed_by=acknowledged_by,
            payload={
                "old_state": record.state.value,
                "new_state": updated.state.value,
            },
        )
        return updated

    def start_action(
        self,
        action_id: str,
        *,
        performed_by: str | None = None,
    ) -> TenderActionRecord:
        """Move an open or acknowledged action to in_progress."""

        record = self.get_action(action_id)
        _ensure_state(
            record,
            {TenderActionState.OPEN, TenderActionState.ACKNOWLEDGED},
            "start",
        )
        return self._transition(
            record,
            TenderActionState.IN_PROGRESS,
            "action_started",
            performed_by=performed_by,
        )

    def resolve_action(
        self,
        action_id: str,
        *,
        resolution_note: str = "",
        performed_by: str | None = None,
    ) -> TenderActionRecord:
        """Resolve an action."""

        record = self.get_action(action_id)
        _ensure_state(
            record,
            {
                TenderActionState.OPEN,
                TenderActionState.ACKNOWLEDGED,
                TenderActionState.IN_PROGRESS,
            },
            "resolve",
        )
        return self._transition(
            record,
            TenderActionState.RESOLVED,
            "action_resolved",
            resolution_note=resolution_note,
            performed_by=performed_by,
        )

    def dismiss_action(
        self,
        action_id: str,
        *,
        resolution_note: str = "",
        performed_by: str | None = None,
    ) -> TenderActionRecord:
        """Dismiss an action."""

        record = self.get_action(action_id)
        _ensure_state(
            record,
            {
                TenderActionState.OPEN,
                TenderActionState.ACKNOWLEDGED,
                TenderActionState.IN_PROGRESS,
            },
            "dismiss",
        )
        return self._transition(
            record,
            TenderActionState.DISMISSED,
            "action_dismissed",
            resolution_note=resolution_note,
            performed_by=performed_by,
        )

    def reopen_action(
        self,
        action_id: str,
        *,
        performed_by: str | None = None,
    ) -> TenderActionRecord:
        """Explicitly reopen a resolved or dismissed action."""

        record = self.get_action(action_id)
        _ensure_state(
            record,
            {TenderActionState.RESOLVED, TenderActionState.DISMISSED},
            "reopen",
        )
        return self._transition(
            # Its delay starts again from now.
            replace(
                record,
                metadata={
                    **record.metadata,
                    "opened_at": _utc_now(),
                    "closed_automatically": False,
                },
            ),
            TenderActionState.OPEN,
            "action_reopened",
            resolution_note="",
            performed_by=performed_by,
        )

    def get_action_events(self, action_id: str) -> list[TenderActionHistoryEvent]:
        """Return ordered action history events."""

        self.get_action(action_id)
        return self._repository.get_events(action_id)

    def _transition(
        self,
        record: TenderActionRecord,
        state: TenderActionState,
        event_type: str,
        *,
        resolution_note: str | None = None,
        performed_by: str | None = None,
    ) -> TenderActionRecord:
        updated = replace(
            record,
            state=state,
            resolution_note=(
                record.resolution_note if resolution_note is None else resolution_note
            ),
            updated_at=_utc_now(),
        )
        self._save_with_event(updated, event_type, _event_payload(updated))
        audit_event_type = _audit_event_type(event_type)
        if audit_event_type != "state_changed":
            self._audit(
                updated,
                audit_event_type,
                performed_by=performed_by,
                payload={
                    **_event_payload(updated),
                    "old_state": record.state.value,
                    "new_state": state.value,
                    "resolution_note": updated.resolution_note,
                },
            )
        if record.state != state:
            self._audit(
                updated,
                "state_changed",
                performed_by=performed_by,
                payload={"old_state": record.state.value, "new_state": state.value},
            )
        if state in {TenderActionState.RESOLVED, TenderActionState.DISMISSED}:
            self._complete_sla(updated)
        else:
            updated = self._sync_sla(updated)
        return updated

    def _save_with_event(
        self,
        record: TenderActionRecord,
        event_type: str,
        payload: dict,
    ) -> None:
        self._repository.save(record)
        self._repository.save_event(
            TenderActionHistoryEvent(
                event_id=str(uuid.uuid4()),
                action_id=record.action_id,
                event_type=event_type,
                created_at=_utc_now(),
                sequence=self._repository.next_event_sequence(record.action_id),
                payload=payload,
            )
        )

    def _audit(
        self,
        record: TenderActionRecord,
        event_type: str,
        *,
        performed_by: str | None = None,
        performed_role: str | None = None,
        payload: dict | None = None,
    ) -> None:
        if self._audit_service is None:
            return
        self._audit_service.append_event(
            action_id=record.action_id,
            tender_reference=record.tender_reference,
            event_type=event_type,
            performed_by=performed_by,
            performed_role=performed_role,
            payload=payload,
        )

    def _sync_sla(self, record: TenderActionRecord) -> TenderActionRecord:
        """Refresh the due date, and keep it on the action for the reminders."""

        if self._sla_service is None:
            return record
        due_at = self._sla_service.sync_action_sla(record).due_at
        if record.metadata.get("sla_due_at") == due_at:
            return record
        updated = replace(record, metadata={**record.metadata, "sla_due_at": due_at})
        self._repository.save(updated)
        return updated

    def _complete_sla(self, record: TenderActionRecord) -> None:
        if self._sla_service is not None:
            self._sla_service.complete_action_sla(record)


def _is_needed_again(existing: TenderActionRecord, action: TenderActionItem) -> bool:
    if existing.state not in {TenderActionState.RESOLVED, TenderActionState.DISMISSED}:
        return False
    return bool(existing.metadata.get("closed_automatically")) or (
        existing.source_pipeline_run_id,
        existing.validation_id,
    ) != (action.latest_pipeline_run_id, action.validation_id)


def _record_from_action(action: TenderActionItem) -> TenderActionRecord:
    now = _utc_now()
    return TenderActionRecord(
        action_id=action.action_id,
        tender_reference=action.tender_reference,
        action_type=action.action_type,
        priority=action.priority,
        lifecycle_status=action.lifecycle_status,
        state=TenderActionState.OPEN,
        assigned_to=None,
        assigned_role=None,
        acknowledged_by=None,
        acknowledged_at=None,
        resolution_note="",
        created_at=now,
        updated_at=now,
        source_pipeline_run_id=action.latest_pipeline_run_id,
        validation_id=action.validation_id,
        metadata={
            "best_supplier_name": action.best_supplier_name,
            "warning_count": action.warning_count,
            "reason": action.reason,
        },
    )


def _ensure_not_closed(record: TenderActionRecord, operation: str) -> None:
    if record.state in {TenderActionState.RESOLVED, TenderActionState.DISMISSED}:
        raise TenderActionInvalidTransitionError(
            f"Cannot {operation} a {record.state.value} action."
        )


def _ensure_state(
    record: TenderActionRecord,
    allowed: set[TenderActionState],
    operation: str,
) -> None:
    if record.state not in allowed:
        raise TenderActionInvalidTransitionError(
            f"Cannot {operation} action from state {record.state.value}."
        )


def _event_payload(record: TenderActionRecord) -> dict:
    return {
        "state": record.state.value,
        "priority": record.priority.value,
        "lifecycle_status": record.lifecycle_status.value,
    }


def _audit_event_type(action_event_type: str) -> str:
    return {
        "action_resolved": "action_resolved",
        "action_dismissed": "action_dismissed",
        "action_started": "state_changed",
        "action_reopened": "state_changed",
    }.get(action_event_type, action_event_type)


def _utc_now() -> str:
    return datetime.now(UTC).isoformat()
