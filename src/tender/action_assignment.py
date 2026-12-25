"""Who should handle an action, when nobody was chosen by hand.

Fixed rules: the buyer who follows the tender handles its purchasing actions. A
decision goes to a validator other than that buyer, the one with the fewest
decisions waiting. A choice made by a person is never replaced, unless the account
it names was closed. Being assigned gives no right: the server checks those apart.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from typing import Any

from src.auth.models import EVARole

from .models import TenderActionRecord, TenderActionType

# Actions a validator handles. The others belong to the buyer who follows the tender.
VALIDATOR_ACTIONS = frozenset(
    {TenderActionType.REVIEW_VALIDATION, TenderActionType.RECORD_FINAL_DECISION}
)
AUTOMATIC = "assigned_automatically"


@dataclass(frozen=True)
class ProposedAssignee:
    """A person, or everybody of a role when nobody in particular can be named."""

    assigned_to: str | None = None
    assigned_role: str | None = None


class ActionAssigner:
    """Name the person of each open action."""

    def __init__(self, accounts: Callable[[], list[Any]]) -> None:
        self._accounts = accounts

    def propose(
        self, records: Iterable[TenderActionRecord], owners: Mapping[str, str | None]
    ) -> dict[str, ProposedAssignee]:
        """Return the changes only, by action ID."""

        accounts = self._accounts()
        by_name = {
            name: account
            for account in accounts
            for name in (account.email, account.user_id)
        }
        waiting: Counter[str] = Counter()
        followed: dict[str, str] = {}
        to_assign = []
        for record in sorted(records, key=lambda item: (item.created_at, item.action_id)):
            if _keeps_its_assignee(record, by_name):
                account = by_name.get(record.assigned_to or "")
                if account and record.action_type in VALIDATOR_ACTIONS:
                    waiting[account.user_id] += 1
                    followed[record.tender_reference] = account.user_id
            else:
                to_assign.append(record)

        changes: dict[str, ProposedAssignee] = {}
        for record in to_assign:
            owner = owners.get(record.tender_reference)
            if record.action_type in VALIDATOR_ACTIONS:
                chosen = _validator(accounts, owner, waiting, followed.get(record.tender_reference))
                if chosen:
                    waiting[chosen] += 1
                    followed[record.tender_reference] = chosen
                role = EVARole.VALIDATOR
            else:
                account = by_name.get(owner or "")
                chosen = (
                    account.user_id
                    if account and account.is_active and EVARole.BUYER in account.roles
                    else None
                )
                role = EVARole.BUYER
            proposal = (
                ProposedAssignee(assigned_to=chosen)
                if chosen
                else ProposedAssignee(assigned_role=role.value)
            )
            if proposal != ProposedAssignee(record.assigned_to, record.assigned_role):
                changes[record.action_id] = proposal
        return changes


def _keeps_its_assignee(record: TenderActionRecord, by_name: Mapping[str, Any]) -> bool:
    if record.assigned_to:
        account = by_name.get(record.assigned_to)
        return account is None or account.is_active
    if record.assigned_role:
        # A role given for want of anyone is looked at again: somebody may have come.
        return not record.metadata.get(AUTOMATIC)
    # Somebody already said they were handling it.
    return record.acknowledged_by is not None


def _validator(
    accounts: list[Any], owner: str | None, waiting: Counter[str], followed_by: str | None
) -> str | None:
    """Nobody decides on their own request."""

    able = [
        account
        for account in accounts
        if account.is_active and EVARole.VALIDATOR in account.roles and account.user_id != owner
    ]
    if any(account.user_id == followed_by for account in able):
        return followed_by
    chosen = min(
        able,
        # Someone who never signed in may not know that they are expected.
        key=lambda item: (
            item.must_change_password,
            waiting[item.user_id],
            item.display_name.lower(),
            item.user_id,
        ),
        default=None,
    )
    return chosen.user_id if chosen else None
