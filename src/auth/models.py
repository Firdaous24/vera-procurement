"""Authentication models."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum


class EVARole(str, Enum):
    """Workspace roles. A user may hold several."""

    BUYER = "buyer"
    VALIDATOR = "validator"
    ADMIN = "admin"


@dataclass(frozen=True)
class UserAccount:
    """Persisted workspace user, without any credential."""

    user_id: str
    email: str
    display_name: str
    roles: tuple[EVARole, ...]
    is_active: bool
    must_change_password: bool
    created_at: str
    updated_at: str
    last_login_at: str | None = None


@dataclass(frozen=True)
class AuthenticatedPrincipal:
    """Authenticated actor used for authorization and audit attribution."""

    user_id: str
    email: str | None = None
    username: str | None = None
    roles: tuple[EVARole, ...] = field(default_factory=tuple)
    permissions: frozenset[str] = field(default_factory=frozenset)
    must_change_password: bool = False

    @property
    def actor_id(self) -> str:
        """Return the safe authoritative actor identifier for persisted actions."""

        return self.email or self.username or self.user_id
