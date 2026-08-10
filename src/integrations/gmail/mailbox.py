"""Read-only Gmail mailbox access for EVA."""

from __future__ import annotations

import json
import logging
import socket
import base64
import binascii
import email.utils
import os
import re
import urllib.parse
import urllib.error
import urllib.request
from datetime import UTC, datetime
from json import JSONDecodeError
from typing import Any, Protocol

from src.integrations.gmail.models import (
    GmailAttachmentDownload,
    GmailAttachmentMetadata,
    GmailFullMessage,
    GMAIL_READONLY_SCOPE,
    GmailInboxResult,
    GmailMessageReference,
    GmailMessageSummary,
    GmailOAuthToken,
    GoogleOAuthCredentials,
    GoogleOAuthTokenResponse,
)
from src.integrations.gmail.oauth import (
    GOOGLE_TOKEN_ENDPOINT,
    GmailOAuthTokenRepository,
    OAuthTokenTransport,
    UrllibOAuthTokenTransport,
)

logger = logging.getLogger(__name__)

GMAIL_API_BASE_URL = "https://gmail.googleapis.com/gmail/v1"
DEFAULT_GMAIL_MAX_ATTACHMENT_SIZE_MB = 15
MIN_GMAIL_MAX_ATTACHMENT_SIZE_MB = 1
MAX_GMAIL_MAX_ATTACHMENT_SIZE_MB = 25


class GmailMailboxError(RuntimeError):
    """Raised when Gmail mailbox access cannot be completed."""


class GmailMailboxConfigurationError(GmailMailboxError):
    """Raised when Gmail mailbox configuration is invalid."""


class GmailAPITransport(Protocol):
    """Transport used for Gmail API GET requests."""

    def get_json(
        self,
        url: str,
        headers: dict[str, str],
        timeout_seconds: int,
    ) -> dict[str, Any]:
        """Execute an authenticated GET request and return decoded JSON."""


class UrllibGmailAPITransport:
    """Standard-library transport for Gmail API requests."""

    def get_json(
        self,
        url: str,
        headers: dict[str, str],
        timeout_seconds: int,
    ) -> dict[str, Any]:
        request = urllib.request.Request(url, headers=headers, method="GET")
        with urllib.request.urlopen(request, timeout=timeout_seconds) as response:
            return json.loads(response.read().decode("utf-8"))


class GmailMailboxRepository(Protocol):
    """Repository-style abstraction over Gmail mailbox metadata reads."""

    def list_messages(
        self,
        access_token: str,
        *,
        limit: int,
        query: str | None = None,
    ) -> list[GmailMessageReference]:
        """Return Gmail message references."""

    def list_message_page(
        self,
        access_token: str,
        *,
        limit: int,
        query: str | None = None,
        page_token: str | None = None,
    ) -> tuple[list[GmailMessageReference], str | None]:
        """Return one Gmail message-reference page and the next page token."""

    def get_message(
        self,
        access_token: str,
        message_id: str,
    ) -> GmailMessageSummary:
        """Return Gmail message metadata."""

    def get_full_message(
        self,
        access_token: str,
        message_id: str,
    ) -> GmailFullMessage:
        """Return parsed Gmail message content."""

    def get_attachment(
        self,
        access_token: str,
        message_id: str,
        attachment_id: str,
    ) -> dict[str, Any]:
        """Return Gmail attachment payload metadata from Gmail API."""


