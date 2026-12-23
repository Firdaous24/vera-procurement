"""Password hashing and policy."""

from __future__ import annotations

import secrets

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError

MIN_PASSWORD_LENGTH = 12
MAX_PASSWORD_LENGTH = 128

_hasher = PasswordHasher()  # Argon2id
_DUMMY_HASH = _hasher.hash(secrets.token_urlsafe(16))


class PasswordPolicyError(ValueError):
    """Raised when a new password does not satisfy the policy."""


def hash_password(password: str) -> str:
    """Return an Argon2id hash."""

    return _hasher.hash(password)


def verify_password(password_hash: str | None, password: str) -> bool:
    """Verify a password, spending the same effort when no hash exists."""

    try:
        matches = _hasher.verify(password_hash or _DUMMY_HASH, password)
    except (VerificationError, InvalidHashError):
        return False
    return matches and password_hash is not None


def needs_rehash(password_hash: str) -> bool:
    """Return true when hashing parameters have been strengthened since."""

    return _hasher.check_needs_rehash(password_hash)


def generate_temporary_password() -> str:
    """Return a random password meant to be replaced at first sign-in."""

    return secrets.token_urlsafe(15)


def validate_new_password(password: str, *, email: str) -> None:
    """Enforce the password policy."""

    if not MIN_PASSWORD_LENGTH <= len(password) <= MAX_PASSWORD_LENGTH:
        raise PasswordPolicyError(
            f"Password must contain {MIN_PASSWORD_LENGTH} to {MAX_PASSWORD_LENGTH} characters."
        )
    if len(set(password)) < 5:
        raise PasswordPolicyError("Password is too repetitive.")
    if email.split("@")[0].lower() in password.lower() and len(email.split("@")[0]) >= 4:
        raise PasswordPolicyError("Password must not contain your email name.")
