"""Internal accounts: sign-in, server-side sessions, and administration.

External providers (Google, Microsoft) can be added later as extra rows in
``user_identities``; roles, sessions, and authorization do not depend on how the
user signed in.
"""

from __future__ import annotations

import hashlib
import hmac
import re
import secrets
import uuid
from collections.abc import Callable, Iterable
from dataclasses import replace
from datetime import UTC, datetime, timedelta

from src.auth.models import AuthenticatedPrincipal, EVARole, UserAccount
from src.auth.passwords import (
    MAX_PASSWORD_LENGTH,
    PasswordPolicyError,
    generate_temporary_password,
    hash_password,
    needs_rehash,
    validate_new_password,
    verify_password,
)
from src.auth.permissions import permissions_for_roles
from src.auth.repository import SQLiteUserRepository

SESSION_MAX_AGE = timedelta(hours=12)
SESSION_IDLE_TIMEOUT = timedelta(hours=2)
_ACTIVITY_RESOLUTION = timedelta(minutes=1)

FAILURE_WINDOW = timedelta(minutes=15)
MAX_FAILURES_PER_EMAIL_AND_IP = 5
MAX_FAILURES_PER_EMAIL = 20
MAX_FAILURES_PER_IP = 50

_EMAIL = re.compile(r"[^@\s,;<>\"]+@[^@\s,;<>\"]+\.[^@\s,;<>\"]+")


class AuthenticationError(RuntimeError):
    """Raised when the caller cannot be authenticated."""


class TooManyAttemptsError(AuthenticationError):
    """Raised when sign-in is temporarily blocked."""


class AccountNotFoundError(KeyError):
    """Raised when an account does not exist."""


class AccountValidationError(ValueError):
    """Raised when account data is invalid."""