class GmailAPIMailboxRepository:
    """Gmail API implementation of read-only mailbox access."""

    def __init__(
        self,
        *,
        base_url: str = GMAIL_API_BASE_URL,
        transport: GmailAPITransport | None = None,
        timeout_seconds: int = 30,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.transport = transport or UrllibGmailAPITransport()
        self.timeout_seconds = timeout_seconds

    def list_messages(
        self,
        access_token: str,
        *,
        limit: int,
        query: str | None = None,
    ) -> list[GmailMessageReference]:
        references, _next_page_token = self.list_message_page(
            access_token,
            limit=limit,
            query=query,
            page_token=None,
        )
        return references

    def list_message_page(
        self,
        access_token: str,
        *,
        limit: int,
        query: str | None = None,
        page_token: str | None = None,
    ) -> tuple[list[GmailMessageReference], str | None]:
        query_params = {
            "maxResults": str(limit),
            "labelIds": "INBOX",
        }
        if query:
            query_params["q"] = query
        if page_token:
            query_params["pageToken"] = page_token
        params = urllib.parse.urlencode(query_params)
        url = f"{self.base_url}/users/me/messages?{params}"
        data = self._get_json(url, access_token)
        messages = data.get("messages", [])
        if messages is None:
            messages = []
        if not isinstance(messages, list):
            raise GmailMailboxError("Gmail returned a malformed message list.")
        references: list[GmailMessageReference] = []
        for item in messages:
            if not isinstance(item, dict):
                continue
            message_id = item.get("id")
            if not isinstance(message_id, str) or not message_id.strip():
                continue
            thread_id = item.get("threadId")
            references.append(
                GmailMessageReference(
                    message_id=message_id,
                    thread_id=thread_id if isinstance(thread_id, str) else None,
                )
            )
        next_page_token = data.get("nextPageToken")
        if next_page_token is not None and not isinstance(next_page_token, str):
            raise GmailMailboxError("Gmail returned a malformed page token.")
        return references, next_page_token

    def get_message(
        self,
        access_token: str,
        message_id: str,
    ) -> GmailMessageSummary:
        query = urllib.parse.urlencode(
            [
                ("format", "metadata"),
                ("metadataHeaders", "From"),
                ("metadataHeaders", "Subject"),
                ("metadataHeaders", "Date"),
            ]
        )
        url = f"{self.base_url}/users/me/messages/{urllib.parse.quote(message_id)}?{query}"
        data = self._get_json(url, access_token)
        headers = _headers_by_name(data)
        thread_id = data.get("threadId")
        return GmailMessageSummary(
            message_id=str(data.get("id", message_id)),
            thread_id=thread_id if isinstance(thread_id, str) else None,
            sender=headers.get("from", ""),
            subject=headers.get("subject", ""),
            received_date=_received_date(data, headers),
            snippet=str(data.get("snippet", "")),
        )

    def get_full_message(
        self,
        access_token: str,
        message_id: str,
    ) -> GmailFullMessage:
        query = urllib.parse.urlencode({"format": "full"})
        url = f"{self.base_url}/users/me/messages/{urllib.parse.quote(message_id)}?{query}"
        data = self._get_json(url, access_token)
        return _parse_full_message(data, fallback_message_id=message_id)

    def get_attachment(
        self,
        access_token: str,
        message_id: str,
        attachment_id: str,
    ) -> dict[str, Any]:
        url = (
            f"{self.base_url}/users/me/messages/{urllib.parse.quote(message_id)}"
            f"/attachments/{urllib.parse.quote(attachment_id)}"
        )
        return self._get_json(url, access_token)

    def _get_json(self, url: str, access_token: str) -> dict[str, Any]:
        try:
            data = self.transport.get_json(
                url,
                _authorization_headers(access_token),
                self.timeout_seconds,
            )
        except urllib.error.HTTPError as exc:
            raise GmailMailboxError(_safe_http_error_message(exc.code)) from exc
        except (urllib.error.URLError, TimeoutError, socket.timeout) as exc:
            raise GmailMailboxError(
                "Gmail API is temporarily unreachable. Try again later."
            ) from exc
        except (JSONDecodeError, UnicodeDecodeError) as exc:
            raise GmailMailboxError(
                "Gmail returned an unreadable response. Try again later."
            ) from exc
        if not isinstance(data, dict):
            raise GmailMailboxError("Gmail returned a malformed response.")
        return data


class GmailMailboxService:
    """Read Gmail inbox metadata using EVA's stored delegated OAuth token."""

    def __init__(
        self,
        credentials: GoogleOAuthCredentials,
        token_repository: GmailOAuthTokenRepository,
        mailbox_repository: GmailMailboxRepository,
        *,
        token_transport: OAuthTokenTransport | None = None,
        timeout_seconds: int = 30,
        max_attachment_size_mb: int = DEFAULT_GMAIL_MAX_ATTACHMENT_SIZE_MB,
    ) -> None:
        self.credentials = credentials
        self.token_repository = token_repository
        self.mailbox_repository = mailbox_repository
        self.token_transport = token_transport or UrllibOAuthTokenTransport()
        self.timeout_seconds = timeout_seconds
        self.max_attachment_size_bytes = max_attachment_size_mb * 1024 * 1024

    @classmethod
    def from_repositories(
        cls,
        credentials: GoogleOAuthCredentials,
        token_repository: GmailOAuthTokenRepository,
        *,
        timeout_seconds: int = 30,
    ) -> "GmailMailboxService":
        """Create a service backed by the live Gmail API repository."""

        return cls(
            credentials,
            token_repository,
            GmailAPIMailboxRepository(timeout_seconds=timeout_seconds),
            timeout_seconds=timeout_seconds,
        )

    @classmethod
    def max_attachment_size_mb_from_env(cls) -> int:
        """Load and validate Gmail attachment size limit from environment."""

        raw_value = os.getenv(
            "GMAIL_MAX_ATTACHMENT_SIZE_MB",
            str(DEFAULT_GMAIL_MAX_ATTACHMENT_SIZE_MB),
        ).strip()
        try:
            value = int(raw_value)
        except ValueError as exc:
            raise GmailMailboxConfigurationError(
                "GMAIL_MAX_ATTACHMENT_SIZE_MB must be an integer between "
                f"{MIN_GMAIL_MAX_ATTACHMENT_SIZE_MB} and "
                f"{MAX_GMAIL_MAX_ATTACHMENT_SIZE_MB}."
            ) from exc
        if not (
            MIN_GMAIL_MAX_ATTACHMENT_SIZE_MB
            <= value
            <= MAX_GMAIL_MAX_ATTACHMENT_SIZE_MB
        ):
            raise GmailMailboxConfigurationError(
                "GMAIL_MAX_ATTACHMENT_SIZE_MB must be between "
                f"{MIN_GMAIL_MAX_ATTACHMENT_SIZE_MB} and "
                f"{MAX_GMAIL_MAX_ATTACHMENT_SIZE_MB}."
            )
        return value

    def get_inbox(self, *, limit: int = 10, query: str | None = None) -> GmailInboxResult:
        """Return recent Gmail inbox message metadata."""

        if limit < 1 or limit > 100:
            raise GmailMailboxError("Gmail inbox limit must be between 1 and 100.")
        access_token = self.refresh_access_token()
        references = self._list_references(access_token, limit=limit, query=query)
        messages = [
            self.mailbox_repository.get_message(access_token, reference.message_id)
            for reference in references
        ]
        logger.info("Read Gmail inbox metadata message_count=%s", len(messages))
        return GmailInboxResult(messages=messages)

    def _list_references(
        self,
        access_token: str,
        *,
        limit: int,
        query: str | None,
    ) -> list[GmailMessageReference]:
        list_page = getattr(self.mailbox_repository, "list_message_page", None)
        if callable(list_page):
            references: list[GmailMessageReference] = []
            seen_message_ids: set[str] = set()
            seen_page_tokens: set[str] = set()
            page_token: str | None = None
            while len(references) < limit:
                remaining = limit - len(references)
                page_references, next_page_token = list_page(
                    access_token,
                    limit=remaining,
                    query=query,
                    page_token=page_token,
                )
                for reference in page_references:
                    if reference.message_id in seen_message_ids:
                        continue
                    seen_message_ids.add(reference.message_id)
                    references.append(reference)
                    if len(references) >= limit:
                        break
                if not next_page_token:
                    break
                if next_page_token in seen_page_tokens:
                    raise GmailMailboxError("Gmail returned a repeated page token.")
                seen_page_tokens.add(next_page_token)
                page_token = next_page_token
            return references
        try:
            return self.mailbox_repository.list_messages(
                access_token,
                limit=limit,
                query=query,
            )
        except TypeError:
            if query:
                raise
            return self.mailbox_repository.list_messages(access_token, limit=limit)

    def get_full_message(self, message_id: str) -> GmailFullMessage:
        """Return parsed content for one Gmail message."""

        if not message_id.strip():
            raise GmailMailboxError("Gmail message ID is required.")
        access_token = self.refresh_access_token()
        message = self.mailbox_repository.get_full_message(access_token, message_id)
        logger.info("Read Gmail full message metadata message_id=%s", message.message_id)
        return message

    def get_message_metadata(self, message_id: str) -> GmailMessageSummary:
        """Return one Gmail message metadata record without full MIME content."""

        if not message_id.strip():
            raise GmailMailboxError("Gmail message ID is required.")
        access_token = self.refresh_access_token()
        message = self.mailbox_repository.get_message(access_token, message_id)
        logger.info("Read Gmail message metadata message_id=%s", message.message_id)
        return message

    def download_attachment(
        self,
        message_id: str,
        attachment_id: str,
    ) -> GmailAttachmentDownload:
        """Download one Gmail attachment after matching message metadata."""

        if not message_id.strip():
            raise GmailMailboxError("Gmail message ID is required.")
        if not attachment_id.strip():
            raise GmailMailboxError("Gmail attachment ID is required.")
        access_token = self.refresh_access_token()
        message = self.mailbox_repository.get_full_message(access_token, message_id)
        attachment = _find_attachment_metadata(message, attachment_id)
        if attachment is None:
            raise GmailMailboxError("Gmail attachment was not found in the message metadata.")
        if not attachment.attachment_id:
            raise GmailMailboxError("Gmail attachment metadata does not contain a valid attachment ID.")
        if (
            attachment.estimated_size is not None
            and attachment.estimated_size > self.max_attachment_size_bytes
        ):
            raise GmailMailboxError("Gmail attachment exceeds the configured size limit.")
        payload = self.mailbox_repository.get_attachment(
            access_token,
            message_id,
            attachment_id,
        )
        content = _decode_attachment_payload(payload)
        if not content:
            raise GmailMailboxError("Gmail attachment data is empty.")
        if len(content) > self.max_attachment_size_bytes:
            raise GmailMailboxError("Gmail attachment exceeds the configured size limit.")
        filename = _safe_attachment_filename(attachment.filename, attachment_id)
        logger.info(
            "Downloaded Gmail attachment metadata message_id=%s attachment_id=%s size_bytes=%s",
            message.message_id,
            attachment_id,
            len(content),
        )
        return GmailAttachmentDownload(
            message_id=message.message_id,
            attachment_id=attachment_id,
            filename=filename,
            mime_type=_safe_media_type(attachment.mime_type),
            content=content,
            size_bytes=len(content),
        )

    def refresh_access_token(self) -> str:
        """Refresh a short-lived Gmail access token from the stored refresh token."""

        stored_token = self.token_repository.get_latest_token()
        if stored_token is None:
            raise GmailMailboxError(
                "Gmail OAuth authorization is required before reading the inbox."
            )
        token_response = self._refresh_token(stored_token)
        return token_response.access_token

    def _refresh_token(self, stored_token: GmailOAuthToken) -> GoogleOAuthTokenResponse:
        form = {
            "client_id": self.credentials.client_id,
            "client_secret": self.credentials.client_secret,
            "refresh_token": stored_token.refresh_token,
            "grant_type": "refresh_token",
        }
        try:
            data = self.token_transport.post_form(
                GOOGLE_TOKEN_ENDPOINT,
                form,
                self.timeout_seconds,
            )
        except Exception as exc:
            raise GmailMailboxError(
                "Gmail access token refresh failed. Reconnect Gmail OAuth or try again later."
            ) from exc
        if "access_token" not in data:
            raise GmailMailboxError("Google token response did not include access_token.")
        logger.info("Refreshed Gmail access credential token_id=%s", stored_token.token_id)
        return GoogleOAuthTokenResponse(
            access_token=str(data["access_token"]),
            refresh_token=data.get("refresh_token"),
            scope=str(data.get("scope", stored_token.scope or GMAIL_READONLY_SCOPE)),
            token_type=str(data.get("token_type", stored_token.token_type or "Bearer")),
            expires_in=int(data["expires_in"]) if data.get("expires_in") is not None else None,
            raw_response=dict(data),
        )


def gmail_message_summary_to_dict(message: GmailMessageSummary) -> dict[str, Any]:
    """Serialize Gmail message metadata for API responses."""

    return {
        "message_id": message.message_id,
        "thread_id": message.thread_id,
        "sender": message.sender,
        "subject": message.subject,
        "received_date": message.received_date,
        "snippet": message.snippet,
    }


def gmail_inbox_result_to_dict(result: GmailInboxResult) -> dict[str, Any]:
    """Serialize Gmail inbox metadata for API responses."""

    return {
        "messages": [
            gmail_message_summary_to_dict(message)
            for message in result.messages
        ],
        "count": len(result.messages),
    }


def gmail_attachment_metadata_to_dict(
    attachment: GmailAttachmentMetadata,
) -> dict[str, Any]:
    """Serialize Gmail attachment metadata without attachment content."""

    return {
        "attachment_id": attachment.attachment_id,
        "filename": attachment.filename,
        "mime_type": attachment.mime_type,
        "estimated_size": attachment.estimated_size,
    }


def gmail_full_message_to_dict(message: GmailFullMessage) -> dict[str, Any]:
    """Serialize a full Gmail message without credential or raw payload data."""

    return {
        "message_id": message.message_id,
        "thread_id": message.thread_id,
        "sender": message.sender,
        "recipients": list(message.recipients),
        "cc": list(message.cc),
        "subject": message.subject,
        "received_date": message.received_date,
        "snippet": message.snippet,
        "plain_text_body": message.plain_text_body,
        "html_body": message.html_body,
        "attachments": [
            gmail_attachment_metadata_to_dict(attachment)
            for attachment in message.attachments
        ],
    }


def gmail_attachment_content_disposition(download: GmailAttachmentDownload) -> str:
    """Return a safe Content-Disposition header value."""

    quoted = urllib.parse.quote(download.filename)
    return f'attachment; filename="{download.filename}"; filename*=UTF-8\'\'{quoted}'


def _authorization_headers(access_token: str) -> dict[str, str]:
    return {
        "Authorization": f"Bearer {access_token}",
        "Accept": "application/json",
    }


def _headers_by_name(message: dict[str, Any]) -> dict[str, str]:
    headers = message.get("headers")
    if headers is None:
        payload = message.get("payload") or {}
        if not isinstance(payload, dict):
            return {}
        headers = payload.get("headers") or []
    if not isinstance(headers, list):
        return {}
    return {
        str(header.get("name", "")).lower(): str(header.get("value", ""))
        for header in headers
        if isinstance(header, dict)
        if header.get("name")
    }


def _received_date(message: dict[str, Any], headers: dict[str, str]) -> str:
    internal_date = message.get("internalDate")
    if internal_date is not None:
        try:
            timestamp = int(str(internal_date)) / 1000
            return datetime.fromtimestamp(timestamp, tz=UTC).isoformat()
        except ValueError:
            pass
    return headers.get("date", "")


def _safe_http_error_message(status_code: int) -> str:
    if status_code in {401, 403}:
        return "Gmail authorization failed. Reconnect Gmail OAuth and try again."
    if status_code == 404:
        return "Gmail message was not found."
    if status_code == 429:
        return "Gmail rate limit reached. Try again later."
    if status_code >= 500:
        return "Gmail API is temporarily unavailable. Try again later."
    return f"Gmail API request failed with status {status_code}."


def _find_attachment_metadata(
    message: GmailFullMessage,
    attachment_id: str,
) -> GmailAttachmentMetadata | None:
    return next(
        (
            attachment
            for attachment in message.attachments
            if attachment.attachment_id == attachment_id
        ),
        None,
    )


def _decode_attachment_payload(payload: dict[str, Any]) -> bytes:
    data = payload.get("data")
    if not isinstance(data, str):
        raise GmailMailboxError("Gmail returned a malformed attachment payload.")
    if not data.strip():
        raise GmailMailboxError("Gmail attachment data is empty.")
    padding = "=" * (-len(data) % 4)
    try:
        return base64.b64decode(
            (data + padding).encode("ascii"),
            altchars=b"-_",
            validate=True,
        )
    except (binascii.Error, ValueError) as exc:
        raise GmailMailboxError("Gmail returned invalid encoded attachment content.") from exc


def _safe_attachment_filename(filename: str, attachment_id: str) -> str:
    basename = filename.replace("\\", "/").rsplit("/", 1)[-1].strip()
    sanitized = re.sub(r"[^A-Za-z0-9._-]+", "_", basename).strip("._ ")
    if not sanitized:
        sanitized = f"gmail-attachment-{_safe_filename_token(attachment_id)}"
    return sanitized[:180]


def _safe_filename_token(value: str) -> str:
    sanitized = re.sub(r"[^A-Za-z0-9_-]+", "_", value).strip("_")
    return sanitized or "download"


def _safe_media_type(value: str) -> str:
    candidate = str(value or "").strip().lower()
    if not candidate:
        return "application/octet-stream"
    if any(character in candidate for character in ("\r", "\n", '"', "'", "\\")):
        return "application/octet-stream"
    if ";" in candidate:
        return "application/octet-stream"
    if not re.fullmatch(r"[a-z0-9][a-z0-9!#$&^_.+-]*/[a-z0-9][a-z0-9!#$&^_.+-]*", candidate):
        return "application/octet-stream"
    return candidate


def _parse_full_message(
    message: dict[str, Any],
    *,
    fallback_message_id: str,
) -> GmailFullMessage:
    headers = _headers_by_name(message)
    payload = message.get("payload") or {}
    if not isinstance(payload, dict):
        raise GmailMailboxError("Gmail returned a malformed MIME payload.")
    parsed = _parse_mime_part(payload)
    thread_id = message.get("threadId")
    return GmailFullMessage(
        message_id=str(message.get("id", fallback_message_id)),
        thread_id=thread_id if isinstance(thread_id, str) else None,
        sender=headers.get("from", ""),
        recipients=_split_address_header(headers.get("to", "")),
        cc=_split_address_header(headers.get("cc", "")),
        subject=headers.get("subject", ""),
        received_date=_received_date(message, headers),
        snippet=str(message.get("snippet", "")),
        plain_text_body="\n".join(parsed["plain_text"]),
        html_body="\n".join(parsed["html"]),
        attachments=parsed["attachments"],
    )


def _parse_mime_part(part: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(part, dict):
        raise GmailMailboxError("Gmail returned a malformed MIME part.")
    result: dict[str, Any] = {
        "plain_text": [],
        "html": [],
        "attachments": [],
    }
    mime_type = str(part.get("mimeType", "")).lower()
    filename = str(part.get("filename", "") or "")
    body = part.get("body") or {}
    if not isinstance(body, dict):
        raise GmailMailboxError("Gmail returned a malformed MIME body.")

    if _is_attachment_part(part, body, filename):
        result["attachments"].append(
            GmailAttachmentMetadata(
                attachment_id=(
                    str(body["attachmentId"])
                    if isinstance(body.get("attachmentId"), str)
                    else None
                ),
                filename=filename,
                mime_type=mime_type or "application/octet-stream",
                estimated_size=_safe_int(body.get("size")),
            )
        )
        return result

    if mime_type == "text/plain" and body.get("data"):
        result["plain_text"].append(_decode_body_data(str(body["data"])))
    elif mime_type == "text/html" and body.get("data"):
        result["html"].append(_decode_body_data(str(body["data"])))

    parts = part.get("parts") or []
    if parts:
        if not isinstance(parts, list):
            raise GmailMailboxError("Gmail returned malformed MIME child parts.")
        for child in parts:
            child_result = _parse_mime_part(child)
            result["plain_text"].extend(child_result["plain_text"])
            result["html"].extend(child_result["html"])
            result["attachments"].extend(child_result["attachments"])
    return result


def _decode_body_data(value: str) -> str:
    padding = "=" * (-len(value) % 4)
    try:
        return base64.b64decode(
            (value + padding).encode("ascii"),
            altchars=b"-_",
            validate=True,
        ).decode("utf-8")
    except (binascii.Error, UnicodeDecodeError, ValueError) as exc:
        raise GmailMailboxError("Gmail returned invalid encoded message content.") from exc


def _split_address_header(value: str) -> list[str]:
    addresses = email.utils.getaddresses([value])
    return [
        address.strip() if address.strip() else name.strip()
        for name, address in addresses
        if address.strip() or name.strip()
    ]


def _safe_int(value: Any) -> int | None:
    if value is None:
        return None
    try:
        return int(str(value))
    except ValueError:
        return None


def _is_attachment_part(
    part: dict[str, Any],
    body: dict[str, Any],
    filename: str,
) -> bool:
    if filename:
        return True
    if body.get("attachmentId"):
        return True
    headers = _headers_by_name(part)
    content_disposition = headers.get("content-disposition", "").lower()
    return "attachment" in content_disposition
