"""Sign-in, session, and account administration routes."""

from __future__ import annotations

import os
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field

from src.auth.accounts import (
    SESSION_MAX_AGE,
    AccountNotFoundError,
    AccountService,
    AccountValidationError,
    AuthenticationError,
    TooManyAttemptsError,
    csrf_token,
)
from src.auth.dependencies import (
    SESSION_COOKIE,
    get_account_service,
    get_session_principal,
    get_session_token,
    require_permission,
    verify_request_origin,
)
from src.auth.models import AuthenticatedPrincipal, UserAccount
from src.auth.permissions import Permission
from src.auth.repository import DuplicateUserError, LastAdministratorError

from .dependencies import ALIGN_ACTIONS
from .schemas import EVAAPIResponse


def _no_store(response: Response) -> None:
    response.headers["Cache-Control"] = "no-store"


public_auth_router = APIRouter(prefix="/auth", dependencies=[Depends(_no_store)])
auth_router = APIRouter(
    prefix="/auth",
    dependencies=[Depends(_no_store), Depends(get_session_principal)],
)
_admin = require_permission(Permission.ADMIN_ACCESS)


class LoginPayload(BaseModel):
    email: str = Field(max_length=254)
    password: str = Field(max_length=1024)


class PasswordChangePayload(BaseModel):
    current_password: str = Field(max_length=1024)
    new_password: str = Field(max_length=1024)


class UserCreatePayload(BaseModel):
    email: str = Field(max_length=254)
    display_name: str = Field(max_length=200)
    roles: list[str] = Field(max_length=10)


class UserUpdatePayload(BaseModel):
    display_name: str | None = Field(default=None, max_length=200)
    roles: list[str] | None = Field(default=None, max_length=10)
    is_active: bool | None = None


@public_auth_router.post("/login", response_model=EVAAPIResponse)
def login(
    payload: LoginPayload,
    request: Request,
    response: Response,
    _origin: None = Depends(verify_request_origin),
    accounts: AccountService = Depends(get_account_service),
) -> EVAAPIResponse:
    """Open a session with an email and password."""

    try:
        token, principal = accounts.login(
            payload.email, payload.password, client_ip=_client_ip(request)
        )
    except TooManyAttemptsError as exc:
        raise HTTPException(status_code=429, detail=str(exc)) from exc
    except AuthenticationError as exc:
        raise HTTPException(status_code=401, detail=str(exc)) from exc
    _set_session_cookie(request, response, token)
    return _session_response(principal, token)


@auth_router.get("/me", response_model=EVAAPIResponse)
def current_session(
    principal: AuthenticatedPrincipal = Depends(get_session_principal),
    token: str = Depends(get_session_token),
) -> EVAAPIResponse:
    """Return the signed-in user and the CSRF token of the session."""

    return _session_response(principal, token)


@auth_router.post("/logout", response_model=EVAAPIResponse)
def logout(
    response: Response,
    token: str = Depends(get_session_token),
    accounts: AccountService = Depends(get_account_service),
) -> EVAAPIResponse:
    """Revoke the current session."""

    accounts.logout(token)
    response.delete_cookie(SESSION_COOKIE, path="/", httponly=True, samesite="lax")
    return EVAAPIResponse(status="ok", data={})


@auth_router.post("/password", response_model=EVAAPIResponse)
def change_password(
    payload: PasswordChangePayload,
    request: Request,
    response: Response,
    principal: AuthenticatedPrincipal = Depends(get_session_principal),
    accounts: AccountService = Depends(get_account_service),
) -> EVAAPIResponse:
    """Change the caller's own password and sign out their other sessions."""

    try:
        token, updated = accounts.change_password(
            principal.user_id,
            payload.current_password,
            payload.new_password,
            client_ip=_client_ip(request),
        )
    except TooManyAttemptsError as exc:
        raise HTTPException(status_code=429, detail=str(exc)) from exc
    except AccountValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    _set_session_cookie(request, response, token)
    return _session_response(updated, token)


