"""Read-only tender action queue service."""

from __future__ import annotations

from dataclasses import asdict, replace
from datetime import UTC, datetime

from .models import (
    TenderActionItem,
    TenderActionPriority,
    TenderActionQueueResult,
    TenderActionQueueSummary,
    TenderActionType,
    TenderLifecycleStatus,
    TenderRegistryItem,
)
from .registry_service import TenderRegistryService


class TenderActionQueueService:
    """Build operational tender actions from lifecycle registry items."""

    def __init__(self, registry_service: TenderRegistryService) -> None:
        self._registry_service = registry_service

    def list_actions(
        self,
        *,
        action_type: TenderActionType | None = None,
        priority: TenderActionPriority | None = None,
        lifecycle_status: TenderLifecycleStatus | None = None,
        search: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> TenderActionQueueResult:
        """Return a paginated tender action queue."""

        actions = self._filtered_actions(
            action_type=action_type,
            priority=priority,
            lifecycle_status=lifecycle_status,
            search=search,
        )
        return TenderActionQueueResult(
            actions=actions[offset : offset + limit],
            total=len(actions),
            limit=limit,
            offset=offset,
        )

    def get_summary(self) -> TenderActionQueueSummary:
        """Return aggregate counts for the tender action queue."""

        actions = self._filtered_actions()
        counts_by_action_type = {action_type.value: 0 for action_type in TenderActionType}
        counts_by_priority = {
            priority.value: 0 for priority in TenderActionPriority
        }
        tender_refs_by_action: dict[TenderActionType, set[str]] = {
            action_type: set() for action_type in TenderActionType
        }
        for action in actions:
            counts_by_action_type[action.action_type.value] += 1
            counts_by_priority[action.priority.value] += 1
            tender_refs_by_action[action.action_type].add(action.tender_reference)
        return TenderActionQueueSummary(
            total_actions=len(actions),
            counts_by_action_type=counts_by_action_type,
            counts_by_priority=counts_by_priority,
            critical_actions=counts_by_priority[TenderActionPriority.CRITICAL.value],
            high_priority_actions=counts_by_priority[TenderActionPriority.HIGH.value],
            tenders_requiring_validation=len(
                tender_refs_by_action[TenderActionType.REVIEW_VALIDATION]
            ),
            tenders_ready_for_final_decision=len(
                tender_refs_by_action[TenderActionType.RECORD_FINAL_DECISION]
            ),
            failed_tenders=len(
                tender_refs_by_action[TenderActionType.INVESTIGATE_FAILED_PIPELINE]
            ),
            tenders_with_warnings=len(
                tender_refs_by_action[TenderActionType.REVIEW_WARNING]
            ),
        )

    def _filtered_actions(
        self,
        *,
        action_type: TenderActionType | None = None,
        priority: TenderActionPriority | None = None,
        lifecycle_status: TenderLifecycleStatus | None = None,
        search: str | None = None,
    ) -> list[TenderActionItem]:
        actions = _sort_actions(
            [
                action
                for item in self._registry_items(search=search)
                for action in _actions_from_registry_item(item)
            ]
        )
        if action_type is not None:
            actions = [
                action for action in actions if action.action_type is action_type
            ]
        if priority is not None:
            actions = [action for action in actions if action.priority is priority]
        if lifecycle_status is not None:
            actions = [
                action
                for action in actions
                if action.lifecycle_status is lifecycle_status
            ]
        return actions

    def _registry_items(self, *, search: str | None = None) -> list[TenderRegistryItem]:
        wanted = (search or "").strip().lower()
        return [
            item
            for item in self._registry_service.list_dossiers()
            if wanted in item.tender_reference.lower()
        ]


def tender_action_queue_result_to_dict(
    result: TenderActionQueueResult,
) -> dict[str, object]:
    """Convert an action queue result into a JSON-friendly dictionary."""

    returned = len(result.actions)
    return {
        "actions": [tender_action_item_to_dict(action) for action in result.actions],
        "pagination": {
            "limit": result.limit,
            "offset": result.offset,
            "returned": returned,
            "total": result.total,
            "has_more": result.offset + returned < result.total,
        },
    }


def tender_action_item_to_dict(action: TenderActionItem) -> dict[str, object]:
    """Convert an action item into a JSON-friendly dictionary."""

    data = asdict(action)
    data["action_type"] = action.action_type.value
    data["priority"] = action.priority.value
    data["lifecycle_status"] = action.lifecycle_status.value
    return data


def tender_action_queue_summary_to_dict(
    summary: TenderActionQueueSummary,
) -> dict[str, object]:
    """Convert an action queue summary into a JSON-friendly dictionary."""

    return asdict(summary)


def _actions_from_registry_item(item: TenderRegistryItem) -> list[TenderActionItem]:
    actions: list[TenderActionItem] = []
    if item.lifecycle_status is TenderLifecycleStatus.PENDING_VALIDATION:
        actions.append(
            _action(
                item,
                TenderActionType.REVIEW_VALIDATION,
                TenderActionPriority.HIGH,
                "Human validation is pending and must be reviewed.",
            )
        )
    if item.lifecycle_status is TenderLifecycleStatus.CHANGES_REQUESTED:
        actions.append(
            _action(
                item,
                TenderActionType.REVIEW_REQUESTED_CHANGES,
                TenderActionPriority.HIGH,
                "Human validation requested changes that need review.",
            )
        )
    if item.lifecycle_status is TenderLifecycleStatus.APPROVED_FOR_DECISION:
        actions.append(
            _action(
                item,
                TenderActionType.RECORD_FINAL_DECISION,
                TenderActionPriority.CRITICAL,
                "Validation is approved and a final decision must be recorded.",
            )
        )
    if item.lifecycle_status is TenderLifecycleStatus.FAILED:
        actions.append(
            _action(
                item,
                TenderActionType.INVESTIGATE_FAILED_PIPELINE,
                TenderActionPriority.CRITICAL,
                "The latest supplier pipeline run failed and needs investigation.",
            )
        )
    if item.lifecycle_status is TenderLifecycleStatus.INTAKE_STARTED and item.document:
        actions.extend(_document_actions(item))
    elif item.lifecycle_status is TenderLifecycleStatus.INTAKE_STARTED:
        actions.append(
            _action(
                item,
                TenderActionType.RESUME_STARTED_PIPELINE,
                TenderActionPriority.MEDIUM,
                "Supplier pipeline intake has started but is not completed.",
            )
        )
    if item.warning_count > 0:
        actions.append(
            _action(
                item,
                TenderActionType.REVIEW_WARNING,
                TenderActionPriority.MEDIUM,
                "Tender lifecycle contains warnings that should be reviewed.",
            )
        )
    return actions


def _document_actions(item: TenderRegistryItem) -> list[TenderActionItem]:
    """A specification needs an action once somebody waits for an answer."""

    document = item.document
    assert document is not None
    if document.status == "submitted":
        action = _action(
            item,
            TenderActionType.REVIEW_VALIDATION,
            TenderActionPriority.HIGH,
            "Le cahier des charges attend la décision d'un validateur.",
        )
    elif document.status in {"changes_requested", "rejected"}:
        action = _action(
            item,
            TenderActionType.REVIEW_REQUESTED_CHANGES,
            TenderActionPriority.HIGH,
            "Le validateur demande de corriger le cahier des charges.",
        )
    else:
        return []
    return [replace(action, validation_id=document.validation_id)]


def _action(
    item: TenderRegistryItem,
    action_type: TenderActionType,
    priority: TenderActionPriority,
    reason: str,
) -> TenderActionItem:
    return TenderActionItem(
        action_id=f"{item.tender_reference}:{action_type.value}",
        tender_reference=item.tender_reference,
        action_type=action_type,
        priority=priority,
        lifecycle_status=item.lifecycle_status,
        latest_pipeline_run_id=item.latest_pipeline_run_id,
        validation_id=item.validation_id,
        validation_status=item.validation_status,
        final_decision_status=item.final_decision_status,
        best_supplier_name=item.best_supplier_name,
        warning_count=item.warning_count,
        reason=reason,
        created_at=item.created_at,
        updated_at=item.updated_at,
        owner_user_id=item.owner_user_id,
    )


def _sort_actions(actions: list[TenderActionItem]) -> list[TenderActionItem]:
    priority_order = {
        TenderActionPriority.CRITICAL: 0,
        TenderActionPriority.HIGH: 1,
        TenderActionPriority.MEDIUM: 2,
        TenderActionPriority.LOW: 3,
    }
    return sorted(
        actions,
        key=lambda action: (
            priority_order[action.priority],
            _timestamp_sort_key(action.updated_at),
            action.tender_reference,
            action.action_type.value,
        ),
    )


def _timestamp_sort_key(value: str | None) -> tuple[int, float]:
    """Sort valid ISO timestamps newest first; invalid or missing values last."""

    if value is None:
        return (1, 0.0)
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return (1, 0.0)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return (0, -parsed.timestamp())
