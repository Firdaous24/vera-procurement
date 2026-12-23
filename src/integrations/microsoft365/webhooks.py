"""Microsoft Graph webhook intake for supplier email notifications."""

from __future__ import annotations

import hashlib
import hmac
import logging
import os
import uuid
from dataclasses import replace
from datetime import UTC, datetime
from typing import Any, Protocol

from src.integrations.microsoft365.models import (
    GraphCredentials,
    GraphNotificationProcessingStatus,
    IncomingSupplierEmailNotification,
    MicrosoftGraphNotification,
    MicrosoftGraphWebhookResult,
)

logger = logging.getLogger(__name__)


class SupplierEmailNotificationRepository(Protocol):
    """Persistence protocol for incoming supplier email notifications."""

    def save(self, notification: IncomingSupplierEmailNotification) -> IncomingSupplierEmailNotification:
        """Persist a notification placeholder."""

    def get_by_dedupe_key(self, dedupe_key: str) -> IncomingSupplierEmailNotification | None:
        """Return an existing notification by deterministic dedupe key."""


class MicrosoftGraphWebhookError(ValueError):
    """Raised when a webhook payload cannot be accepted."""


class MicrosoftGraphSupplierEmailClient:
    """Skeleton for future supplier email retrieval from Microsoft Graph.

    This class intentionally does not call Graph yet. It centralizes runtime
    configuration for the future message retrieval phase while allowing the
    webhook endpoint to be tested without real Microsoft credentials.
    """

    def __init__(
        self,
        credentials: GraphCredentials,
        *,
        notification_url: str | None,
        client_state: str,
    ) -> None:
        self.credentials = credentials
        self.notification_url = notification_url
        self.client_state = client_state

    @classmethod
    def from_env(cls) -> "MicrosoftGraphSupplierEmailClient":
        """Create a client skeleton from environment variables."""

        credentials = GraphCredentials(
            tenant_id=os.getenv("MICROSOFT_TENANT_ID", "").strip(),
            client_id=os.getenv("MICROSOFT_CLIENT_ID", "").strip(),
            client_secret=os.getenv("MICROSOFT_CLIENT_SECRET", "").strip() or None,
        )
        return cls(
            credentials,
            notification_url=os.getenv("MICROSOFT_GRAPH_NOTIFICATION_URL", "").strip() or None,
            client_state=os.getenv("MICROSOFT_GRAPH_CLIENT_STATE", "").strip(),
        )

    def is_configured_for_subscriptions(self) -> bool:
        """Return true when subscription creation has enough configuration."""

        return bool(
            self.credentials.tenant_id
            and self.credentials.client_id
            and self.credentials.client_secret
            and self.notification_url
            and self.client_state
        )

    def retrieve_message(self, message_resource_id: str) -> None:
        """Placeholder for future Microsoft Graph message retrieval."""

        raise NotImplementedError(
            "Supplier email retrieval from Microsoft Graph is planned for the next implementation phase."
        )


