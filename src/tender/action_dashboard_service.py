"""Operational dashboard for managed tender actions."""

from __future__ import annotations

from dataclasses import asdict
from datetime import UTC, datetime
from typing import Any, Protocol

from .models import (
    TenderActionDashboard,
    TenderActionDueItem,
    TenderActionPriority,
    TenderActionRecord,
    TenderActionState,
    TenderActionType,
)
from .action_due_dates import normalize_datetime, record_due_at


class TenderActionDashboardRepository(Protocol):
    """Read boundary for managed action dashboard metrics."""

    def count(self) -> int:
        """Return the total number of managed actions."""

    def count_by_state(self) -> dict[str, int]:
        """Return counts by action state."""

    def count_by_priority(self) -> dict[str, int]:
        """Return counts by action priority."""

    def count_by_action_type(self) -> dict[str, int]:
        """Return counts by action type."""

    def count_by_assigned_to(self) -> dict[str, int]:
        """Return counts by assignee."""

    def count_by_assigned_role(self) -> dict[str, int]:
        """Return counts by assigned role."""

    def count_by_tender_reference(self) -> dict[str, int]:
        """Return counts by tender reference."""

    def list_due_candidate_records(self) -> list[TenderActionRecord]:
        """Return non-closed actions that may have due-date metadata."""


class TenderActionDashboardService:
    """Build read-only operational metrics from managed tender actions."""

    def __init__(self, repository: TenderActionDashboardRepository) -> None:
        self._repository = repository

    def get_dashboard(
        self,
        *,
        now: datetime | None = None,
        upcoming_limit: int = 10,
    ) -> TenderActionDashboard:
        """Return dashboard metrics for managed tender actions."""

        effective_now = normalize_datetime(now or datetime.now(UTC))
        state_counts = _with_enum_defaults(
            self._repository.count_by_state(),
            TenderActionState,
        )
        due_items = _due_items(self._repository.list_due_candidate_records())
        overdue_count = sum(1 for due_item in due_items if due_item[0] < effective_now)
        upcoming = [
            due_item
            for due_item in sorted(
                due_items,
                key=lambda item: (
                    item[0],
                    item[1].priority.value,
                    item[1].tender_reference,
                    item[1].action_type.value,
                    item[1].action_id,
                ),
            )
            if due_item[0] >= effective_now
        ][:upcoming_limit]

        return TenderActionDashboard(
            total_managed_actions=self._repository.count(),
            open_actions=state_counts[TenderActionState.OPEN.value],
            acknowledged_actions=state_counts[TenderActionState.ACKNOWLEDGED.value],
            completed_actions=state_counts[TenderActionState.RESOLVED.value],
            dismissed_actions=state_counts[TenderActionState.DISMISSED.value],
            overdue_actions=overdue_count,
            actions_by_priority=_with_enum_defaults(
                self._repository.count_by_priority(),
                TenderActionPriority,
            ),
            actions_by_category=_with_enum_defaults(
                self._repository.count_by_action_type(),
                TenderActionType,
            ),
            actions_by_assignee=self._repository.count_by_assigned_to(),
            actions_by_role=self._repository.count_by_assigned_role(),
            actions_by_tender=self._repository.count_by_tender_reference(),
            upcoming_due_actions=[
                _due_item_to_model(record, due_at)
                for due_at, record in upcoming
            ],
        )


def tender_action_dashboard_to_dict(
    dashboard: TenderActionDashboard,
) -> dict[str, Any]:
    """Convert a dashboard DTO to a JSON-friendly dict."""

    data = asdict(dashboard)
    data["upcoming_due_actions"] = [
        tender_action_due_item_to_dict(item)
        for item in dashboard.upcoming_due_actions
    ]
    return data


def tender_action_due_item_to_dict(item: TenderActionDueItem) -> dict[str, Any]:
    """Convert one due action item to a JSON-friendly dict."""

    data = asdict(item)
    data["action_type"] = item.action_type.value
    data["priority"] = item.priority.value
    data["state"] = item.state.value
    return data


def _with_enum_defaults(counts: dict[str, int], enum_type: Any) -> dict[str, int]:
    return {item.value: int(counts.get(item.value, 0)) for item in enum_type}


def _due_items(
    records: list[TenderActionRecord],
) -> list[tuple[datetime, TenderActionRecord]]:
    items = []
    for record in records:
        due_at = record_due_at(record)
        if due_at is not None:
            items.append((due_at, record))
    return items


def _due_item_to_model(
    record: TenderActionRecord,
    due_at: datetime,
) -> TenderActionDueItem:
    return TenderActionDueItem(
        action_id=record.action_id,
        tender_reference=record.tender_reference,
        action_type=record.action_type,
        priority=record.priority,
        state=record.state,
        assigned_to=record.assigned_to,
        assigned_role=record.assigned_role,
        due_at=due_at.isoformat(),
        updated_at=record.updated_at,
    )
