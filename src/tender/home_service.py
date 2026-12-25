"""What each person has to do now, chosen by the server from their rights."""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, TypeVar

from .overview_service import DossierRow, TenderOverviewService, row_to_dict, stage_counts

logger = logging.getLogger(__name__)

TASK_LIMIT = 6
UPCOMING_LIMIT = 4
APPROVAL_LIMIT = 200
# A temporary password nobody changed for this long deserves a new one.
UNUSED_ACCESS_DAYS = 7

T = TypeVar("T")


@dataclass(frozen=True)
class HomeReader:
    """The signed-in person, as the home page needs to know them."""

    user_id: str
    names: frozenset[str]
    can_buy: bool
    can_decide: bool
    is_admin: bool


class HomeService:
    """Build one home page. A part that cannot be read is said to be unavailable."""

    def __init__(
        self,
        overview: TenderOverviewService,
        *,
        approvals: Any,
        facts: Any,
        accounts: Callable[[], list[Any]],
        connections: Callable[[], list[dict[str, Any]]],
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._overview = overview
        self._approvals = approvals
        self._facts = facts
        self._accounts = accounts
        self._connections = connections
        self._clock = clock

    def build(self, reader: HomeReader, *, actor_id: str, day_start: datetime) -> dict[str, Any]:
        """Return the tasks, figures and states this person may see."""

        unavailable: list[str] = []

        def read(name: str, action: Callable[[], T]) -> T | None:
            try:
                return action()
            except Exception:
                logger.exception("Home page part unavailable: %s", name)
                unavailable.append(name)
                return None

        rows = read("dossiers", self._overview.rows)
        decisions = (
            read("approvals", lambda: self._decisions(reader, actor_id))
            if reader.can_decide
            else None
        )
        connections = read("connections", self._connections) if reader.is_admin else None
        accounts = (
            read("accounts", self._accounts) if reader.is_admin or decisions is not None else None
        )
        done = read(
            "done", lambda: self._facts.done_since(reader.user_id, _iso(day_start))
        )

        # A supplier choice carries no title of its own: the dossier gives it.
        titles = {row.item.tender_reference: row.item.title for row in rows or []}
        for item in done or []:
            item["title"] = item["title"] or titles.get(item["tender_reference"])

        tasks: list[dict[str, Any]] = []
        if reader.is_admin:
            tasks += _connection_tasks(connections or [])
            tasks += self._access_tasks(accounts or [])
        if decisions is not None:
            tasks += _decision_tasks(decisions, rows or [], reader, accounts or [])
        if reader.can_buy:
            tasks += _buyer_tasks(rows or [], reader)
        tasks.sort(key=_task_order)

        data: dict[str, Any] = {
            "tasks": tasks[:TASK_LIMIT],
            "task_total": len(tasks),
            "done_today": done,
            "unavailable": unavailable,
            "stages": None
            if rows is None
            else {
                "team": stage_counts(rows),
                "mine": stage_counts([row for row in rows if _is_mine(row, reader)]),
            },
            "upcoming": None
            if rows is None
            else {
                "team": _upcoming(rows),
                "mine": _upcoming([row for row in rows if _is_mine(row, reader)]),
            },
            "late": None
            if rows is None
            else {
                "team": sum(row.late for row in rows),
                "mine": sum(row.late for row in rows if _is_mine(row, reader)),
            },
        }
        if reader.can_decide:
            data["decisions"] = None if decisions is None else _decision_figures(decisions)
        if reader.is_admin:
            data["connections"] = connections
            data["accounts"] = (
                None
                if accounts is None
                else {
                    "active": sum(user.is_active for user in accounts),
                    "waiting_first_login": sum(
                        user.is_active and user.must_change_password for user in accounts
                    ),
                }
            )
        return data

    def _decisions(self, reader: HomeReader, actor_id: str) -> list[dict[str, Any]]:
        """Return every request this person may decide on, never their own."""

        found: list[dict[str, Any]] = []
        offset = 0
        while True:
            page = self._approvals.list_approvals(
                "pending",
                user_id=reader.user_id,
                actor_id=actor_id,
                limit=APPROVAL_LIMIT,
                offset=offset,
            )
            found += page["approvals"]
            offset += APPROVAL_LIMIT
            if not page["pagination"]["has_more"]:
                return [item for item in found if item["step"] and not item["is_own_request"]]

    def _access_tasks(self, accounts: list[Any]) -> list[dict[str, Any]]:
        limit = _iso(self._clock() - timedelta(days=UNUSED_ACCESS_DAYS))
        return [
            _task("renew_access", user.user_id, title=user.display_name, since=user.updated_at)
            for user in accounts
            if user.is_active and user.must_change_password and user.updated_at < limit
        ]


def _task(kind: str, identifier: str, **values: Any) -> dict[str, Any]:
    return {
        "id": f"{kind}:{identifier}",
        "kind": kind,
        "title": None,
        "tender_reference": None,
        "session_id": None,
        "validation_id": None,
        "saved_as_tender": None,
        "due_at": None,
        "late": False,
        "since": None,
        "given_to": None,
        **values,
    }


def _connection_tasks(connections: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [
        _task("reconnect", item["service"], since=item.get("since"))
        for item in connections
        if item["state"] == "interrupted"
    ]


def _decision_tasks(
    decisions: list[dict[str, Any]],
    rows: list[DossierRow],
    reader: HomeReader,
    accounts: list[Any],
) -> list[dict[str, Any]]:
    people = {
        name: account.display_name
        for account in accounts
        for name in (account.user_id, account.email)
    }
    by_reference = {row.item.tender_reference: row for row in rows}
    tasks = []
    for item in decisions:
        row = by_reference.get(item["tender_reference"])
        # The delay belongs to the action that follows this very request.
        timed = (
            row
            if row and row.action and row.action.validation_id == item["validation_id"]
            else None
        )
        given_to = timed.action.assigned_to if timed and timed.action else None
        kind = "record_award" if item["step"] == "award" else f"decide_{item['kind']}"
        tasks.append(
            _task(
                kind,
                item["validation_id"],
                title=item["title"] or (row.item.title if row else None),
                tender_reference=item["tender_reference"],
                validation_id=item["validation_id"],
                due_at=timed.due_at if timed else None,
                late=timed.late if timed else False,
                since=item["requested_at"],
                # Any validator may still decide: the person named could be away.
                given_to=None if given_to in reader.names else people.get(given_to or ""),
            )
        )
    return tasks


def _buyer_tasks(rows: list[DossierRow], reader: HomeReader) -> list[dict[str, Any]]:
    return [
        _task(
            row.next_step or "",
            row.item.tender_reference,
            title=row.item.title,
            tender_reference=row.item.tender_reference,
            session_id=row.item.document.session_id if row.item.document else None,
            saved_as_tender=row.item.saved_as_tender,
            due_at=row.due_at,
            late=row.late,
            since=row.item.updated_at,
        )
        for row in rows
        if row.next_role == "buyer" and _is_mine(row, reader)
    ]


def _is_mine(row: DossierRow, reader: HomeReader) -> bool:
    if row.item.owner_user_id == reader.user_id:
        return True
    return row.action is not None and row.action.assigned_to in reader.names


def _task_order(task: dict[str, Any]) -> tuple[bool, bool, str, str]:
    """What is given to this person, nearest due date first, then what waited the longest."""

    return (task["given_to"] is not None, task["due_at"] is None, task["due_at"] or "", task["since"] or "")


def _upcoming(rows: list[DossierRow]) -> list[dict[str, Any]]:
    return [row_to_dict(row) for row in rows if row.due_at][:UPCOMING_LIMIT]


def _decision_figures(decisions: list[dict[str, Any]]) -> dict[str, Any]:
    """Count the decisions, and add up the amounts only when they can be added."""

    prices = []
    for item in decisions:
        if item["kind"] != "supplier_choice" or item["step"] != "decide":
            continue
        offer = next(
            (
                offer
                for offer in item["offers"]
                if offer["supplier_name"] and offer["supplier_name"] == item["proposed_supplier"]
            ),
            None,
        )
        prices.append((offer["total_price"], offer["currency"]) if offer else (None, None))
    currencies = {currency for _price, currency in prices}
    complete = all(price is not None and currency for price, currency in prices)
    return {
        "count": len(decisions),
        "supplier_choices": len(prices),
        "amount": {
            "total": sum(price for price, _currency in prices),
            "currency": next(iter(currencies)),
        }
        if prices and complete and len(currencies) == 1
        else None,
    }


def _iso(moment: datetime) -> str:
    return moment.astimezone(UTC).isoformat()