class MicrosoftGraphWebhookService:
    """Process Microsoft Graph change notification payloads."""

    def __init__(
        self,
        repository: SupplierEmailNotificationRepository,
        *,
        expected_client_state: str,
    ) -> None:
        self.repository = repository
        # An empty or placeholder secret must never authenticate a caller.
        self.expected_client_state = (
            "" if expected_client_state == "change_me" else expected_client_state
        )

    def process_payload(self, payload: dict[str, Any]) -> MicrosoftGraphWebhookResult:
        """Validate and persist Graph notification placeholders."""

        notifications = self._parse_payload(payload)
        accepted_ids: list[str] = []
        duplicate_count = 0
        rejected_count = 0
        for notification in notifications:
            if not self.expected_client_state or not hmac.compare_digest(
                (notification.client_state or "").encode(), self.expected_client_state.encode()
            ):
                rejected_count += 1
                self._persist_rejected(notification, "Invalid Microsoft Graph clientState.")
                logger.warning(
                    "Rejected Microsoft Graph notification subscription_id=%s resource=%s change_type=%s message_resource_id=%s",
                    notification.subscription_id,
                    notification.resource,
                    notification.change_type,
                    notification.message_resource_id,
                )
                continue

            dedupe_key = notification_dedupe_key(notification)
            existing = self.repository.get_by_dedupe_key(dedupe_key)
            if existing is not None:
                duplicate_count += 1
                logger.info(
                    "Duplicate Microsoft Graph notification subscription_id=%s resource=%s change_type=%s message_resource_id=%s",
                    notification.subscription_id,
                    notification.resource,
                    notification.change_type,
                    notification.message_resource_id,
                )
                continue

            record = IncomingSupplierEmailNotification(
                notification_id=str(uuid.uuid4()),
                dedupe_key=dedupe_key,
                subscription_id=notification.subscription_id,
                resource=notification.resource,
                change_type=notification.change_type,
                message_resource_id=notification.message_resource_id,
                status=GraphNotificationProcessingStatus.RECEIVED,
                received_at=_utc_now(),
                payload=notification.raw_payload,
            )
            saved = self.repository.save(record)
            accepted_ids.append(saved.notification_id)
            logger.info(
                "Received Microsoft Graph notification subscription_id=%s resource=%s change_type=%s message_resource_id=%s",
                notification.subscription_id,
                notification.resource,
                notification.change_type,
                notification.message_resource_id,
            )
        return MicrosoftGraphWebhookResult(
            accepted_count=len(accepted_ids),
            duplicate_count=duplicate_count,
            rejected_count=rejected_count,
            notification_ids=tuple(accepted_ids),
        )

    def _persist_rejected(self, notification: MicrosoftGraphNotification, error_message: str) -> None:
        dedupe_key = notification_dedupe_key(notification)
        if self.repository.get_by_dedupe_key(dedupe_key) is not None:
            return
        self.repository.save(
            IncomingSupplierEmailNotification(
                notification_id=str(uuid.uuid4()),
                dedupe_key=dedupe_key,
                subscription_id=notification.subscription_id,
                resource=notification.resource,
                change_type=notification.change_type,
                message_resource_id=notification.message_resource_id,
                status=GraphNotificationProcessingStatus.REJECTED,
                received_at=_utc_now(),
                payload=notification.raw_payload,
                error_message=error_message,
            )
        )

    def _parse_payload(self, payload: dict[str, Any]) -> tuple[MicrosoftGraphNotification, ...]:
        value = payload.get("value")
        if not isinstance(value, list):
            raise MicrosoftGraphWebhookError("Microsoft Graph notification payload must contain a value array.")
        notifications: list[MicrosoftGraphNotification] = []
        for item in value:
            if not isinstance(item, dict):
                raise MicrosoftGraphWebhookError("Microsoft Graph notification item must be an object.")
            notifications.append(normalize_graph_notification(item))
        return tuple(notifications)


def normalize_graph_notification(item: dict[str, Any]) -> MicrosoftGraphNotification:
    """Normalize a Microsoft Graph notification object."""

    subscription_id = _required_string(item, "subscriptionId")
    change_type = _required_string(item, "changeType")
    resource = _required_string(item, "resource")
    resource_data = item.get("resourceData")
    message_resource_id: str | None = None
    if isinstance(resource_data, dict):
        raw_id = resource_data.get("id")
        if raw_id is not None:
            message_resource_id = str(raw_id)
    return MicrosoftGraphNotification(
        subscription_id=subscription_id,
        client_state=str(item["clientState"]) if item.get("clientState") is not None else None,
        change_type=change_type,
        resource=resource,
        message_resource_id=message_resource_id,
        tenant_id=str(item["tenantId"]) if item.get("tenantId") is not None else None,
        raw_payload=dict(item),
    )


def notification_dedupe_key(notification: MicrosoftGraphNotification) -> str:
    """Return a stable dedupe key for a Graph notification."""

    material = "|".join(
        [
            notification.subscription_id,
            notification.resource,
            notification.change_type,
            notification.message_resource_id or "",
        ]
    )
    return hashlib.sha256(material.encode("utf-8")).hexdigest()


def mark_notification_status(
    notification: IncomingSupplierEmailNotification,
    status: GraphNotificationProcessingStatus,
    *,
    error_message: str | None = None,
) -> IncomingSupplierEmailNotification:
    """Return a copy of a notification with a changed processing status."""

    return replace(notification, status=status, error_message=error_message)


def _required_string(item: dict[str, Any], key: str) -> str:
    value = item.get(key)
    if not isinstance(value, str) or not value.strip():
        raise MicrosoftGraphWebhookError(f"Microsoft Graph notification missing required field: {key}.")
    return value


def _utc_now() -> str:
    return datetime.now(UTC).isoformat()