@auth_router.get("/users", response_model=EVAAPIResponse)
def list_users(
    _principal: AuthenticatedPrincipal = Depends(_admin),
    accounts: AccountService = Depends(get_account_service),
) -> EVAAPIResponse:
    """List accounts."""

    return EVAAPIResponse(
        status="ok", data={"users": [_user_to_dict(user) for user in accounts.list_users()]}
    )


# An account opened or closed changes who can be given the waiting actions.
@auth_router.post(
    "/users", response_model=EVAAPIResponse, dependencies=[ALIGN_ACTIONS]
)
def create_user(
    payload: UserCreatePayload,
    principal: AuthenticatedPrincipal = Depends(_admin),
    accounts: AccountService = Depends(get_account_service),
) -> EVAAPIResponse:
    """Create an account and return its temporary password once."""

    try:
        user, password = accounts.create_user(
            email=payload.email,
            display_name=payload.display_name,
            roles=payload.roles,
            actor_user_id=principal.user_id,
        )
    except AccountValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except DuplicateUserError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return EVAAPIResponse(
        status="ok", data={"user": _user_to_dict(user), "temporary_password": password}
    )


@auth_router.post(
    "/users/{user_id}",
    response_model=EVAAPIResponse,
    dependencies=[ALIGN_ACTIONS],
)
def update_user(
    user_id: str,
    payload: UserUpdatePayload,
    principal: AuthenticatedPrincipal = Depends(_admin),
    accounts: AccountService = Depends(get_account_service),
) -> EVAAPIResponse:
    """Update an account's name, roles, or status."""

    try:
        user = accounts.update_user(
            user_id,
            actor_user_id=principal.user_id,
            display_name=payload.display_name,
            roles=payload.roles,
            is_active=payload.is_active,
        )
    except AccountNotFoundError as exc:
        raise HTTPException(status_code=404, detail="Account not found.") from exc
    except AccountValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except LastAdministratorError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return EVAAPIResponse(status="ok", data={"user": _user_to_dict(user)})


@auth_router.post("/users/{user_id}/reset-password", response_model=EVAAPIResponse)
def reset_password(
    user_id: str,
    principal: AuthenticatedPrincipal = Depends(_admin),
    accounts: AccountService = Depends(get_account_service),
) -> EVAAPIResponse:
    """Replace a forgotten password with a temporary one, returned once."""

    if user_id == principal.user_id:
        raise HTTPException(
            status_code=400, detail="Use the change password form for your own account."
        )
    try:
        password = accounts.reset_password(user_id, actor_user_id=principal.user_id)
    except AccountNotFoundError as exc:
        raise HTTPException(status_code=404, detail="Account not found.") from exc
    return EVAAPIResponse(status="ok", data={"temporary_password": password})


def _set_session_cookie(request: Request, response: Response, token: str) -> None:
    forced = os.getenv("EVA_SESSION_COOKIE_SECURE", "").strip().lower()
    response.set_cookie(
        SESSION_COOKIE,
        token,
        max_age=int(SESSION_MAX_AGE.total_seconds()),
        path="/",
        httponly=True,
        samesite="lax",
        secure=request.url.scheme == "https" or forced in {"1", "true", "yes", "on"},
    )


def _client_ip(request: Request) -> str:
    return request.client.host if request.client else "unknown"


def _session_response(principal: AuthenticatedPrincipal, token: str) -> EVAAPIResponse:
    data: dict[str, Any] = {
        "user": {
            "user_id": principal.user_id,
            "email": principal.email,
            "display_name": principal.username,
            "roles": [role.value for role in principal.roles],
            "permissions": sorted(principal.permissions),
            "must_change_password": principal.must_change_password,
        },
        "csrf_token": csrf_token(token),
    }
    return EVAAPIResponse(status="ok", data=data)


def _user_to_dict(user: UserAccount) -> dict[str, Any]:
    return {
        "user_id": user.user_id,
        "email": user.email,
        "display_name": user.display_name,
        "roles": [role.value for role in user.roles],
        "is_active": user.is_active,
        "must_change_password": user.must_change_password,
        "created_at": user.created_at,
        "last_login_at": user.last_login_at,
    }
