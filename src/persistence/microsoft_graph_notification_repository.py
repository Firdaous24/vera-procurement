"""SQLite repository for Microsoft Graph supplier email notifications."""

from __future__ import annotations

import json
from typing import Any

from src.integrations.microsoft365.models import (
    GraphNotificationProcessingStatus,
    IncomingSupplierEmailNotification,
)
from src.persistence.database import EVADatabase


class SQLiteMicrosoftGraphNotificationRepository:
    """Persist incoming Microsoft Graph notification placeholders."""

    def __init__(self, database: EVADatabase) -> None:
        self.database = database

    def save(self, notification: IncomingSupplierEmailNotification) -> IncomingSupplierEmailNotification:
        """Insert or update a notification placeholder without duplicating rows."""

        with self.database.connect() as connection:
            connection.execute(
                """
                INSERT INTO incoming_supplier_email_notifications (
                    notification_id,
                    dedupe_key,
                    subscription_id,
                    resource,
                    change_type,
                    message_resource_id,
                    status,
                    received_at,
                    payload_json,
                    error_message
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(dedupe_key) DO UPDATE SET
                    status = excluded.status,
                    error_message = excluded.error_message
                """,
                (
                    notification.notification_id,
                    notification.dedupe_key,
                    notification.subscription_id,
                    notification.resource,
                    notification.change_type,
                    notification.message_resource_id,
                    notification.status.value,
                    notification.received_at,
                    json.dumps(notification.payload, sort_keys=True),
                    notification.error_message,
                ),
            )
        return self.get_by_dedupe_key(notification.dedupe_key) or notification

    def get(self, notification_id: str) -> IncomingSupplierEmailNotification | None:
        """Return a notification by ID."""

        with self.database.connect() as connection:
            row = connection.execute(
                """
                SELECT * FROM incoming_supplier_email_notifications
                WHERE notification_id = ?
                """,
                (notification_id,),
            ).fetchone()
        return _row_to_notification(row)

    def get_by_dedupe_key(self, dedupe_key: str) -> IncomingSupplierEmailNotification | None:
        """Return a notification by dedupe key."""

        with self.database.connect() as connection:
            row = connection.execute(
                """
                SELECT * FROM incoming_supplier_email_notifications
                WHERE dedupe_key = ?
                """,
                (dedupe_key,),
            ).fetchone()
        return _row_to_notification(row)

    def list(self) -> list[IncomingSupplierEmailNotification]:
        """Return all stored notifications ordered by receipt time."""

        with self.database.connect() as connection:
            rows = connection.execute(
                """
                SELECT * FROM incoming_supplier_email_notifications
                ORDER BY received_at ASC, notification_id ASC
                """
            ).fetchall()
        return [_row_to_notification(row) for row in rows if row is not None]


def incoming_supplier_email_notification_to_dict(
    notification: IncomingSupplierEmailNotification,
) -> dict[str, Any]:
    """Serialize a notification for tests and future API responses."""

    return {
        "notification_id": notification.notification_id,
        "dedupe_key": notification.dedupe_key,
        "subscription_id": notification.subscription_id,
        "resource": notification.resource,
        "change_type": notification.change_type,
        "message_resource_id": notification.message_resource_id,
        "status": notification.status.value,
        "received_at": notification.received_at,
        "payload": dict(notification.payload),
        "error_message": notification.error_message,
    }


def _row_to_notification(row: Any) -> IncomingSupplierEmailNotification | None:
    if row is None:
        return None
    payload = json.loads(row["payload_json"]) if row["payload_json"] else {}
    return IncomingSupplierEmailNotification(
        notification_id=row["notification_id"],
        dedupe_key=row["dedupe_key"],
        subscription_id=row["subscription_id"],
        resource=row["resource"],
        change_type=row["change_type"],
        message_resource_id=row["message_resource_id"],
        status=GraphNotificationProcessingStatus(row["status"]),
        received_at=row["received_at"],
        payload=payload,
        error_message=row["error_message"],
    )