class AccountService:
    """Own the account rules; storage is delegated to the repository."""

    def __init__(
        self,
        repository: SQLiteUserRepository,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._repository = repository
        self._clock = clock

    # Sign-in -----------------------------------------------------------------

    def login(
        self, email: str, password: str, *, client_ip: str
    ) -> tuple[str, AuthenticatedPrincipal]:
        """Check credentials and open a session. Return its token and the principal."""

        email = email.strip().lower()
        self._refuse_if_throttled(email, client_ip)
        user = self._repository.get_user_by_email(email)
        password_hash = self._repository.get_password_hash(user.user_id) if user else None
        valid = len(password) <= MAX_PASSWORD_LENGTH and verify_password(
            password_hash, password
        )
        if not valid or user is None or not user.is_active:
            self._event("login_failed", email=email, client_ip=client_ip)
            raise AuthenticationError("Incorrect email or password.")
        if password_hash and needs_rehash(password_hash):
            self._repository.rehash_password(
                user.user_id, hash_password(password), self._now()
            )
        self._event("login_succeeded", user=user, client_ip=client_ip)
        return self._open_session(user), _principal(user)

    def resolve_session(self, token: str) -> AuthenticatedPrincipal:
        """Return the principal of a live session."""

        session_hash = _hash_token(token)
        found = self._repository.get_session(session_hash)
        if found is None:
            raise AuthenticationError("Authentication is required.")
        user, last_seen_at, expires_at = found
        now = self._clock()
        last_seen = datetime.fromisoformat(last_seen_at)
        if (
            not user.is_active
            or now >= datetime.fromisoformat(expires_at)
            or now >= last_seen + SESSION_IDLE_TIMEOUT
        ):
            self._repository.delete_session(session_hash)
            raise AuthenticationError("Your session has expired.")
        if now >= last_seen + _ACTIVITY_RESOLUTION:
            self._repository.touch_session(session_hash, _iso(now))
        return _principal(user)

    def logout(self, token: str) -> None:
        """Revoke a session."""

        self._repository.delete_session(_hash_token(token))

    def change_password(
        self, user_id: str, current_password: str, new_password: str, *, client_ip: str
    ) -> tuple[str, AuthenticatedPrincipal]:
        """Replace the caller's password, revoke all sessions, and open a new one."""

        user = self.get_user(user_id)
        self._refuse_if_throttled(user.email, client_ip)
        current_hash = self._repository.get_password_hash(user_id)
        if len(current_password) > MAX_PASSWORD_LENGTH or not verify_password(
            current_hash, current_password
        ):
            self._event("login_failed", user=user, client_ip=client_ip)
            raise AccountValidationError("Current password is incorrect.")
        if hmac.compare_digest(current_password.encode(), new_password.encode()):
            raise AccountValidationError("Choose a password different from the current one.")
        try:
            validate_new_password(new_password, email=user.email)
        except PasswordPolicyError as exc:
            raise AccountValidationError(str(exc)) from exc
        self._repository.set_password(
            user_id, hash_password(new_password), must_change=False, now=self._now()
        )
        self._event("password_changed", user=user, actor_user_id=user_id)
        user = self.get_user(user_id)
        return self._open_session(user), _principal(user)

    # Administration ------------------------------------------------------------

    def list_users(self) -> list[UserAccount]:
        return self._repository.list_users()

    def has_active_admin(self) -> bool:
        return self._repository.has_active_admin()

    def get_user(self, user_id: str) -> UserAccount:
        user = self._repository.get_user(user_id)
        if user is None:
            raise AccountNotFoundError(user_id)
        return user

    def get_user_by_email(self, email: str) -> UserAccount:
        user = self._repository.get_user_by_email(email.strip().lower())
        if user is None:
            raise AccountNotFoundError(email)
        return user

    def create_user(
        self,
        *,
        email: str,
        display_name: str,
        roles: Iterable[str],
        actor_user_id: str | None,
    ) -> tuple[UserAccount, str]:
        """Create an account. Return it with its one-time temporary password."""

        email = email.strip().lower()
        if len(email) > 254 or not _EMAIL.fullmatch(email):
            raise AccountValidationError("Enter a valid email address.")
        now = self._now()
        user = UserAccount(
            user_id=str(uuid.uuid4()),
            email=email,
            display_name=_display_name(display_name),
            roles=_roles(roles),
            is_active=True,
            must_change_password=True,
            created_at=now,
            updated_at=now,
        )
        temporary_password = generate_temporary_password()
        self._repository.create_user(user, hash_password(temporary_password))
        self._event("user_created", user=user, actor_user_id=actor_user_id)
        return user, temporary_password

    def update_user(
        self,
        user_id: str,
        *,
        actor_user_id: str,
        display_name: str | None = None,
        roles: Iterable[str] | None = None,
        is_active: bool | None = None,
    ) -> UserAccount:
        """Update an account. Access changes revoke its sessions."""

        user = self.get_user(user_id)
        if user_id == actor_user_id and is_active is False:
            raise AccountValidationError("You cannot deactivate your own account.")
        updated = replace(
            user,
            display_name=user.display_name if display_name is None else _display_name(display_name),
            roles=user.roles if roles is None else _roles(roles),
            is_active=user.is_active if is_active is None else is_active,
            updated_at=self._now(),
        )
        self._repository.update_user(updated)
        self._event("user_updated", user=updated, actor_user_id=actor_user_id)
        return updated

    def reset_password(self, user_id: str, *, actor_user_id: str | None) -> str:
        """Set a one-time temporary password and revoke the user's sessions."""

        user = self.get_user(user_id)
        temporary_password = generate_temporary_password()
        self._repository.set_password(
            user_id, hash_password(temporary_password), must_change=True, now=self._now()
        )
        self._event("password_reset", user=user, actor_user_id=actor_user_id)
        return temporary_password

    # Internals -----------------------------------------------------------------

    def _open_session(self, user: UserAccount) -> str:
        token = secrets.token_urlsafe(32)
        now = self._clock()
        self._repository.create_session(
            _hash_token(token),
            user.user_id,
            now=_iso(now),
            expires_at=_iso(now + SESSION_MAX_AGE),
        )
        return token

    def _refuse_if_throttled(self, email: str, client_ip: str) -> None:
        since = _iso(self._clock() - FAILURE_WINDOW)
        count = self._repository.count_recent_failures
        if (
            count(since=since, email=email, client_ip=client_ip) >= MAX_FAILURES_PER_EMAIL_AND_IP
            or count(since=since, email=email) >= MAX_FAILURES_PER_EMAIL
            or count(since=since, client_ip=client_ip) >= MAX_FAILURES_PER_IP
        ):
            raise TooManyAttemptsError("Too many attempts. Try again in 15 minutes.")

    def _event(
        self,
        event_type: str,
        *,
        user: UserAccount | None = None,
        email: str | None = None,
        actor_user_id: str | None = None,
        client_ip: str | None = None,
    ) -> None:
        self._repository.save_event(
            event_type,
            now=self._now(),
            email=user.email if user else (email or "")[:254],
            user_id=user.user_id if user else None,
            actor_user_id=actor_user_id,
            client_ip=client_ip,
        )

    def _now(self) -> str:
        return _iso(self._clock())


def csrf_token(session_token: str) -> str:
    """Derive the CSRF token bound to a session."""

    return hashlib.sha256(f"csrf:{session_token}".encode()).hexdigest()


def _hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _iso(value: datetime) -> str:
    return value.isoformat(timespec="microseconds")


def _principal(user: UserAccount) -> AuthenticatedPrincipal:
    return AuthenticatedPrincipal(
        user_id=user.user_id,
        email=user.email,
        username=user.display_name,
        roles=user.roles,
        permissions=permissions_for_roles(user.roles),
        must_change_password=user.must_change_password,
    )


def _display_name(value: str) -> str:
    name = " ".join(value.split())
    if not 1 <= len(name) <= 100:
        raise AccountValidationError("Name must contain 1 to 100 characters.")
    return name


def _roles(values: Iterable[str]) -> tuple[EVARole, ...]:
    try:
        requested = {EVARole(value) for value in values}
    except ValueError as exc:
        raise AccountValidationError("Unknown role.") from exc
    if not requested:
        raise AccountValidationError("Select at least one role.")
    return tuple(role for role in EVARole if role in requested)
