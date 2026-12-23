"""SQLite repository for users, sign-in identities, sessions, and account events."""

from __future__ import annotations

import sqlite3
import uuid
from collections.abc import Iterator
from contextlib import contextmanager

from src.auth.models import EVARole, UserAccount

from src.persistence.database import EVADatabase

LOCAL_PROVIDER = "local"


class DuplicateUserError(RuntimeError):
    """Raised when an email is already used by another account."""


class LastAdministratorError(RuntimeError):
    """Raised when a change would leave no active administrator."""


class SQLiteUserRepository:
    """Persist accounts. Raw passwords and session tokens are never stored."""

    def __init__(self, database: EVADatabase) -> None:
        self._database = database

    @contextmanager
    def _transaction(self) -> Iterator[sqlite3.Connection]:
        connection = self._database.connect()
        try:
            connection.execute("BEGIN IMMEDIATE")
            yield connection
            connection.commit()
        except BaseException:
            connection.rollback()
            raise
        finally:
            connection.close()

    def _one(self, sql: str, parameters: tuple = ()) -> sqlite3.Row | None:
        connection = self._database.connect()
        try:
            return connection.execute(sql, parameters).fetchone()
        finally:
            connection.close()

    # Users -----------------------------------------------------------------

    def create_user(self, user: UserAccount, password_hash: str) -> None:
        """Insert a user with a local email/password identity."""

        try:
            with self._transaction() as connection:
                connection.execute(
                    """
                    INSERT INTO users (
                        user_id, email, display_name, roles, is_active,
                        must_change_password, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        user.user_id,
                        user.email,
                        user.display_name,
                        _roles_to_text(user.roles),
                        int(user.is_active),
                        int(user.must_change_password),
                        user.created_at,
                        user.updated_at,
                    ),
                )
                _save_local_password(
                    connection, user.user_id, password_hash, user.created_at
                )
        except sqlite3.IntegrityError as exc:
            raise DuplicateUserError("An account already uses this email.") from exc

    def get_user(self, user_id: str) -> UserAccount | None:
        row = self._one("SELECT * FROM users WHERE user_id = ?", (user_id,))
        return _user(row) if row else None

    def get_user_by_email(self, email: str) -> UserAccount | None:
        row = self._one("SELECT * FROM users WHERE email = ?", (email,))
        return _user(row) if row else None

    def list_users(self) -> list[UserAccount]:
        connection = self._database.connect()
        try:
            rows = connection.execute("SELECT * FROM users ORDER BY email").fetchall()
        finally:
            connection.close()
        return [_user(row) for row in rows]

    def has_active_admin(self) -> bool:
        connection = self._database.connect()
        try:
            return _active_admins(connection) > 0
        finally:
            connection.close()

    def update_user(self, user: UserAccount) -> None:
        """Update profile, roles, and status; revoke sessions when access changes."""

        with self._transaction() as connection:
            before = connection.execute(
                "SELECT * FROM users WHERE user_id = ?", (user.user_id,)
            ).fetchone()
            connection.execute(
                """
                UPDATE users
                SET display_name = ?, roles = ?, is_active = ?, updated_at = ?
                WHERE user_id = ?
                """,
                (
                    user.display_name,
                    _roles_to_text(user.roles),
                    int(user.is_active),
                    user.updated_at,
                    user.user_id,
                ),
            )
            was_admin = bool(
                before["is_active"] and EVARole.ADMIN in _user(before).roles
            )
            if was_admin and _active_admins(connection) == 0:
                raise LastAdministratorError(
                    "At least one active administrator is required."
                )
            if before["roles"] != _roles_to_text(user.roles) or not user.is_active:
                connection.execute(
                    "DELETE FROM auth_sessions WHERE user_id = ?", (user.user_id,)
                )

    # Passwords ---------------------------------------------------------------

    def get_password_hash(self, user_id: str) -> str | None:
        row = self._one(
            "SELECT password_hash FROM user_identities WHERE user_id = ? AND provider = ?",
            (user_id, LOCAL_PROVIDER),
        )
        return row["password_hash"] if row else None

    def set_password(
        self, user_id: str, password_hash: str, *, must_change: bool, now: str
    ) -> None:
        """Replace the local password and revoke every session of the user."""

        with self._transaction() as connection:
            _save_local_password(connection, user_id, password_hash, now)
            connection.execute(
                "UPDATE users SET must_change_password = ?, updated_at = ? WHERE user_id = ?",
                (int(must_change), now, user_id),
            )
            connection.execute("DELETE FROM auth_sessions WHERE user_id = ?", (user_id,))

    def rehash_password(self, user_id: str, password_hash: str, now: str) -> None:
        """Store a stronger hash of the same password."""

        with self._transaction() as connection:
            _save_local_password(connection, user_id, password_hash, now)

    # Sessions ----------------------------------------------------------------

    def create_session(
        self, session_hash: str, user_id: str, *, now: str, expires_at: str
    ) -> None:
        with self._transaction() as connection:
            connection.execute("DELETE FROM auth_sessions WHERE expires_at <= ?", (now,))
            connection.execute(
                """
                INSERT INTO auth_sessions (
                    session_hash, user_id, created_at, last_seen_at, expires_at
                ) VALUES (?, ?, ?, ?, ?)
                """,
                (session_hash, user_id, now, now, expires_at),
            )
            connection.execute(
                "UPDATE users SET last_login_at = ? WHERE user_id = ?", (now, user_id)
            )

    def get_session(self, session_hash: str) -> tuple[UserAccount, str, str] | None:
        """Return the user, last activity, and expiry of a session."""

        row = self._one(
            """
            SELECT users.*, auth_sessions.last_seen_at, auth_sessions.expires_at
            FROM auth_sessions JOIN users ON users.user_id = auth_sessions.user_id
            WHERE auth_sessions.session_hash = ?
            """,
            (session_hash,),
        )
        return (_user(row), row["last_seen_at"], row["expires_at"]) if row else None

    def touch_session(self, session_hash: str, now: str) -> None:
        with self._transaction() as connection:
            connection.execute(
                "UPDATE auth_sessions SET last_seen_at = ? WHERE session_hash = ?",
                (now, session_hash),
            )

    def delete_session(self, session_hash: str) -> None:
        with self._transaction() as connection:
            connection.execute(
                "DELETE FROM auth_sessions WHERE session_hash = ?", (session_hash,)
            )

    # Events ------------------------------------------------------------------

    def save_event(
        self,
        event_type: str,
        *,
        now: str,
        email: str | None = None,
        user_id: str | None = None,
        actor_user_id: str | None = None,
        client_ip: str | None = None,
    ) -> None:
        """Append an account event."""

        with self._transaction() as connection:
            connection.execute(
                """
                INSERT INTO auth_events (
                    event_id, event_type, email, user_id, actor_user_id,
                    client_ip, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (str(uuid.uuid4()), event_type, email, user_id, actor_user_id, client_ip, now),
            )

    def count_recent_failures(
        self, *, since: str, email: str | None = None, client_ip: str | None = None
    ) -> int:
        """Count failed sign-ins, ignoring those before the last success for an email."""

        clauses = ["event_type = 'login_failed'", "created_at > ?"]
        parameters: list[str] = [since]
        if client_ip is not None:
            clauses.append("client_ip = ?")
            parameters.append(client_ip)
        if email is not None:
            clauses.append("email = ?")
            clauses.append(
                """created_at > COALESCE((
                    SELECT MAX(created_at) FROM auth_events
                    WHERE event_type IN ('login_succeeded', 'password_reset') AND email = ?
                ), '')"""
            )
            parameters += [email, email]
        row = self._one(
            f"SELECT COUNT(*) AS total FROM auth_events WHERE {' AND '.join(clauses)}",
            tuple(parameters),
        )
        return int(row["total"])


def _save_local_password(
    connection: sqlite3.Connection, user_id: str, password_hash: str, now: str
) -> None:
    connection.execute(
        """
        INSERT INTO user_identities (
            identity_id, user_id, provider, subject, password_hash, created_at, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(provider, subject) DO UPDATE SET
            password_hash = excluded.password_hash,
            updated_at = excluded.updated_at
        """,
        (str(uuid.uuid4()), user_id, LOCAL_PROVIDER, user_id, password_hash, now, now),
    )


def _active_admins(connection: sqlite3.Connection) -> int:
    rows = connection.execute("SELECT roles FROM users WHERE is_active = 1").fetchall()
    return sum(EVARole.ADMIN.value in row["roles"].split(",") for row in rows)


def _roles_to_text(roles: tuple[EVARole, ...]) -> str:
    return ",".join(role.value for role in EVARole if role in roles)


def _user(row: sqlite3.Row) -> UserAccount:
    return UserAccount(
        user_id=row["user_id"],
        email=row["email"],
        display_name=row["display_name"],
        roles=tuple(EVARole(role) for role in row["roles"].split(",") if role),
        is_active=bool(row["is_active"]),
        must_change_password=bool(row["must_change_password"]),
        created_at=row["created_at"],
        updated_at=row["updated_at"],
        last_login_at=row["last_login_at"],
    )
