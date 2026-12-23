"""FastAPI dependencies for authentication and authorization."""

from __future__ import annotations

import hmac
import os
from functools import lru_cache

from dotenv import load_dotenv
from fastapi import Depends, HTTPException, Request

from src.auth.accounts import AccountService, AuthenticationError, csrf_token
from src.auth.models import AuthenticatedPrincipal
from src.auth.permissions import Permission
from src.persistence.database import EVADatabase
from src.auth.repository import SQLiteUserRepository

SESSION_COOKIE = "workspace_session"
CSRF_HEADER = "X-CSRF-Token"
PASSWORD_CHANGE_REQUIRED = "password_change_required"
_SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}


@lru_cache(maxsize=1)
def get_account_service() -> AccountService:
    """Return the account service backed by the application database."""

    load_dotenv()
    return AccountService(SQLiteUserRepository(EVADatabase()))


def allowed_origins() -> list[str]:
    """Return browser origins allowed to call the API with credentials."""

    configured = os.getenv(
        "EVA_CORS_ORIGINS",
        "http://localhost:5173,http://127.0.0.1:5173",
    )
    return [origin.strip() for origin in configured.split(",") if origin.strip()]


def verify_request_origin(request: Request) -> None:
    """Reject state-changing browser requests sent by another site."""

    origin = request.headers.get("origin")
    if request.method in _SAFE_METHODS or origin is None:
        return
    own_origin = f"{request.url.scheme}://{request.headers.get('host', '')}"
    if origin != own_origin and origin not in allowed_origins():
        raise HTTPException(status_code=403, detail="Request origin is not allowed.")


def get_session_token(request: Request) -> str:
    """Return the session cookie, checking CSRF protection on state changes."""

    token = request.cookies.get(SESSION_COOKIE)
    if not token:
        raise HTTPException(status_code=401, detail="Authentication is required.")
    if request.method not in _SAFE_METHODS:
        verify_request_origin(request)
        provided = request.headers.get(CSRF_HEADER, "")
        if not hmac.compare_digest(provided.encode(), csrf_token(token).encode()):
            raise HTTPException(status_code=403, detail="Invalid or missing CSRF token.")
    return token


def get_session_principal(
    token: str = Depends(get_session_token),
    accounts: AccountService = Depends(get_account_service),
) -> AuthenticatedPrincipal:
    """Resolve the signed-in user, even while a password change is pending."""

    try:
        return accounts.resolve_session(token)
    except AuthenticationError as exc:
        raise HTTPException(status_code=401, detail=str(exc)) from exc


def get_current_principal(
    principal: AuthenticatedPrincipal = Depends(get_session_principal),
) -> AuthenticatedPrincipal:
    """Resolve the signed-in user; every protected route depends on this."""

    if principal.must_change_password:
        raise HTTPException(status_code=403, detail=PASSWORD_CHANGE_REQUIRED)
    return principal


def require_permission(*permissions: Permission):
    """Return a dependency requiring at least one of the given permissions."""

    def dependency(
        principal: AuthenticatedPrincipal = Depends(get_current_principal),
    ) -> AuthenticatedPrincipal:
        if not any(permission.value in principal.permissions for permission in permissions):
            raise HTTPException(status_code=403, detail="Insufficient permission.")
        return principal

    dependency.required_permissions = permissions
    return dependency
