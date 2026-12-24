"""Operational reporting for managed tender actions."""

from __future__ import annotations

import csv
from datetime import UTC, datetime
from io import StringIO
from typing import Any

from .action_dashboard_service import (
    TenderActionDashboardService,
    tender_action_due_item_to_dict,
)
from .csv_cells import safe_cell
from .models import (
    TenderActionOperationalReport,
    TenderActionPriority,
    TenderActionState,
    TenderActionType,
)


class TenderActionReportService:
    """Generate read-only operational reports from dashboard metrics."""

    def __init__(self, dashboard_service: TenderActionDashboardService) -> None:
        self._dashboard_service = dashboard_service

    def generate_report(
        self,
        *,
        generated_at: datetime | None = None,
    ) -> TenderActionOperationalReport:
        """Build a report from the current dashboard DTO."""

        dashboard = self._dashboard_service.get_dashboard()
        timestamp = (generated_at or datetime.now(UTC)).astimezone(UTC).isoformat()
        return TenderActionOperationalReport(
            generated_at=timestamp,
            dashboard_summary={
                "total_managed_actions": dashboard.total_managed_actions,
                "open_actions": dashboard.open_actions,
                "acknowledged_actions": dashboard.acknowledged_actions,
                "completed_actions": dashboard.completed_actions,
                "dismissed_actions": dashboard.dismissed_actions,
                "overdue_actions": dashboard.overdue_actions,
            },
            action_state_summary={
                TenderActionState.OPEN.value: dashboard.open_actions,
                TenderActionState.ACKNOWLEDGED.value: dashboard.acknowledged_actions,
                TenderActionState.RESOLVED.value: dashboard.completed_actions,
                TenderActionState.DISMISSED.value: dashboard.dismissed_actions,
            },
            priority_summary=_ordered_enum_counts(
                dashboard.actions_by_priority,
                TenderActionPriority,
            ),
            category_summary=_ordered_enum_counts(
                dashboard.actions_by_category,
                TenderActionType,
            ),
            assignee_summary=_ordered_text_counts(dashboard.actions_by_assignee),
            role_summary=_ordered_text_counts(dashboard.actions_by_role),
            tender_summary=_ordered_text_counts(dashboard.actions_by_tender),
            overdue_summary={"overdue_actions": dashboard.overdue_actions},
            upcoming_due_actions=dashboard.upcoming_due_actions,
        )

    def export_json(
        self,
        *,
        generated_at: datetime | None = None,
    ) -> dict[str, Any]:
        """Return a JSON-friendly operational report."""

        return tender_action_operational_report_to_dict(
            self.generate_report(generated_at=generated_at)
        )

    def export_csv(
        self,
        *,
        generated_at: datetime | None = None,
    ) -> str:
        """Return the operational report as deterministic CSV text."""

        return tender_action_operational_report_to_csv(
            self.generate_report(generated_at=generated_at)
        )


def tender_action_operational_report_to_dict(
    report: TenderActionOperationalReport,
) -> dict[str, Any]:
    """Convert an operational report to a JSON-friendly dict."""

    return {
        "generated_at": report.generated_at,
        "dashboard_summary": report.dashboard_summary,
        "action_state_summary": report.action_state_summary,
        "priority_summary": report.priority_summary,
        "category_summary": report.category_summary,
        "assignee_summary": report.assignee_summary,
        "role_summary": report.role_summary,
        "tender_summary": report.tender_summary,
        "overdue_summary": report.overdue_summary,
        "upcoming_due_actions": [
            tender_action_due_item_to_dict(item)
            for item in report.upcoming_due_actions
        ],
    }


def tender_action_operational_report_to_csv(
    report: TenderActionOperationalReport,
) -> str:
    """Convert an operational report to CSV text."""

    output = StringIO()
    fieldnames = [
        "section",
        "key",
        "value",
        "action_id",
        "tender_reference",
        "action_type",
        "priority",
        "state",
        "assigned_to",
        "assigned_role",
        "due_at",
        "updated_at",
    ]
    writer = _SafeWriter(output, fieldnames=fieldnames, lineterminator="\n")
    writer.writeheader()
    writer.writerow(_summary_row("report", "generated_at", report.generated_at))
    for section, values in (
        ("dashboard_summary", report.dashboard_summary),
        ("action_state_summary", report.action_state_summary),
        ("priority_summary", report.priority_summary),
        ("category_summary", report.category_summary),
        ("assignee_summary", report.assignee_summary),
        ("role_summary", report.role_summary),
        ("tender_summary", report.tender_summary),
        ("overdue_summary", report.overdue_summary),
    ):
        for key, value in values.items():
            writer.writerow(_summary_row(section, key, value))
    for index, item in enumerate(report.upcoming_due_actions, start=1):
        writer.writerow(
            {
                "section": "upcoming_due_actions",
                "key": str(index),
                "value": "",
                "action_id": item.action_id,
                "tender_reference": item.tender_reference,
                "action_type": item.action_type.value,
                "priority": item.priority.value,
                "state": item.state.value,
                "assigned_to": item.assigned_to or "",
                "assigned_role": item.assigned_role or "",
                "due_at": item.due_at,
                "updated_at": item.updated_at,
            }
        )
    return output.getvalue()


class _SafeWriter(csv.DictWriter):
    """Keep a spreadsheet from running a cell that looks like a formula."""

    def writerow(self, rowdict: dict[str, Any]) -> Any:
        return super().writerow({key: safe_cell(value) for key, value in rowdict.items()})


def _summary_row(section: str, key: str, value: Any) -> dict[str, Any]:
    return {
        "section": section,
        "key": key,
        "value": value,
        "action_id": "",
        "tender_reference": "",
        "action_type": "",
        "priority": "",
        "state": "",
        "assigned_to": "",
        "assigned_role": "",
        "due_at": "",
        "updated_at": "",
    }


def _ordered_enum_counts(counts: dict[str, int], enum_type: Any) -> dict[str, int]:
    return {item.value: int(counts.get(item.value, 0)) for item in enum_type}


def _ordered_text_counts(counts: dict[str, int]) -> dict[str, int]:
    return {key: int(counts[key]) for key in sorted(counts)}
