"""Analytics and performance metrics for managed tender actions."""

from __future__ import annotations

from collections import Counter
from dataclasses import asdict
from datetime import UTC, date, datetime, time, timedelta
from typing import Protocol

from .action_due_dates import is_closed_action, normalize_datetime, record_due_at
from .models import (
    TenderActionAnalyticsResult,
    TenderActionAnalyticsSummary,
    TenderActionMetricBreakdownItem,
    TenderActionPriority,
    TenderActionRecord,
    TenderActionReminderState,
    TenderActionState,
    TenderActionTrendPoint,
    TenderActionTrendResult,
    TenderActionType,
)


class TenderActionAnalyticsError(ValueError):
    """Raised when analytics input is invalid."""


class TenderActionAnalyticsRepository(Protocol):
    """Read boundary for managed action analytics."""

    def list_for_analytics(
        self,
        *,
        state: TenderActionState | None = None,
        priority: TenderActionPriority | None = None,
        action_type: TenderActionType | None = None,
        assigned_to: str | None = None,
        assigned_role: str | None = None,
        tender_reference: str | None = None,
        created_from: str | None = None,
        created_to: str | None = None,
    ) -> list[TenderActionRecord]:
        """Return filtered action records."""


class TenderActionReminderAnalyticsRepository(Protocol):
    """Read boundary for reminder analytics."""

    def count_by_state(self) -> dict[str, int]:
        """Return reminder counts grouped by state."""

    def count_by_state_for_action_ids(self, action_ids: set[str]) -> dict[str, int]:
        """Return reminder counts grouped by state for matching action IDs."""


class TenderActionAnalyticsService:
    """Calculate read-only operational analytics for managed tender actions."""

    def __init__(
        self,
        action_repository: TenderActionAnalyticsRepository,
        reminder_repository: TenderActionReminderAnalyticsRepository,
    ) -> None:
        self._action_repository = action_repository
        self._reminder_repository = reminder_repository

    def get_analytics(
        self,
        *,
        tender_reference: str | None = None,
        state: TenderActionState | None = None,
        priority: TenderActionPriority | None = None,
        action_type: TenderActionType | None = None,
        assigned_to: str | None = None,
        assigned_role: str | None = None,
        created_from: datetime | None = None,
        created_to: datetime | None = None,
        upcoming_window_hours: int = 24,
        now: datetime | None = None,
    ) -> TenderActionAnalyticsResult:
        """Return summary and breakdown analytics."""

        if upcoming_window_hours < 0:
            raise TenderActionAnalyticsError("upcoming_window_hours must be >= 0.")
        if (
            created_from is not None
            and created_to is not None
            and normalize_datetime(created_from) > normalize_datetime(created_to)
        ):
            raise TenderActionAnalyticsError(
                "created_from must be before or equal to created_to."
            )
        effective_now = normalize_datetime(now or datetime.now(UTC))
        records = self._records(
            tender_reference=tender_reference,
            state=state,
            priority=priority,
            action_type=action_type,
            assigned_to=assigned_to,
            assigned_role=assigned_role,
            created_from=created_from,
            created_to=created_to,
        )
        total = len(records)
        state_counts = Counter(record.state.value for record in records)
        non_closed = [record for record in records if not is_closed_action(record)]
        due_metrics = _due_metrics(
            non_closed,
            effective_now,
            upcoming_window_hours,
        )
        reminder_counts = _with_reminder_defaults(
            self._reminder_repository.count_by_state_for_action_ids(
                {record.action_id for record in records}
            )
        )
        resolved = state_counts[TenderActionState.RESOLVED.value]
        average_resolution = _average_resolution_time_hours(records)
        summary = TenderActionAnalyticsSummary(
            generated_at=effective_now.isoformat(),
            total_actions=total,
            open_actions=state_counts[TenderActionState.OPEN.value],
            in_progress_actions=state_counts[TenderActionState.IN_PROGRESS.value],
            resolved_actions=resolved,
            dismissed_actions=state_counts[TenderActionState.DISMISSED.value],
            overdue_actions=due_metrics["overdue"],
            upcoming_due_actions=due_metrics["upcoming"],
            actions_without_due_date=due_metrics["without_due_date"],
            active_reminders=reminder_counts[TenderActionReminderState.ACTIVE.value],
            acknowledged_reminders=reminder_counts[
                TenderActionReminderState.ACKNOWLEDGED.value
            ],
            dismissed_reminders=reminder_counts[
                TenderActionReminderState.DISMISSED.value
            ],
            resolution_rate=_percentage(resolved, total),
            overdue_rate=_percentage(due_metrics["overdue"], len(non_closed)),
            average_resolution_time_hours=average_resolution,
        )
        return TenderActionAnalyticsResult(
            summary=summary,
            by_state=_breakdown(
                Counter(record.state.value for record in records),
                total,
            ),
            by_priority=_breakdown(
                Counter(record.priority.value for record in records),
                total,
            ),
            by_action_type=_breakdown(
                Counter(record.action_type.value for record in records),
                total,
            ),
            by_assignee=_breakdown(
                Counter(record.assigned_to or "unassigned" for record in records),
                total,
            ),
            by_role=_breakdown(
                Counter(record.assigned_role or "unassigned" for record in records),
                total,
            ),
        )

    def get_trends(
        self,
        *,
        start_date: date,
        end_date: date,
        interval: str = "day",
        tender_reference: str | None = None,
        state: TenderActionState | None = None,
        priority: TenderActionPriority | None = None,
        action_type: TenderActionType | None = None,
        assigned_to: str | None = None,
        assigned_role: str | None = None,
    ) -> TenderActionTrendResult:
        """Return daily trend counts for managed tender actions."""

        if interval != "day":
            raise TenderActionAnalyticsError("Only day interval is supported.")
        if start_date > end_date:
            raise TenderActionAnalyticsError("start_date must be before or equal to end_date.")
        records = self._records(
            tender_reference=tender_reference,
            state=state,
            priority=priority,
            action_type=action_type,
            assigned_to=assigned_to,
            assigned_role=assigned_role,
        )
        points = []
        current = start_date
        while current <= end_date:
            points.append(_trend_point(current, records))
            current += timedelta(days=1)
        return TenderActionTrendResult(
            start_date=start_date.isoformat(),
            end_date=end_date.isoformat(),
            interval=interval,
            points=points,
        )

    def _records(
        self,
        *,
        tender_reference: str | None = None,
        state: TenderActionState | None = None,
        priority: TenderActionPriority | None = None,
        action_type: TenderActionType | None = None,
        assigned_to: str | None = None,
        assigned_role: str | None = None,
        created_from: datetime | None = None,
        created_to: datetime | None = None,
    ) -> list[TenderActionRecord]:
        return self._action_repository.list_for_analytics(
            state=state,
            priority=priority,
            action_type=action_type,
            assigned_to=assigned_to,
            assigned_role=assigned_role,
            tender_reference=tender_reference,
            created_from=(
                normalize_datetime(created_from).isoformat()
                if created_from is not None
                else None
            ),
            created_to=(
                normalize_datetime(created_to).isoformat()
                if created_to is not None
                else None
            ),
        )


