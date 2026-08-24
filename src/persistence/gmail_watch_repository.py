"""SQLite repository for Gmail watch state and Pub/Sub notifications."""

from __future__ import annotations

import json
from dataclasses import replace
from datetime import UTC, datetime
from typing import Any

from src.integrations.gmail import (
    GmailPubSubNotification,
    GmailWatchState,
    gmail_pubsub_notification_to_dict,
    gmail_watch_state_to_dict,
)
from src.persistence.database import EVADatabase


class SQLiteGmailWatchRepository:
    """Persist Gmail watch cursors and Pub/Sub notification state."""

    def __init__(self, database: EVADatabase) -> None:
        self.database = database

    def save_watch_state(self, state: GmailWatchState) -> GmailWatchState:
        """Insert or update one account-scoped watch state."""

        now = datetime.now(UTC).isoformat()
        with self.database.connect() as connection:
            existing = connection.execute(
                """
                SELECT created_at
                FROM gmail_watch_states
                WHERE account_identity = ?
                """,
                (state.account_identity,),
            ).fetchone()
            canonical = replace(
                state,
                created_at=existing["created_at"] if existing else state.created_at,
                updated_at=now,
            )
            connection.execute(
                """
                INSERT INTO gmail_watch_states (
                    account_identity,
                    email_address,
                    topic_name,
                    label_ids_json,
                    history_id,
                    expiration,
                    active,
                    created_at,
                    updated_at,
                    state_json
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(account_identity) DO UPDATE SET
                    email_address = excluded.email_address,
                    topic_name = excluded.topic_name,
                    label_ids_json = excluded.label_ids_json,
                    history_id = excluded.history_id,
                    expiration = excluded.expiration,
                    active = excluded.active,
                    updated_at = excluded.updated_at,
                    state_json = excluded.state_json
                """,
                (
                    canonical.account_identity,
                    canonical.email_address,
                    canonical.topic_name,
                    json.dumps(canonical.label_ids, sort_keys=True),
                    canonical.history_id,
                    canonical.expiration,
                    int(canonical.active),
                    canonical.created_at,
                    canonical.updated_at,
                    json.dumps(gmail_watch_state_to_dict(canonical), sort_keys=True),
                ),
            )
        persisted = self.get_watch_state(state.account_identity)
        if persisted is None:
            raise RuntimeError("Persisted Gmail watch state could not be reloaded.")
        return persisted

    def get_watch_state(self, account_identity: str) -> GmailWatchState | None:
        """Return one watch state by account identity."""

        with self.database.connect() as connection:
            row = connection.execute(
                """
                SELECT state_json
                FROM gmail_watch_states
                WHERE account_identity = ?
                """,
                (account_identity,),
            ).fetchone()
        return _row_to_watch_state(row)

    def list_watch_states(self) -> list[GmailWatchState]:
        """Return all watch states ordered by account identity."""

        with self.database.connect() as connection:
            rows = connection.execute(
                """
                SELECT state_json
                FROM gmail_watch_states
                ORDER BY account_identity ASC
                """
            ).fetchall()
        return [state for state in (_row_to_watch_state(row) for row in rows) if state is not None]

    def save_notification(self, notification: GmailPubSubNotification) -> GmailPubSubNotification:
        """Insert one notification, preserving an existing duplicate record."""

        with self.database.connect() as connection:
            connection.execute(
                """
                INSERT OR IGNORE INTO gmail_pubsub_notifications (
                    notification_id,
                    dedupe_key,
                    account_identity,
                    email_address,
                    pubsub_message_id,
                    publish_time,
                    subscription,
                    history_id,
                    status,
                    processing_run_id,
                    safe_error,
                    attempt_count,
                    last_attempt_at,
                    next_retry_at,
                    received_at,
                    updated_at,
                    payload_json,
                    notification_json
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                _notification_params(notification),
            )
        persisted = self.get_notification_by_dedupe_key(notification.dedupe_key)
        if persisted is None:
            raise RuntimeError("Persisted Gmail Pub/Sub notification could not be reloaded.")
        return persisted

    def update_notification(self, notification: GmailPubSubNotification) -> GmailPubSubNotification:
        """Update mutable processing fields for one notification."""

        canonical = replace(notification, updated_at=datetime.now(UTC).isoformat())
        with self.database.connect() as connection:
            connection.execute(
                """
                UPDATE gmail_pubsub_notifications
                SET status = ?,
                    processing_run_id = ?,
                    safe_error = ?,
                    attempt_count = ?,
                    last_attempt_at = ?,
                    next_retry_at = ?,
                    updated_at = ?,
                    payload_json = ?,
                    notification_json = ?
                WHERE notification_id = ?
                """,
                (
                    canonical.status,
                    canonical.processing_run_id,
                    canonical.safe_error,
                    canonical.attempt_count,
                    canonical.last_attempt_at,
                    canonical.next_retry_at,
                    canonical.updated_at,
                    json.dumps(canonical.payload, sort_keys=True),
                    json.dumps(gmail_pubsub_notification_to_dict(canonical), sort_keys=True),
                    canonical.notification_id,
                ),
            )
        persisted = self.get_notification(notification.notification_id)
        if persisted is None:
            raise RuntimeError("Updated Gmail Pub/Sub notification could not be reloaded.")
        return persisted

    def get_notification(self, notification_id: str) -> GmailPubSubNotification | None:
        """Return one notification by ID."""

        with self.database.connect() as connection:
            row = connection.execute(
                """
                SELECT *
                FROM gmail_pubsub_notifications
                WHERE notification_id = ?
                """,
                (notification_id,),
            ).fetchone()
        return _row_to_notification(row)

    def get_notification_by_dedupe_key(self, dedupe_key: str) -> GmailPubSubNotification | None:
        """Return one notification by dedupe key."""

        with self.database.connect() as connection:
            row = connection.execute(
                """
                SELECT *
                FROM gmail_pubsub_notifications
                WHERE dedupe_key = ?
                """,
                (dedupe_key,),
            ).fetchone()
        return _row_to_notification(row)

    def count_notifications(self, *, status: str | None = None) -> int:
        """Count notifications, optionally by status."""

        where = "WHERE status = ?" if status else ""
        params: tuple[Any, ...] = (status,) if status else ()
        with self.database.connect() as connection:
            row = connection.execute(
                f"SELECT COUNT(*) AS count FROM gmail_pubsub_notifications {where}",
                params,
            ).fetchone()
        return int(row["count"])

    def count_notifications_by_status(self) -> dict[str, int]:
        """Return notification counts grouped by processing status."""

        with self.database.connect() as connection:
            rows = connection.execute(
                """
                SELECT status, COUNT(*) AS count
                FROM gmail_pubsub_notifications
                GROUP BY status
                ORDER BY status ASC
                """
            ).fetchall()
        return {str(row["status"]): int(row["count"]) for row in rows}

    def get_last_notification_by_status(self, status: str) -> GmailPubSubNotification | None:
        """Return the latest notification for a status."""

        with self.database.connect() as connection:
            row = connection.execute(
                """
                SELECT *
                FROM gmail_pubsub_notifications
                WHERE status = ?
                ORDER BY updated_at DESC, notification_id ASC
                LIMIT 1
                """,
                (status,),
            ).fetchone()
        return _row_to_notification(row)

    def list_notifications_by_statuses(
        self,
        statuses: list[str],
        *,
        limit: int = 50,
    ) -> list[GmailPubSubNotification]:
        """Return notifications by status for durable recovery."""

        clean_statuses = [status for status in statuses if isinstance(status, str) and status.strip()]
        if not clean_statuses:
            return []
        placeholders = ", ".join("?" for _ in clean_statuses)
        with self.database.connect() as connection:
            rows = connection.execute(
                f"""
                SELECT *
                FROM gmail_pubsub_notifications
                WHERE status IN ({placeholders})
                  AND (next_retry_at IS NULL OR next_retry_at <= ?)
                ORDER BY received_at ASC, notification_id ASC
                LIMIT ?
                """,
                (*clean_statuses, datetime.now(UTC).isoformat(), limit),
            ).fetchall()
        return [
            notification
            for notification in (_row_to_notification(row) for row in rows)
            if notification is not None
        ]


def _notification_params(notification: GmailPubSubNotification) -> tuple[Any, ...]:
    return (
        notification.notification_id,
        notification.dedupe_key,
        notification.account_identity,
        notification.email_address,
        notification.pubsub_message_id,
        notification.publish_time,
        notification.subscription,
        notification.history_id,
        notification.status,
        notification.processing_run_id,
        notification.safe_error,
        notification.attempt_count,
        notification.last_attempt_at,
        notification.next_retry_at,
        notification.received_at,
        notification.updated_at,
        json.dumps(notification.payload, sort_keys=True),
        json.dumps(gmail_pubsub_notification_to_dict(notification), sort_keys=True),
    )


def _row_to_watch_state(row: Any) -> GmailWatchState | None:
    if row is None:
        return None
    data = json.loads(row["state_json"])
    return GmailWatchState(
        account_identity=data["account_identity"],
        email_address=data["email_address"],
        topic_name=data["topic_name"],
        label_ids=list(data["label_ids"]),
        history_id=data["history_id"],
        expiration=data["expiration"],
        active=bool(data["active"]),
        created_at=data["created_at"],
        updated_at=data["updated_at"],
    )


def _row_to_notification(row: Any) -> GmailPubSubNotification | None:
    if row is None:
        return None
    payload = json.loads(row["payload_json"])
    return GmailPubSubNotification(
        notification_id=row["notification_id"],
        dedupe_key=row["dedupe_key"],
        account_identity=row["account_identity"],
        email_address=row["email_address"],
        pubsub_message_id=row["pubsub_message_id"],
        publish_time=row["publish_time"],
        subscription=row["subscription"],
        history_id=row["history_id"],
        status=row["status"],
        processing_run_id=row["processing_run_id"],
        safe_error=row["safe_error"],
        received_at=row["received_at"],
        updated_at=row["updated_at"],
        attempt_count=int(row["attempt_count"] or 0),
        last_attempt_at=row["last_attempt_at"],
        next_retry_at=row["next_retry_at"],
        payload=dict(payload),
    )
