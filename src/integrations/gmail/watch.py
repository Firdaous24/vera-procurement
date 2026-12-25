"""Gmail Pub/Sub watch and automatic processing trigger support."""

from __future__ import annotations

import base64
import binascii
import hashlib
import json
import logging
import os
import re
import socket
import threading
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from json import JSONDecodeError
from typing import Any, Protocol
from uuid import uuid4

from src.integrations.gmail.inbox_processing import (
    GmailInboxProcessingConfigurationError,
    GmailInboxProcessingRequest,
    GmailInboxProcessingService,
)
from src.integrations.gmail.mailbox import GMAIL_API_BASE_URL, GmailMailboxError, GmailMailboxService
from src.integrations.gmail.models import (
    GmailHistoryMessage,
    GmailHistoryResult,
    GmailPubSubNotification,
    GmailWatchState,
)

logger = logging.getLogger(__name__)

DEFAULT_GMAIL_WATCH_RENEWAL_LEAD_HOURS = 24
DEFAULT_GMAIL_HISTORY_MAX_MESSAGES = 100
DEFAULT_GMAIL_NOTIFICATION_MAX_ATTEMPTS = 5
MIN_GMAIL_WATCH_RENEWAL_LEAD_HOURS = 1
MAX_GMAIL_WATCH_RENEWAL_LEAD_HOURS = 168
MIN_GMAIL_HISTORY_MAX_MESSAGES = 1
MAX_GMAIL_HISTORY_MAX_MESSAGES = 500
MIN_GMAIL_NOTIFICATION_MAX_ATTEMPTS = 1
MAX_GMAIL_NOTIFICATION_MAX_ATTEMPTS = 20

NOTIFICATION_PENDING = "pending"
NOTIFICATION_DUPLICATE = "duplicate"
NOTIFICATION_IGNORED = "ignored"
NOTIFICATION_PROCESSING = "processing"
NOTIFICATION_PROCESSED = "processed"
NOTIFICATION_FAILED = "failed"
NOTIFICATION_TERMINAL = "terminal_failed"

# A notification still "processing" after this time was cut by a stop.
INTERRUPTED_AFTER = timedelta(minutes=15)
# Enough for hundreds of thousands of changes; beyond, Gmail is repeating itself.
MAX_HISTORY_PAGES = 1000

_processing = threading.Lock()


class GmailWatchError(RuntimeError):
    """Raised when Gmail watch or Pub/Sub handling cannot complete safely."""


class GmailWatchConfigurationError(GmailWatchError):
    """Raised when Gmail watch configuration is invalid."""


class GmailHistoryCursorExpiredError(GmailWatchError):
    """Raised when Gmail no longer accepts the stored history cursor."""


@dataclass(frozen=True)
class GmailWatchConfig:
    """Validated Gmail watch and history-processing configuration."""

    account_identity: str
    topic_name: str
    subscription_name: str
    webhook_url: str
    label_ids: tuple[str, ...] = ("INBOX",)
    renewal_lead_hours: int = DEFAULT_GMAIL_WATCH_RENEWAL_LEAD_HOURS
    history_max_messages: int = DEFAULT_GMAIL_HISTORY_MAX_MESSAGES
    notification_max_attempts: int = DEFAULT_GMAIL_NOTIFICATION_MAX_ATTEMPTS


class GmailWatchRepository(Protocol):
    """Persistence protocol for Gmail watch state and Pub/Sub notifications."""

    def save_watch_state(self, state: GmailWatchState) -> GmailWatchState:
        """Persist one account-scoped Gmail watch state."""

    def get_watch_state(self, account_identity: str) -> GmailWatchState | None:
        """Return the latest watch state for one account."""

    def save_notification(self, notification: GmailPubSubNotification) -> GmailPubSubNotification:
        """Persist one notification if it does not already exist."""

    def update_notification(self, notification: GmailPubSubNotification) -> GmailPubSubNotification:
        """Update mutable notification processing fields."""

    def get_notification(self, notification_id: str) -> GmailPubSubNotification | None:
        """Return one notification."""

    def get_notification_by_dedupe_key(self, dedupe_key: str) -> GmailPubSubNotification | None:
        """Return one notification by dedupe key."""

    def list_notifications_by_statuses(
        self,
        statuses: list[str],
        *,
        limit: int = 50,
    ) -> list[GmailPubSubNotification]:
        """Return notifications that can be recovered later."""

    def count_notifications_by_status(self) -> dict[str, int]:
        """Return notification counts keyed by status."""

    def get_last_notification_by_status(self, status: str) -> GmailPubSubNotification | None:
        """Return the latest notification with the requested status."""


