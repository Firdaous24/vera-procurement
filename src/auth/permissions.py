"""Centralized EVA role and permission definitions."""

from __future__ import annotations

from enum import Enum

from src.auth.models import EVARole


class Permission(str, Enum):
    """Supported EVA permissions."""

    ADMIN_ACCESS = "admin.access"
    TENDER_CREATE = "tender.create"
    TENDER_MANAGE = "tender.manage"
    SUPPLIER_ASSIGN = "supplier.assign"
    SUPPLIER_VIEW = "supplier.view"
    SUPPLIER_EVALUATE = "supplier.evaluate"
    VALIDATION_DECIDE = "validation.decide"
    WORKFLOW_START = "workflow.start"
    WORKFLOW_RESUME = "workflow.resume"
    ACTION_MANAGE = "action.manage"


PERMISSIONS_BY_ROLE: dict[EVARole, frozenset[Permission]] = {
    EVARole.ADMIN: frozenset(Permission),
    EVARole.PROCUREMENT_MANAGER: frozenset(
        {
            Permission.TENDER_CREATE,
            Permission.TENDER_MANAGE,
            Permission.SUPPLIER_ASSIGN,
            Permission.SUPPLIER_VIEW,
            Permission.SUPPLIER_EVALUATE,
            Permission.VALIDATION_DECIDE,
            Permission.WORKFLOW_START,
            Permission.WORKFLOW_RESUME,
            Permission.ACTION_MANAGE,
        }
    ),
    EVARole.PROCUREMENT_USER: frozenset(
        {
            Permission.TENDER_CREATE,
            Permission.SUPPLIER_VIEW,
        }
    ),
    EVARole.REVIEWER: frozenset(
        {
            Permission.SUPPLIER_VIEW,
            Permission.VALIDATION_DECIDE,
        }
    ),
}


def permissions_for_roles(roles: tuple[EVARole, ...]) -> frozenset[str]:
    """Return string permissions granted to a role set."""

    granted: set[str] = set()
    for role in roles:
        granted.update(permission.value for permission in PERMISSIONS_BY_ROLE.get(role, frozenset()))
    return frozenset(granted)