def tender_action_analytics_result_to_dict(
    result: TenderActionAnalyticsResult,
) -> dict:
    """Convert analytics result to a JSON-friendly dict."""

    return {
        "summary": asdict(result.summary),
        "by_state": [asdict(item) for item in result.by_state],
        "by_priority": [asdict(item) for item in result.by_priority],
        "by_action_type": [asdict(item) for item in result.by_action_type],
        "by_assignee": [asdict(item) for item in result.by_assignee],
        "by_role": [asdict(item) for item in result.by_role],
    }


def tender_action_trend_result_to_dict(result: TenderActionTrendResult) -> dict:
    """Convert trend result to a JSON-friendly dict."""

    return {
        "start_date": result.start_date,
        "end_date": result.end_date,
        "interval": result.interval,
        "points": [asdict(point) for point in result.points],
    }


def _due_metrics(
    records: list[TenderActionRecord],
    now: datetime,
    upcoming_window_hours: int,
) -> dict[str, int]:
    overdue = upcoming = without_due_date = 0
    window_end = now + timedelta(hours=upcoming_window_hours)
    for record in records:
        due_at = record_due_at(record)
        if due_at is None:
            without_due_date += 1
        elif due_at < now:
            overdue += 1
        elif due_at <= window_end:
            upcoming += 1
    return {
        "overdue": overdue,
        "upcoming": upcoming,
        "without_due_date": without_due_date,
    }


def _average_resolution_time_hours(
    records: list[TenderActionRecord],
) -> float | None:
    durations = []
    for record in records:
        if record.state is not TenderActionState.RESOLVED:
            continue
        created_at = _parse_timestamp(record.created_at)
        resolved_at = _parse_timestamp(record.updated_at)
        if created_at is None or resolved_at is None or resolved_at < created_at:
            continue
        durations.append((resolved_at - created_at).total_seconds() / 3600)
    if not durations:
        return None
    return round(sum(durations) / len(durations), 2)


def _trend_point(day: date, records: list[TenderActionRecord]) -> TenderActionTrendPoint:
    created = resolved = dismissed = overdue = 0
    day_end = normalize_datetime(datetime.combine(day, time.max, tzinfo=UTC))
    for record in records:
        created_at = _parse_timestamp(record.created_at)
        updated_at = _parse_timestamp(record.updated_at)
        due_at = record_due_at(record)
        if created_at is not None and created_at.date() == day:
            created += 1
        if (
            record.state is TenderActionState.RESOLVED
            and updated_at is not None
            and updated_at.date() == day
        ):
            resolved += 1
        if (
            record.state is TenderActionState.DISMISSED
            and updated_at is not None
            and updated_at.date() == day
        ):
            dismissed += 1
        if (
            not is_closed_action(record)
            and due_at is not None
            and created_at is not None
            and created_at <= day_end
            and due_at < day_end
        ):
            overdue += 1
    return TenderActionTrendPoint(
        date=day.isoformat(),
        created=created,
        resolved=resolved,
        dismissed=dismissed,
        overdue=overdue,
    )


def _breakdown(counter: Counter, total: int) -> list[TenderActionMetricBreakdownItem]:
    return [
        TenderActionMetricBreakdownItem(
            key=key,
            count=count,
            percentage=_percentage(count, total),
        )
        for key, count in sorted(counter.items(), key=lambda item: (-item[1], item[0]))
    ]


def _percentage(numerator: int, denominator: int) -> float:
    if denominator <= 0:
        return 0.0
    return round((numerator / denominator) * 100, 2)


def _parse_timestamp(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return normalize_datetime(datetime.fromisoformat(value.replace("Z", "+00:00")))
    except ValueError:
        return None


def _with_reminder_defaults(counts: dict[str, int]) -> dict[str, int]:
    return {
        state.value: int(counts.get(state.value, 0))
        for state in TenderActionReminderState
    }
