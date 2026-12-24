"""SQLite repositories for Gmail OAuth state and token persistence."""

from __future__ import annotations

import json
import logging
from typing import Any

from src.integrations.gmail import GmailOAuthToken, GoogleOAuthState
from src.persistence.database import EVADatabase
from src.persistence.secret_box import PREFIX, SecretBox, UnreadableSecretError

logger = logging.getLogger(__name__)


class SQLiteGmailOAuthStateRepository:
    """Persist hashed Gmail OAuth state challenges."""

    def __init__(self, database: EVADatabase) -> None:
        self.database = database

    def save_state(self, state: GoogleOAuthState) -> GoogleOAuthState:
        with self.database.connect() as connection:
            connection.execute(
                """
                INSERT INTO gmail_oauth_states (
                    state_id,
                    state_hash,
                    created_at,
                    expires_at,
                    used_at
                )
                VALUES (?, ?, ?, ?, ?)
                """,
                (
                    state.state_id,
                    state.state_hash,
                    state.created_at,
                    state.expires_at,
                    state.used_at,
                ),
            )
        return state

    def get_state_by_hash(self, state_hash: str) -> GoogleOAuthState | None:
        with self.database.connect() as connection:
            row = connection.execute(
                """
                SELECT * FROM gmail_oauth_states
                WHERE state_hash = ?
                """,
                (state_hash,),
            ).fetchone()
        return _row_to_state(row)

    def mark_state_used(self, state_hash: str, used_at: str) -> GoogleOAuthState:
        with self.database.connect() as connection:
            connection.execute(
                """
                UPDATE gmail_oauth_states
                SET used_at = ?
                WHERE state_hash = ?
                """,
                (used_at, state_hash),
            )
        state = self.get_state_by_hash(state_hash)
        if state is None:
            raise KeyError(f"Gmail OAuth state not found: {state_hash}")
        return state


class SQLiteGmailOAuthTokenRepository:
    """Persist Gmail OAuth refresh tokens, encrypted.

    Tokens are never logged or exposed by API responses.
    """

    def __init__(self, database: EVADatabase) -> None:
        self.database = database
        self._box = SecretBox(database.database_path)

    def save_token(self, token: GmailOAuthToken) -> GmailOAuthToken:
        with self.database.connect() as connection:
            connection.execute(
                """
                INSERT INTO gmail_oauth_tokens (
                    token_id,
                    refresh_token,
                    scope,
                    token_type,
                    created_at,
                    updated_at,
                    metadata_json
                )
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    token.token_id,
                    self._box.seal(token.refresh_token),
                    token.scope,
                    token.token_type,
                    token.created_at,
                    token.updated_at,
                    json.dumps(token.metadata, sort_keys=True),
                ),
            )
        return token

    def get_latest_token(self) -> GmailOAuthToken | None:
        with self.database.connect() as connection:
            row = connection.execute(
                """
                SELECT * FROM gmail_oauth_tokens
                ORDER BY created_at DESC, token_id DESC
                LIMIT 1
                """
            ).fetchone()
        if row is None:
            return None
        try:
            return _row_to_token(row, self._box.open(row["refresh_token"]))
        except UnreadableSecretError:
            # Same outcome as a mailbox never connected: the administrator connects it again.
            logger.error("The stored Gmail authorization cannot be read: connect Gmail again.")
            return None

    def encrypt_stored_tokens(self) -> int:
        """Encrypt the tokens written by older versions. Return how many changed."""

        connection = self.database.connect()
        try:
            # Overwrite the old text on disk instead of only marking it as free.
            connection.execute("PRAGMA secure_delete = ON")
            connection.execute("BEGIN IMMEDIATE")
            rows = connection.execute(
                "SELECT token_id, refresh_token FROM gmail_oauth_tokens"
                " WHERE refresh_token NOT LIKE ?",
                (f"{PREFIX}%",),
            ).fetchall()
            for row in rows:
                sealed = self._box.seal(row["refresh_token"])
                if self._box.open(sealed) != row["refresh_token"]:
                    raise UnreadableSecretError("The encrypted token could not be read back.")
                connection.execute(
                    "UPDATE gmail_oauth_tokens SET refresh_token = ? WHERE token_id = ?",
                    (sealed, row["token_id"]),
                )
            connection.commit()
            if rows:
                connection.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            return len(rows)
        finally:
            connection.close()


def gmail_oauth_state_to_dict(state: GoogleOAuthState) -> dict[str, Any]:
    """Serialize state metadata without exposing the original state value."""

    return {
        "state_id": state.state_id,
        "state_hash": state.state_hash,
        "created_at": state.created_at,
        "expires_at": state.expires_at,
        "used_at": state.used_at,
    }


def gmail_oauth_token_to_safe_dict(token: GmailOAuthToken) -> dict[str, Any]:
    """Serialize Gmail token metadata without exposing the refresh token."""

    return {
        "token_id": token.token_id,
        "scope": token.scope,
        "token_type": token.token_type,
        "created_at": token.created_at,
        "updated_at": token.updated_at,
        "metadata": dict(token.metadata),
        "refresh_token_stored": True,
    }


def _row_to_state(row: Any) -> GoogleOAuthState | None:
    if row is None:
        return None
    return GoogleOAuthState(
        state_id=row["state_id"],
        state_hash=row["state_hash"],
        created_at=row["created_at"],
        expires_at=row["expires_at"],
        used_at=row["used_at"],
    )


def _row_to_token(row: Any, refresh_token: str) -> GmailOAuthToken:
    metadata = json.loads(row["metadata_json"]) if row["metadata_json"] else {}
    return GmailOAuthToken(
        token_id=row["token_id"],
        refresh_token=refresh_token,
        scope=row["scope"],
        token_type=row["token_type"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
        metadata=metadata,
    )
