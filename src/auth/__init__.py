"""Authentication and authorization."""

from src.auth.accounts import AccountService
from src.auth.dependencies import get_current_principal, require_permission
from src.auth.models import AuthenticatedPrincipal, EVARole, UserAccount
from src.auth.permissions import PERMISSIONS_BY_ROLE, Permission, permissions_for_roles

__all__ = [
    "AccountService",
    "AuthenticatedPrincipal",
    "EVARole",
    "PERMISSIONS_BY_ROLE",
    "Permission",
    "UserAccount",
    "get_current_principal",
    "permissions_for_roles",
    "require_permission",
]
