"""The actions shown to users, with the tender, the person and the due date of each."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Literal

from .action_assignment import AUTOMATIC, VALIDATOR_ACTIONS
from .models import TenderActionPriority, TenderActionRecord
from .overview_service import OPEN_STATES, ActionRepository, parse_moment, plain_text
from .registry_service import TenderRegistryService
from .sla_service import TenderSLAService

ActionScope = Literal["mine", "team"]
ActionView = Literal["todo", "done", "all"]
ActionDue = Literal["late", "week"]

# A reminder comes the day before the due date, and stays until the action is done.
REMINDER_WINDOW = timedelta(hours=24)


@dataclass(frozen=True)
class ActionReader:
    """The signed-in person, as the list of actions needs to know them."""

    user_id: str
    names: frozenset[str]
    roles: frozenset[str]


@dataclass(frozen=True)
class ActionFilters:
    """What the user asked to see."""

    scope: ActionScope = "mine"
    view: ActionView = "todo"
    search: str | None = None
    priority: TenderActionPriority | None = None
    due: ActionDue | None = None
    action_id: str | None = None


class TenderActionOverviewService:
    """Read the actions the way users see them."""

    def __init__(
        self,
        actions: ActionRepository,
        registry_service: TenderRegistryService,
        sla_service: TenderSLAService,
        *,
        accounts: Callable[[], list[Any]],
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._actions = actions
        self._registry = registry_service
        self._slas = sla_service
        self._accounts = accounts
        self._clock = clock

    def list_page(
        self, reader: ActionReader, filters: ActionFilters, *, limit: int, offset: int
    ) -> dict[str, Any]:
        """Return a page, the nearest due date first, with exact counts."""

        accounts = self._accounts()
        rows = self._rows(reader, accounts)
        if filters.action_id is not None:
            in_scope = [row for row in rows if row["action_id"] == filters.action_id]
            matching = in_scope
        else:
            in_scope = [row for row in rows if filters.scope == "team" or row["mine"]]
            matching = self._matching(in_scope, filters)
        page = matching[offset : offset + limit]
        todo = [row for row in in_scope if row["open"]]
        return {
            "actions": page,
            "todo_count": len(todo),
            "late_count": sum(row["late"] for row in todo),
            "people": [
                {"user_id": account.user_id, "name": account.display_name}
                for account in accounts
                if account.is_active
            ],
            "pagination": {
                "limit": limit,
                "offset": offset,
                "returned": len(page),
                "total": len(matching),
                "has_more": offset + len(page) < len(matching),
            },
        }

    def reminders(self, reader: ActionReader) -> dict[str, Any]:
        """Return what this person must do within a day or is late, the oldest first.

        Calculated at each reading: a reminder is never missing nor out of date.
        """

        limit = self._clock() + REMINDER_WINDOW
        found = [
            row
            for row in self._rows(reader, self._accounts())
            if row["mine"]
            and row["open"]
            and row["due_at"] is not None
            and parse_moment(row["due_at"]) <= limit
        ]
        return {
            "reminders": [
                {
                    key: row[key]
                    for key in (
                        "action_id", "action_type", "tender_reference", "title",
                        "validation_id", "due_at", "late",
                    )
                }
                for row in found
            ],
            "late_count": sum(row["late"] for row in found),
        }  # fmt: skip

    def _rows(self, reader: ActionReader, accounts: list[Any]) -> list[dict[str, Any]]:
        now = self._clock()
        records = self._actions.list(limit=self._actions.count(), offset=0)
        slas = self._slas.get_many_slas([record.action_id for record in records])
        tenders = {item.tender_reference: item for item in self._registry.list_dossiers()}
        names = {
            identifier: account.display_name
            for account in accounts
            for identifier in (account.email, account.user_id)
        }
        rows = []
        for record in records:
            tender = tenders.get(record.tender_reference)
            sla = slas.get(record.action_id)
            is_open = record.state in OPEN_STATES
            due_at = sla.due_at if sla else None
            owner = tender.owner_user_id if tender else None
            rows.append(
                {
                    "action_id": record.action_id,
                    "action_type": record.action_type.value,
                    "tender_reference": record.tender_reference,
                    "title": tender.title if tender else None,
                    "owner_name": tender.owner_name if tender else None,
                    "priority": record.priority.value,
                    "state": record.state.value,
                    "open": is_open,
                    "assigned_to": record.assigned_to,
                    "assigned_name": names.get(record.assigned_to, record.assigned_to)
                    if record.assigned_to
                    else None,
                    "assigned_role": record.assigned_role,
                    "assigned_automatically": bool(record.metadata.get(AUTOMATIC)),
                    "validation_id": record.validation_id,
                    "resolution_note": record.resolution_note,
                    "created_at": record.created_at,
                    "updated_at": record.updated_at,
                    "due_at": due_at,
                    "late": is_open and due_at is not None and now > parse_moment(due_at),
                    "completed_at": sla.completed_at if sla else None,
                    "escalation_level": sla.escalation_level if sla else 0,
                    "mine": _is_mine(record, reader, owner),
                }
            )
        return sorted(rows, key=_order)

    def _matching(
        self, rows: list[dict[str, Any]], filters: ActionFilters
    ) -> list[dict[str, Any]]:
        words = plain_text(filters.search).split()
        week = self._clock() + timedelta(days=7)

        def keep(row: dict[str, Any]) -> bool:
            if filters.view != "all" and row["open"] is not (filters.view == "todo"):
                return False
            if filters.priority is not None and row["priority"] != filters.priority.value:
                return False
            if filters.due == "late" and not row["late"]:
                return False
            if filters.due == "week" and (
                row["due_at"] is None or row["late"] or parse_moment(row["due_at"]) > week
            ):
                return False
            text = plain_text(
                f"{row['tender_reference']} {row['title'] or ''} {row['assigned_name'] or ''}"
            )
            return all(word in text for word in words)

        return [row for row in rows if keep(row)]


def _is_mine(record: TenderActionRecord, reader: ActionReader, owner: str | None) -> bool:
    if record.assigned_to:
        return record.assigned_to in reader.names
    if record.assigned_role:
        return record.assigned_role in reader.roles
    if record.action_type in VALIDATOR_ACTIONS:
        # Nobody decides on their own request.
        return "validator" in reader.roles and owner != reader.user_id
    return owner == reader.user_id


def _order(row: dict[str, Any]) -> tuple[Any, ...]:
    """What is still to do first, by nearest due date; then the latest closed."""

    if not row["open"]:
        return (1, False, -parse_moment(row["updated_at"]).timestamp(), row["action_id"])
    due = row["due_at"]
    return (0, due is None, parse_moment(due).timestamp() if due else 0.0, row["action_id"])
