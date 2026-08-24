"""Authentication service for EVA's swappable identity boundary.

The development trusted-header parser is disabled by default and must be
explicitly enabled with EVA_DEV_HEADER_AUTH_ENABLED=true. Production deployments
should replace this boundary with an identity provider integration without
changing route authorization calls.
"""

from __future__ import annotations

import os

from src.auth.models import AuthenticatedPrincipal, EVARole
from src.auth.permissions import permissions_for_roles


class AuthenticationError(RuntimeError):
    """Raised when no authenticated principal can be established."""


class AuthorizationError(RuntimeError):
    """Raised when an authenticated principal lacks a required permission."""


class EVAAuthService:
    """Build authenticated principals from the configured identity mechanism."""

    USER_ID_HEADER = "x-eva-user-id"
    EMAIL_HEADER = "x-eva-user-email"
    USERNAME_HEADER = "x-eva-username"
    ROLES_HEADER = "x-eva-roles"

    def __init__(self, *, dev_header_auth_enabled: bool = False) -> None:
        self.dev_header_auth_enabled = dev_header_auth_enabled

    @classmethod
    def from_env(cls) -> "EVAAuthService":
        """Create an auth service from environment configuration."""

        return cls(dev_header_auth_enabled=_env_flag("EVA_DEV_HEADER_AUTH_ENABLED"))

    def principal_from_headers(self, headers: dict[str, str]) -> AuthenticatedPrincipal:
        """Return an authenticated principal from trusted development headers."""

        if not self.dev_header_auth_enabled:
            raise AuthenticationError(
                "Authentication is required. Development header authentication is disabled."
            )

        user_id = _clean(headers.get(self.USER_ID_HEADER))
        email = _clean(headers.get(self.EMAIL_HEADER))
        username = _clean(headers.get(self.USERNAME_HEADER))
        if not user_id:
            raise AuthenticationError("Authentication is required.")
        roles = _parse_roles(headers.get(self.ROLES_HEADER))
        if not roles:
            raise AuthenticationError("At least one valid EVA role is required.")
        return AuthenticatedPrincipal(
            user_id=user_id,
            email=email,
            username=username,
            roles=roles,
            permissions=permissions_for_roles(roles),
        )

    def require_permission(
        self,
        principal: AuthenticatedPrincipal,
        permission: str,
    ) -> AuthenticatedPrincipal:
        """Authorize a principal for one permission."""

        if permission not in principal.permissions:
            raise AuthorizationError("Insufficient permission.")
        return principal


def _parse_roles(value: str | None) -> tuple[EVARole, ...]:
    roles: list[EVARole] = []
    seen: set[EVARole] = set()
    for item in (value or "").split(","):
        candidate = item.strip().lower()
        if not candidate:
            continue
        try:
            role = EVARole(candidate)
        except ValueError:
            continue
        if role not in seen:
            roles.append(role)
            seen.add(role)
    return tuple(roles)


def _clean(value: str | None) -> str | None:
    if value is None:
        return None
    cleaned = value.strip()
    return cleaned or None


def _env_flag(name: str) -> bool:
    return (os.getenv(name) or "").strip().lower() in {"1", "true", "yes", "on"}
