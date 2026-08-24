"""Authentication models for EVA's swappable identity boundary."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum


class EVARole(str, Enum):
    """Small EVA role model used by the API authorization layer."""

    ADMIN = "admin"
    PROCUREMENT_MANAGER = "procurement_manager"
    PROCUREMENT_USER = "procurement_user"
    REVIEWER = "reviewer"


@dataclass(frozen=True)
class AuthenticatedPrincipal:
    """Authenticated actor used for authorization and audit attribution."""

    user_id: str
    email: str | None = None
    username: str | None = None
    roles: tuple[EVARole, ...] = field(default_factory=tuple)
    permissions: frozenset[str] = field(default_factory=frozenset)

    @property
    def actor_id(self) -> str:
        """Return the safe authoritative actor identifier for persisted actions."""

        return self.email or self.username or self.user_id
