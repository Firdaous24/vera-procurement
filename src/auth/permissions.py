"""Centralized role and permission definitions."""

from __future__ import annotations

from enum import Enum

from src.auth.models import EVARole


class Permission(str, Enum):
    """Supported permissions. Reading tenders only requires being signed in."""

    ADMIN_ACCESS = "admin.access"
    ASSISTANT_USE = "assistant.use"
    TENDER_CREATE = "tender.create"
    SUPPLIER_ASSIGN = "supplier.assign"
    SUPPLIER_EVALUATE = "supplier.evaluate"
    VALIDATION_REQUEST = "validation.request"
    VALIDATION_DECIDE = "validation.decide"
    WORKFLOW_START = "workflow.start"
    WORKFLOW_RESUME = "workflow.resume"
    ACTION_MANAGE = "action.manage"


PERMISSIONS_BY_ROLE: dict[EVARole, frozenset[Permission]] = {
    EVARole.BUYER: frozenset(
        {
            Permission.ASSISTANT_USE,
            Permission.TENDER_CREATE,
            Permission.SUPPLIER_ASSIGN,
            Permission.SUPPLIER_EVALUATE,
            Permission.VALIDATION_REQUEST,
            Permission.WORKFLOW_START,
            Permission.WORKFLOW_RESUME,
            Permission.ACTION_MANAGE,
        }
    ),
    # Resuming lets the workflow record the decision the validator just made.
    EVARole.VALIDATOR: frozenset(
        {Permission.VALIDATION_DECIDE, Permission.WORKFLOW_RESUME}
    ),
    # Administration deliberately grants no purchasing or approval right.
    EVARole.ADMIN: frozenset({Permission.ADMIN_ACCESS}),
}


def permissions_for_roles(roles: tuple[EVARole, ...]) -> frozenset[str]:
    """Return string permissions granted to a role set."""

    return frozenset(
        permission.value for role in roles for permission in PERMISSIONS_BY_ROLE[role]
    )