class GmailWatchAPITransport(Protocol):
    """Transport used for Gmail watch and history API requests."""

    def post_json(
        self,
        url: str,
        headers: dict[str, str],
        payload: dict[str, Any],
        timeout_seconds: int,
    ) -> dict[str, Any]:
        """Execute an authenticated JSON POST and return decoded JSON."""

    def get_json(
        self,
        url: str,
        headers: dict[str, str],
        timeout_seconds: int,
    ) -> dict[str, Any]:
        """Execute an authenticated GET and return decoded JSON."""


class UrllibGmailWatchAPITransport:
    """Standard-library transport for Gmail watch and history operations."""

    def post_json(
        self,
        url: str,
        headers: dict[str, str],
        payload: dict[str, Any],
        timeout_seconds: int,
    ) -> dict[str, Any]:
        body = json.dumps(payload, separators=(",", ":")).encode("utf-8")
        request = urllib.request.Request(
            url,
            data=body,
            headers={**headers, "Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(request, timeout=timeout_seconds) as response:
            return json.loads(response.read().decode("utf-8"))

    def get_json(
        self,
        url: str,
        headers: dict[str, str],
        timeout_seconds: int,
    ) -> dict[str, Any]:
        request = urllib.request.Request(url, headers=headers, method="GET")
        with urllib.request.urlopen(request, timeout=timeout_seconds) as response:
            return json.loads(response.read().decode("utf-8"))


class GmailWatchService:
    """Manage Gmail watch state and trigger processing from Pub/Sub pushes."""

    def __init__(
        self,
        *,
        mailbox_service: GmailMailboxService,
        processing_service: GmailInboxProcessingService,
        repository: GmailWatchRepository,
        config: GmailWatchConfig,
        transport: GmailWatchAPITransport | None = None,
        base_url: str = GMAIL_API_BASE_URL,
        timeout_seconds: int = 30,
    ) -> None:
        self.mailbox_service = mailbox_service
        self.processing_service = processing_service
        self.repository = repository
        self.config = config
        self.transport = transport or UrllibGmailWatchAPITransport()
        self.base_url = base_url.rstrip("/")
        self.timeout_seconds = timeout_seconds

    @classmethod
    def config_from_env(cls) -> GmailWatchConfig:
        """Load and validate Gmail Pub/Sub watch configuration from environment."""

        account_identity = _safe_identifier(
            os.getenv("GMAIL_PROCESSING_ACCOUNT_IDENTITY", "gmail-default"),
            "GMAIL_PROCESSING_ACCOUNT_IDENTITY",
            maximum=120,
        )
        topic_name = _safe_topic_name(os.getenv("GMAIL_PUBSUB_TOPIC_NAME", ""))
        subscription_name = _safe_subscription_name(os.getenv("GMAIL_PUBSUB_SUBSCRIPTION_NAME", ""))
        webhook_url = _safe_webhook_url(os.getenv("GMAIL_PUBSUB_WEBHOOK_URL", ""))
        label_ids = tuple(
            _dedupe(
                [
                    _safe_label_id(value)
                    for value in os.getenv("GMAIL_WATCH_LABEL_IDS", "INBOX").split(",")
                    if value.strip()
                ]
            )
        )
        if not label_ids:
            raise GmailWatchConfigurationError("GMAIL_WATCH_LABEL_IDS must contain at least one label.")
        return GmailWatchConfig(
            account_identity=account_identity,
            topic_name=topic_name,
            subscription_name=subscription_name,
            webhook_url=webhook_url,
            label_ids=label_ids,
            renewal_lead_hours=_int_from_env(
                "GMAIL_WATCH_RENEWAL_LEAD_HOURS",
                DEFAULT_GMAIL_WATCH_RENEWAL_LEAD_HOURS,
                MIN_GMAIL_WATCH_RENEWAL_LEAD_HOURS,
                MAX_GMAIL_WATCH_RENEWAL_LEAD_HOURS,
            ),
            history_max_messages=_int_from_env(
                "GMAIL_HISTORY_MAX_MESSAGES",
                DEFAULT_GMAIL_HISTORY_MAX_MESSAGES,
                MIN_GMAIL_HISTORY_MAX_MESSAGES,
                MAX_GMAIL_HISTORY_MAX_MESSAGES,
            ),
            notification_max_attempts=_int_from_env(
                "GMAIL_PUBSUB_NOTIFICATION_MAX_ATTEMPTS",
                DEFAULT_GMAIL_NOTIFICATION_MAX_ATTEMPTS,
                MIN_GMAIL_NOTIFICATION_MAX_ATTEMPTS,
                MAX_GMAIL_NOTIFICATION_MAX_ATTEMPTS,
            ),
        )

    def register_watch(self) -> GmailWatchState:
        """Register Gmail users.watch and persist the returned cursor."""

        access_token = self.mailbox_service.refresh_access_token()
        email_address = self._get_profile_email(access_token)
        payload = {
            "topicName": self.config.topic_name,
            "labelIds": list(self.config.label_ids),
            "labelFilterBehavior": "include",
        }
        data = self._post_json("/users/me/watch", access_token, payload)
        history_id = _required_string(data, "historyId", "Gmail watch response did not include historyId.")
        expiration = _expiration_from_watch_response(data)
        now = _utc_now()
        existing = self.repository.get_watch_state(self.config.account_identity)
        if (
            existing is not None
            and existing.active
            and (
                not email_address
                or not existing.email_address
                or _normalize_email(email_address) == _normalize_email(existing.email_address)
            )
            and _history_id_lte(existing.history_id, history_id)
        ):
            # A renewal must not jump over messages that have not been read yet.
            history_id = existing.history_id
        state = GmailWatchState(
            account_identity=self.config.account_identity,
            email_address=email_address or (existing.email_address if existing else None),
            topic_name=self.config.topic_name,
            label_ids=list(self.config.label_ids),
            history_id=history_id,
            expiration=expiration,
            active=True,
            created_at=existing.created_at if existing else now,
            updated_at=now,
        )
        persisted = self.repository.save_watch_state(state)
        logger.info(
            "Registered Gmail watch account_identity=%s topic_name=%s history_id=%s expiration=%s",
            self.config.account_identity,
            self.config.topic_name,
            history_id,
            expiration,
        )
        return persisted

    def renew_watch_if_needed(self, *, now: datetime | None = None) -> GmailWatchState:
        """Renew the Gmail watch when missing or near expiration."""

        current = now or datetime.now(UTC)
        state = self.repository.get_watch_state(self.config.account_identity)
        if state is None:
            return self.register_watch()
        expiration = _parse_timestamp(state.expiration)
        if not state.active or expiration <= current + timedelta(hours=self.config.renewal_lead_hours):
            return self.register_watch()
        return state

    def receive_pubsub_notification(self, payload: dict[str, Any]) -> GmailPubSubNotification:
        """Validate and persist one Pub/Sub push notification quickly."""

        message = payload.get("message")
        if not isinstance(message, dict):
            raise GmailWatchError("Pub/Sub notification did not contain a valid message.")
        pubsub_message_id = _required_string(message, "messageId", "Pub/Sub messageId is required.")
        data = _decode_pubsub_data(_required_string(message, "data", "Pub/Sub message data is required."))
        history_id = _required_string(data, "historyId", "Gmail notification historyId is required.")
        email_address = _optional_string(data.get("emailAddress"))
        subscription = _optional_string(payload.get("subscription"))
        if subscription != self.config.subscription_name:
            raise GmailWatchError("Pub/Sub notification subscription did not match configured subscription.")
        state = self.repository.get_watch_state(self.config.account_identity)
        if state is None:
            raise GmailWatchError("Gmail watch state was not found for this account.")
        if not email_address:
            raise GmailWatchError("Gmail notification emailAddress is required.")
        if not state.email_address:
            raise GmailWatchError("Configured Gmail watch is missing a trusted mailbox binding.")
        if _normalize_email(email_address) != _normalize_email(state.email_address):
            raise GmailWatchError("Gmail notification mailbox did not match the registered Gmail account.")
        publish_time = _optional_string(message.get("publishTime"))
        dedupe_key = notification_dedupe_key(
            self.config.account_identity,
            pubsub_message_id,
            history_id,
        )
        existing = self.repository.get_notification_by_dedupe_key(dedupe_key)
        if existing is not None:
            return replace(existing, status=NOTIFICATION_DUPLICATE)
        now = _utc_now()
        notification = GmailPubSubNotification(
            notification_id=f"GPN-{uuid4().hex[:24]}",
            dedupe_key=dedupe_key,
            account_identity=self.config.account_identity,
            email_address=email_address,
            pubsub_message_id=pubsub_message_id,
            publish_time=publish_time,
            subscription=subscription,
            history_id=history_id,
            status=NOTIFICATION_PENDING,
            processing_run_id=None,
            safe_error=None,
            attempt_count=0,
            last_attempt_at=None,
            next_retry_at=None,
            received_at=now,
            updated_at=now,
            payload={
                "message_id": pubsub_message_id,
                "history_id": history_id,
                "email_address": email_address,
                "subscription": subscription,
                "publish_time": publish_time,
            },
        )
        persisted = self.repository.save_notification(notification)
        logger.info(
            "Received Gmail Pub/Sub notification subscription=%s pubsub_message_id=%s account_identity=%s history_id=%s",
            subscription,
            pubsub_message_id,
            self.config.account_identity,
            history_id,
        )
        return persisted

    def process_notification(self, notification_id: str) -> GmailPubSubNotification:
        """Process one persisted notification through History API and the existing pipeline."""

        notification = self.repository.get_notification(notification_id)
        if notification is None:
            raise GmailWatchError("Gmail Pub/Sub notification was not found.")
        if notification.status in {NOTIFICATION_PROCESSED, NOTIFICATION_DUPLICATE, NOTIFICATION_IGNORED}:
            return notification
        # One notification at a time: two of them would read the same history. The
        # one that finds the place taken keeps its status and is picked up later.
        if not _processing.acquire(blocking=False):
            return notification
        try:
            return self._process_now(notification_id)
        finally:
            _processing.release()

    def _process_now(self, notification_id: str) -> GmailPubSubNotification:
        # Read again: another run may have finished it in the meantime.
        notification = self.repository.get_notification(notification_id)
        if notification is None:
            raise GmailWatchError("Gmail Pub/Sub notification was not found.")
        if notification.status in {NOTIFICATION_PROCESSED, NOTIFICATION_DUPLICATE, NOTIFICATION_IGNORED}:
            return notification
        if (
            notification.status == NOTIFICATION_PROCESSING
            and notification.attempt_count >= self.config.notification_max_attempts
        ):
            return self._fail_notification(
                notification, "Gmail notification processing was interrupted too many times.", terminal=True
            )
        now = _utc_now()
        notification = self.repository.update_notification(
            replace(
                notification,
                status=NOTIFICATION_PROCESSING,
                attempt_count=notification.attempt_count + 1,
                last_attempt_at=now,
                next_retry_at=None,
                updated_at=now,
            )
        )
        state = self.repository.get_watch_state(notification.account_identity)
        if state is None:
            return self._fail_notification(notification, "Gmail watch state was not found for this account.")
        # Messages set aside by an earlier attempt, which already moved the cursor.
        set_aside = failed_message_ids(notification)
        if not set_aside and _history_id_lte(notification.history_id, state.history_id):
            return self.repository.update_notification(
                replace(
                    notification,
                    status=NOTIFICATION_IGNORED,
                    safe_error=None,
                    updated_at=_utc_now(),
                )
            )
        try:
            history = None if set_aside else self.get_history_since(state.history_id)
            message_ids = set_aside or _dedupe([message.message_id for message in history.messages])
            run_id, failed = self._process_messages(message_ids)
            if history is not None and failed and len(failed) == len(message_ids):
                # Nothing could be read: more likely an outage than a bad message.
                return self._fail_notification(
                    notification, "No new Gmail message could be processed; notification will be retried."
                )
            # The failed messages are written down before the cursor goes past them.
            notification = self.repository.update_notification(
                replace(
                    notification,
                    processing_run_id=run_id,
                    payload={**notification.payload, "failed_message_ids": failed},
                )
            )
            if history is not None:
                self._advance_cursor(notification, history.latest_history_id)
            if failed:
                return self._fail_notification(
                    notification,
                    f"{len(failed)} Gmail message(s) could not be processed; only these will be retried.",
                )
            return self.repository.update_notification(
                replace(
                    notification,
                    status=NOTIFICATION_PROCESSED if message_ids else NOTIFICATION_IGNORED,
                    safe_error=None,
                    updated_at=_utc_now(),
                )
            )
        except GmailHistoryCursorExpiredError as exc:
            # Gmail refuses this cursor for good: the next renewal takes a new one.
            self.repository.save_watch_state(replace(state, active=False))
            return self._fail_notification(
                notification,
                "Gmail history cursor expired; renew the watch and run manual backfill.",
                exc,
                terminal=True,
            )
        except (GmailWatchError, GmailMailboxError, GmailInboxProcessingConfigurationError) as exc:
            return self._fail_notification(notification, _safe_error(exc), exc)
        except Exception as exc:
            return self._fail_notification(
                notification,
                "Gmail notification processing failed safely. Review configuration and retry.",
                exc,
            )

    def _process_messages(self, message_ids: list[str]) -> tuple[str | None, list[str]]:
        """Process every message, in batches. Return the last run and the failed messages."""

        size = max(
            1,
            min(self.config.history_max_messages, self.processing_service.config.max_processing_messages),
        )
        run_id: str | None = None
        failed: list[str] = []
        for start in range(0, len(message_ids), size):
            batch = message_ids[start : start + size]
            run = self.processing_service.process(
                GmailInboxProcessingRequest(message_ids=batch, max_messages=len(batch))
            )
            run_id = run.processing_run_id
            failed += [item.message_id for item in run.message_results if item.processing_status == "failed"]
        return run_id, failed

    def _advance_cursor(self, notification: GmailPubSubNotification, history_id: str) -> None:
        # Read again: the watch may have been renewed during the processing.
        state = self.repository.get_watch_state(notification.account_identity)
        if state is None or _history_id_lte(history_id, state.history_id):
            return
        self.repository.save_watch_state(
            replace(
                state,
                email_address=notification.email_address or state.email_address,
                history_id=history_id,
                updated_at=_utc_now(),
            )
        )

    def recover_pending_notifications(
        self,
        *,
        limit: int = 50,
        statuses: list[str] | None = None,
    ) -> list[GmailPubSubNotification]:
        """Resume persisted notifications that were acknowledged but not completed.

        One left in "processing" by a stop of the application is resumed too, once
        its last attempt is old enough.
        """

        if limit < 1 or limit > 200:
            raise GmailWatchConfigurationError("Recovery limit must be between 1 and 200.")
        retry_statuses = statuses or [NOTIFICATION_PENDING, NOTIFICATION_FAILED, NOTIFICATION_PROCESSING]
        notifications = self.repository.list_notifications_by_statuses(
            retry_statuses,
            limit=limit,
        )
        recovered: list[GmailPubSubNotification] = []
        interrupted_before = datetime.now(UTC) - INTERRUPTED_AFTER
        for notification in notifications:
            if (
                notification.status == NOTIFICATION_PROCESSING
                and notification.last_attempt_at
                and _parse_timestamp(notification.last_attempt_at) > interrupted_before
            ):
                continue
            recovered.append(self.process_notification(notification.notification_id))
        return recovered

    def operational_status(self) -> dict[str, Any]:
        """Return safe Gmail watch and Pub/Sub operational status."""

        state = self.repository.get_watch_state(self.config.account_identity)
        counts = self.repository.count_notifications_by_status()
        last_successful = self.repository.get_last_notification_by_status(NOTIFICATION_PROCESSED)
        retryable = counts.get(NOTIFICATION_PENDING, 0) + counts.get(NOTIFICATION_FAILED, 0)
        return {
            "account_identity": self.config.account_identity,
            "watch_registered": state is not None and state.active,
            "watch_expiration": state.expiration if state else None,
            "watch_email_bound": bool(state.email_address) if state else False,
            "last_successful_pubsub_notification_at": last_successful.updated_at if last_successful else None,
            "pending_notification_count": counts.get(NOTIFICATION_PENDING, 0),
            "retryable_notification_count": retryable,
            "failed_notification_count": counts.get(NOTIFICATION_FAILED, 0),
            "terminal_notification_count": counts.get(NOTIFICATION_TERMINAL, 0),
            "processing_notification_count": counts.get(NOTIFICATION_PROCESSING, 0),
            "abandoned_message_ids": _dedupe(
                [
                    message_id
                    for item in self.repository.list_notifications_by_statuses([NOTIFICATION_TERMINAL], limit=200)
                    for message_id in failed_message_ids(item)
                ]
            ),
            "processed_notification_count": counts.get(NOTIFICATION_PROCESSED, 0),
        }

    def get_history_since(self, start_history_id: str) -> GmailHistoryResult:
        """Return newly added Gmail messages since a stored cursor."""

        start_history_id = _safe_identifier(start_history_id, "start_history_id", maximum=120)
        access_token = self.mailbox_service.refresh_access_token()
        params = {
            "startHistoryId": start_history_id,
            "historyTypes": "messageAdded",
            "labelId": "INBOX",
        }
        history_items: list[Any] = []
        latest_history_id: str | None = None
        for _ in range(MAX_HISTORY_PAGES):
            data = self._get_json(f"/users/me/history?{urllib.parse.urlencode(params)}", access_token)
            page = data.get("history") or []
            if not isinstance(page, list):
                raise GmailWatchError("Gmail returned malformed history records.")
            history_items += page
            # The cursor of the first page: a message that arrives while the other
            # pages are read is then found again next time, and not lost.
            latest_history_id = latest_history_id or str(data.get("historyId") or start_history_id)
            next_page = _optional_string(data.get("nextPageToken"))
            if next_page is None:
                break
            if next_page == params.get("pageToken"):
                raise GmailWatchError("Gmail returned the same history page twice. Try again later.")
            params["pageToken"] = next_page
        else:
            raise GmailWatchError("Gmail returned too many history pages. Try again later.")
        messages: list[GmailHistoryMessage] = []
        for item in history_items:
            if not isinstance(item, dict):
                continue
            added = item.get("messagesAdded", [])
            if not isinstance(added, list):
                continue
            for added_item in added:
                if not isinstance(added_item, dict):
                    continue
                message = added_item.get("message")
                if not isinstance(message, dict):
                    continue
                message_id = message.get("id")
                if not isinstance(message_id, str) or not message_id.strip():
                    continue
                thread_id = message.get("threadId")
                messages.append(
                    GmailHistoryMessage(
                        message_id=message_id.strip(),
                        thread_id=thread_id.strip() if isinstance(thread_id, str) else None,
                    )
                )
        return GmailHistoryResult(
            account_identity=self.config.account_identity,
            start_history_id=start_history_id,
            latest_history_id=latest_history_id or start_history_id,
            messages=messages,
            warnings=[],
        )

    def _get_profile_email(self, access_token: str) -> str | None:
        data = self._get_json("/users/me/profile", access_token)
        email_address = _optional_string(data.get("emailAddress"))
        return email_address

    def _fail_notification(
        self,
        notification: GmailPubSubNotification,
        safe_error: str,
        exc: Exception | None = None,
        *,
        terminal: bool = False,
    ) -> GmailPubSubNotification:
        if exc is not None:
            logger.warning(
                "Gmail Pub/Sub notification failed safely notification_id=%s error_type=%s",
                notification.notification_id,
                type(exc).__name__,
            )
        status = NOTIFICATION_TERMINAL if terminal else NOTIFICATION_FAILED
        next_retry_at = _next_retry_timestamp(notification.attempt_count)
        if terminal or notification.attempt_count >= self.config.notification_max_attempts:
            status = NOTIFICATION_TERMINAL
            next_retry_at = None
        return self.repository.update_notification(
            replace(
                notification,
                status=status,
                safe_error=safe_error,
                next_retry_at=next_retry_at,
                updated_at=_utc_now(),
            )
        )

    def _post_json(self, path: str, access_token: str, payload: dict[str, Any]) -> dict[str, Any]:
        url = f"{self.base_url}{path}"
        try:
            data = self.transport.post_json(
                url,
                _authorization_headers(access_token),
                payload,
                self.timeout_seconds,
            )
        except urllib.error.HTTPError as exc:
            raise _watch_http_error(exc.code) from exc
        except (urllib.error.URLError, TimeoutError, socket.timeout) as exc:
            raise GmailWatchError("Gmail API is temporarily unreachable. Try again later.") from exc
        except (JSONDecodeError, UnicodeDecodeError) as exc:
            raise GmailWatchError("Gmail returned an unreadable response. Try again later.") from exc
        if not isinstance(data, dict):
            raise GmailWatchError("Gmail returned a malformed response.")
        return data

    def _get_json(self, path: str, access_token: str) -> dict[str, Any]:
        url = f"{self.base_url}{path}"
        try:
            data = self.transport.get_json(
                url,
                _authorization_headers(access_token),
                self.timeout_seconds,
            )
        except urllib.error.HTTPError as exc:
            if exc.code == 404 and path.startswith("/users/me/history"):
                raise GmailHistoryCursorExpiredError(
                    "Gmail history cursor expired; renew the watch and run manual backfill."
                ) from exc
            raise _watch_http_error(exc.code) from exc
        except (urllib.error.URLError, TimeoutError, socket.timeout) as exc:
            raise GmailWatchError("Gmail API is temporarily unreachable. Try again later.") from exc
        except (JSONDecodeError, UnicodeDecodeError) as exc:
            raise GmailWatchError("Gmail returned an unreadable response. Try again later.") from exc
        if not isinstance(data, dict):
            raise GmailWatchError("Gmail returned a malformed response.")
        return data


def failed_message_ids(notification: GmailPubSubNotification) -> list[str]:
    """Return the messages of a notification that are still to be read again."""

    value = notification.payload.get("failed_message_ids")
    return [item for item in value if isinstance(item, str)] if isinstance(value, list) else []


def gmail_watch_state_to_dict(state: GmailWatchState) -> dict[str, Any]:
    """Serialize Gmail watch state without credentials."""

    return {
        "account_identity": state.account_identity,
        "email_address": state.email_address,
        "topic_name": state.topic_name,
        "label_ids": list(state.label_ids),
        "history_id": state.history_id,
        "expiration": state.expiration,
        "active": state.active,
        "created_at": state.created_at,
        "updated_at": state.updated_at,
    }


def gmail_pubsub_notification_to_dict(notification: GmailPubSubNotification) -> dict[str, Any]:
    """Serialize Gmail Pub/Sub notification processing metadata."""

    return {
        "notification_id": notification.notification_id,
        "account_identity": notification.account_identity,
        "email_address": notification.email_address,
        "pubsub_message_id": notification.pubsub_message_id,
        "publish_time": notification.publish_time,
        "subscription": notification.subscription,
        "history_id": notification.history_id,
        "status": notification.status,
        "processing_run_id": notification.processing_run_id,
        "safe_error": notification.safe_error,
        "attempt_count": notification.attempt_count,
        "last_attempt_at": notification.last_attempt_at,
        "next_retry_at": notification.next_retry_at,
        "received_at": notification.received_at,
        "updated_at": notification.updated_at,
    }


def gmail_history_result_to_dict(result: GmailHistoryResult) -> dict[str, Any]:
    """Serialize Gmail history discovery metadata."""

    return {
        "account_identity": result.account_identity,
        "start_history_id": result.start_history_id,
        "latest_history_id": result.latest_history_id,
        "messages": [
            {"message_id": message.message_id, "thread_id": message.thread_id}
            for message in result.messages
        ],
        "warnings": list(result.warnings),
    }


def notification_dedupe_key(
    account_identity: str,
    pubsub_message_id: str,
    history_id: str,
) -> str:
    """Return deterministic notification dedupe key without exposing message contents."""

    return "GPND-" + hashlib.sha256(
        json.dumps(
            {
                "account_identity": account_identity,
                "pubsub_message_id": pubsub_message_id,
                "history_id": history_id,
            },
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
    ).hexdigest()[:32]


def _decode_pubsub_data(value: str) -> dict[str, Any]:
    padding = "=" * (-len(value) % 4)
    try:
        decoded = base64.b64decode(
            (value + padding).encode("ascii"),
            altchars=b"-_",
            validate=True,
        )
        data = json.loads(decoded.decode("utf-8"))
    except (binascii.Error, UnicodeDecodeError, JSONDecodeError, ValueError) as exc:
        raise GmailWatchError("Pub/Sub message data could not be decoded safely.") from exc
    if not isinstance(data, dict):
        raise GmailWatchError("Pub/Sub message data was malformed.")
    return data


def _expiration_from_watch_response(data: dict[str, Any]) -> str:
    raw = data.get("expiration")
    try:
        timestamp = int(str(raw)) / 1000
    except (TypeError, ValueError) as exc:
        raise GmailWatchError("Gmail watch response did not include a valid expiration.") from exc
    return datetime.fromtimestamp(timestamp, tz=UTC).isoformat()


def _watch_http_error(status_code: int) -> GmailWatchError:
    if status_code in {401, 403}:
        return GmailWatchError("Gmail authorization failed. Reconnect Gmail OAuth and try again.")
    if status_code == 404:
        return GmailWatchError("Gmail watch or history resource was not found.")
    if status_code == 429:
        return GmailWatchError("Gmail rate limit reached. Try again later.")
    if status_code >= 500:
        return GmailWatchError("Gmail API is temporarily unavailable. Try again later.")
    return GmailWatchError(f"Gmail API request failed with status {status_code}.")


def _authorization_headers(access_token: str) -> dict[str, str]:
    return {
        "Authorization": f"Bearer {access_token}",
        "Accept": "application/json",
    }


def _required_string(data: dict[str, Any], key: str, message: str) -> str:
    value = data.get(key)
    if not isinstance(value, str) or not value.strip():
        raise GmailWatchError(message)
    return value.strip()


def _optional_string(value: Any) -> str | None:
    if not isinstance(value, str) or not value.strip():
        return None
    return value.strip()


def _safe_topic_name(value: str) -> str:
    text = _safe_identifier(value, "GMAIL_PUBSUB_TOPIC_NAME", maximum=240)
    if not re.fullmatch(r"projects/[A-Za-z0-9_.-]+/topics/[A-Za-z0-9_.~-]+", text):
        raise GmailWatchConfigurationError(
            "GMAIL_PUBSUB_TOPIC_NAME must use projects/{project}/topics/{topic} format."
        )
    return text


def _safe_subscription_name(value: str) -> str:
    text = _safe_identifier(value, "GMAIL_PUBSUB_SUBSCRIPTION_NAME", maximum=260)
    if not re.fullmatch(r"projects/[A-Za-z0-9_.-]+/subscriptions/[A-Za-z0-9_.~-]+", text):
        raise GmailWatchConfigurationError(
            "GMAIL_PUBSUB_SUBSCRIPTION_NAME must use projects/{project}/subscriptions/{subscription} format."
        )
    return text


def _safe_webhook_url(value: str) -> str:
    text = _safe_identifier(value, "GMAIL_PUBSUB_WEBHOOK_URL", maximum=500)
    parsed = urllib.parse.urlparse(text)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise GmailWatchConfigurationError("GMAIL_PUBSUB_WEBHOOK_URL must be an absolute HTTP or HTTPS URL.")
    return text


def _safe_label_id(value: str) -> str:
    return _safe_identifier(value, "GMAIL_WATCH_LABEL_IDS", maximum=80)


def _safe_identifier(value: Any, name: str, *, maximum: int) -> str:
    if not isinstance(value, str) or not value.strip():
        raise GmailWatchConfigurationError(f"{name} must be a non-empty string.")
    text = value.strip()
    if len(text) > maximum:
        raise GmailWatchConfigurationError(f"{name} must be {maximum} characters or fewer.")
    if re.search(r"[\x00-\x1f\x7f]", text):
        raise GmailWatchConfigurationError(f"{name} must not contain control characters.")
    return text


def _int_from_env(name: str, default: int, minimum: int, maximum: int) -> int:
    raw = os.getenv(name, str(default)).strip()
    try:
        value = int(raw)
    except ValueError as exc:
        raise GmailWatchConfigurationError(
            f"{name} must be an integer between {minimum} and {maximum}."
        ) from exc
    if not minimum <= value <= maximum:
        raise GmailWatchConfigurationError(f"{name} must be between {minimum} and {maximum}.")
    return value


def _history_id_lte(left: str, right: str) -> bool:
    try:
        return int(left) <= int(right)
    except ValueError:
        return left <= right


def _normalize_email(value: str) -> str:
    return value.strip().lower()


def _parse_timestamp(value: str) -> datetime:
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise GmailWatchError("Stored Gmail watch expiration is invalid.") from exc
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC)


def _safe_error(exc: Exception) -> str:
    text = str(exc) if isinstance(exc, (GmailWatchError, GmailMailboxError)) else "Gmail processing failed safely."
    text = re.sub(r"(?i)(bearer\s+)[A-Za-z0-9._~+/=-]+", r"\1[redacted]", text)
    text = re.sub(r"(?i)(access_token|refresh_token|client_secret|authorization)[^,\s]*", r"\1[redacted]", text)
    text = "".join(ch if ch.isprintable() else " " for ch in text)
    return " ".join(text.split())[:500]


def _next_retry_timestamp(attempt_count: int) -> str:
    delay_seconds = min(3600, 60 * (2 ** max(0, attempt_count - 1)))
    return (datetime.now(UTC) + timedelta(seconds=delay_seconds)).isoformat()


def _dedupe(values: list[str]) -> list[str]:
    result: list[str] = []
    seen: set[str] = set()
    for value in values:
        if value not in seen:
            seen.add(value)
            result.append(value)
    return result


def _utc_now() -> str:
    return datetime.now(UTC).isoformat()
