"""FastAPI dependencies for EVA authentication and authorization."""

from __future__ import annotations

from functools import lru_cache
from typing import Annotated

from fastapi import Depends, Header, HTTPException

from src.auth.models import AuthenticatedPrincipal
from src.auth.permissions import Permission
from src.auth.service import AuthenticationError, AuthorizationError, EVAAuthService


@lru_cache(maxsize=1)
def get_auth_service() -> EVAAuthService:
    """Return the current authentication service."""

    return EVAAuthService.from_env()


def get_current_principal(
    x_eva_user_id: Annotated[str | None, Header()] = None,
    x_eva_user_email: Annotated[str | None, Header()] = None,
    x_eva_username: Annotated[str | None, Header()] = None,
    x_eva_roles: Annotated[str | None, Header()] = None,
    auth_service: EVAAuthService = Depends(get_auth_service),
) -> AuthenticatedPrincipal:
    """Resolve the authenticated principal from request headers."""

    try:
        return auth_service.principal_from_headers(
            {
                EVAAuthService.USER_ID_HEADER: x_eva_user_id or "",
                EVAAuthService.EMAIL_HEADER: x_eva_user_email or "",
                EVAAuthService.USERNAME_HEADER: x_eva_username or "",
                EVAAuthService.ROLES_HEADER: x_eva_roles or "",
            }
        )
    except AuthenticationError as exc:
        raise HTTPException(status_code=401, detail=str(exc)) from exc


def require_authenticated_principal(
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
) -> AuthenticatedPrincipal:
    """Require an authenticated EVA principal."""

    return principal


def require_permission(permission: Permission | str):
    """Return a FastAPI dependency requiring a permission."""

    permission_value = permission.value if isinstance(permission, Permission) else permission

    def dependency(
        principal: AuthenticatedPrincipal = Depends(get_current_principal),
        auth_service: EVAAuthService = Depends(get_auth_service),
    ) -> AuthenticatedPrincipal:
        try:
            return auth_service.require_permission(principal, permission_value)
        except AuthorizationError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc

    return dependency
