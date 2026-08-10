"""SQLite repositories for Gmail OAuth state and token persistence."""

from __future__ import annotations

import json
from typing import Any

from src.integrations.gmail import GmailOAuthToken, GoogleOAuthState
from src.persistence.database import EVADatabase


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
    """Persist Gmail OAuth refresh tokens.

    Tokens are not logged or exposed by API responses. Production deployments
    should replace this repository with an encrypted vault-backed storage layer.
    """

    def __init__(self, database: EVADatabase) -> None:
        self.database = database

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
                    token.refresh_token,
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
        return _row_to_token(row)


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


def _row_to_token(row: Any) -> GmailOAuthToken | None:
    if row is None:
        return None
    metadata = json.loads(row["metadata_json"]) if row["metadata_json"] else {}
    return GmailOAuthToken(
        token_id=row["token_id"],
        refresh_token=row["refresh_token"],
        scope=row["scope"],
        token_type=row["token_type"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
        metadata=metadata,
    )
