"""Authentication and authorization helpers for EVA."""

from src.auth.dependencies import (
    get_current_principal,
    require_authenticated_principal,
    require_permission,
)
from src.auth.models import AuthenticatedPrincipal, EVARole
from src.auth.permissions import (
    PERMISSIONS_BY_ROLE,
    Permission,
    permissions_for_roles,
)
from src.auth.service import EVAAuthService

__all__ = [
    "AuthenticatedPrincipal",
    "EVARole",
    "EVAAuthService",
    "PERMISSIONS_BY_ROLE",
    "Permission",
    "get_current_principal",
    "permissions_for_roles",
    "require_authenticated_principal",
    "require_permission",
]
