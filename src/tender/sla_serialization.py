"""Serialization helpers for tender SLA models."""

from __future__ import annotations

from dataclasses import asdict
from typing import Any

from .models import TenderActionSLA, TenderSLAEscalationEvent, TenderSLAPolicy, TenderSLASummary


def tender_sla_policy_to_dict(policy: TenderSLAPolicy) -> dict[str, Any]:
    """Convert an SLA policy to a JSON-friendly dict."""

    data = asdict(policy)
    data["priority"] = policy.priority.value
    data["action_type"] = policy.action_type.value if policy.action_type else None
    return data


def tender_action_sla_to_dict(record: TenderActionSLA) -> dict[str, Any]:
    """Convert an SLA record to a JSON-friendly dict."""

    data = asdict(record)
    data["priority"] = record.priority.value
    data["action_type"] = record.action_type.value
    data["status"] = record.status.value
    return data


def tender_action_escalation_to_dict(
    event: TenderSLAEscalationEvent,
) -> dict[str, Any]:
    """Convert an SLA escalation event to a JSON-friendly dict."""

    return asdict(event)


def tender_sla_summary_to_dict(summary: TenderSLASummary) -> dict[str, Any]:
    """Convert an SLA summary to a JSON-friendly dict."""

    return asdict(summary)
