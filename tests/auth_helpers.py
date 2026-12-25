"""Test identities for API tests that do not exercise real sign-in.

The override lives only in tests: the application ignores this header.
"""

from __future__ import annotations

from types import SimpleNamespace

from fastapi import FastAPI, HTTPException, Request

from src.api.dependencies import get_tender_action_management_service
from src.auth import (
    AuthenticatedPrincipal,
    EVARole,
    get_current_principal,
    permissions_for_roles,
)

HEADER = "X-Test-Principal"


def _principal(user_id: str, email: str, *roles: EVARole) -> AuthenticatedPrincipal:
    return AuthenticatedPrincipal(
        user_id=user_id,
        email=email,
        username=email.split("@")[0],
        roles=roles,
        permissions=permissions_for_roles(roles),
    )


PRINCIPALS = {
    "manager": _principal("manager-1", "procurement.manager@example.test", *EVARole),
    "manager-two": _principal("manager-2", "procurement.manager.two@example.test", *EVARole),
    "validator": _principal(
        "reviewer-1", "procurement.reviewer@example.test", EVARole.VALIDATOR
    ),
    "buyer": _principal("user-1", "procurement.user@example.test", EVARole.BUYER),
    "admin": _principal("admin-1", "admin@example.test", EVARole.ADMIN),
}


def install_test_auth(app: FastAPI) -> None:
    """Resolve the caller from a test header instead of a session cookie."""

    def principal(request: Request) -> AuthenticatedPrincipal:
        found = PRINCIPALS.get(request.headers.get(HEADER, ""))
        if found is None:
            raise HTTPException(status_code=401, detail="Authentication is required.")
        return found

    app.dependency_overrides[get_current_principal] = principal
    # Without this, a route that closes actions would open the default database.
    app.dependency_overrides.setdefault(
        get_tender_action_management_service,
        lambda: SimpleNamespace(sync_generated_actions=lambda **_options: []),
    )
