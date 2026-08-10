"""OAuth2 support for Microsoft Graph."""

from __future__ import annotations

import json
import time
import urllib.parse
import urllib.request
from dataclasses import replace
from typing import Any, Protocol

from src.integrations.microsoft365.audit import ExternalAuditService
from src.integrations.microsoft365.models import (
    ExternalAuditEventType,
    GraphCredentials,
    GraphToken,
)


class TokenStorage(Protocol):
    """Protocol for secure token storage implementations."""

    def load_token(self, key: str) -> GraphToken | None:
        """Load a token."""

    def save_token(self, key: str, token: GraphToken) -> None:
        """Save a token."""


class InMemoryTokenStorage:
    """Development token storage.

    Production deployments should replace this with an encrypted vault-backed
    implementation. This class intentionally avoids writing secrets to disk.
    """

    def __init__(self) -> None:
        self._tokens: dict[str, GraphToken] = {}

    def load_token(self, key: str) -> GraphToken | None:
        return self._tokens.get(key)

    def save_token(self, key: str, token: GraphToken) -> None:
        self._tokens[key] = token


class OAuthTransport(Protocol):
    """Transport used for token requests."""

    def post_form(self, url: str, form: dict[str, str], timeout_seconds: int) -> dict[str, Any]:
        """Send a form POST and return decoded JSON."""


class UrllibOAuthTransport:
    """Standard-library OAuth transport."""

    def post_form(self, url: str, form: dict[str, str], timeout_seconds: int) -> dict[str, Any]:
        payload = urllib.parse.urlencode(form).encode("utf-8")
        request = urllib.request.Request(
            url,
            data=payload,
            headers={"Content-Type": "application/x-www-form-urlencoded"},
            method="POST",
        )
        with urllib.request.urlopen(request, timeout=timeout_seconds) as response:
            return json.loads(response.read().decode("utf-8"))


class MicrosoftGraphAuthError(RuntimeError):
    """Raised when Microsoft Graph authentication fails."""


class MicrosoftGraphAuthService:
    """Manage OAuth tokens for Microsoft Graph."""

    def __init__(
        self,
        credentials: GraphCredentials,
        *,
        storage: TokenStorage | None = None,
        transport: OAuthTransport | None = None,
        audit_service: ExternalAuditService | None = None,
        timeout_seconds: int = 30,
    ) -> None:
        self.credentials = credentials
        self.storage = storage or InMemoryTokenStorage()
        self.transport = transport or UrllibOAuthTransport()
        self.audit_service = audit_service
        self.timeout_seconds = timeout_seconds

    def get_access_token(self, *, force_refresh: bool = False) -> GraphToken:
        """Return a non-expired access token, refreshing when needed."""

        key = self._storage_key()
        token = self.storage.load_token(key)
        if token and not force_refresh and not token.is_expired(now=time.time()):
            return token
        if token and token.refresh_token:
            refreshed = self.refresh_token(token.refresh_token)
        else:
            refreshed = self.client_credentials_token()
        self.storage.save_token(key, refreshed)
        return refreshed

    def client_credentials_token(self) -> GraphToken:
        """Acquire an application token using client credentials."""

        if not self.credentials.client_secret:
            raise MicrosoftGraphAuthError("client_secret is required for client credentials.")
        data = self._token_request(
            {
                "client_id": self.credentials.client_id,
                "client_secret": self.credentials.client_secret,
                "scope": " ".join(self.credentials.scopes),
                "grant_type": "client_credentials",
            }
        )
        return self._token_from_response(data)

    def refresh_token(self, refresh_token: str) -> GraphToken:
        """Refresh a delegated token."""

        if not self.credentials.client_secret:
            raise MicrosoftGraphAuthError("client_secret is required for token refresh.")
        data = self._token_request(
            {
                "client_id": self.credentials.client_id,
                "client_secret": self.credentials.client_secret,
                "refresh_token": refresh_token,
                "scope": " ".join(self.credentials.scopes),
                "grant_type": "refresh_token",
            }
        )
        return self._token_from_response(data)

    def _token_request(self, form: dict[str, str]) -> dict[str, Any]:
        url = (
            f"https://login.microsoftonline.com/"
            f"{self.credentials.tenant_id}/oauth2/v2.0/token"
        )
        try:
            data = self.transport.post_form(url, form, self.timeout_seconds)
        except Exception as exc:
            raise MicrosoftGraphAuthError(f"Microsoft token request failed: {exc}") from exc
        if "access_token" not in data:
            raise MicrosoftGraphAuthError("Microsoft token response did not include access_token.")
        if self.audit_service is not None:
            self.audit_service.append(
                ExternalAuditEventType.TOKEN_REFRESHED,
                target="microsoft_identity_platform",
                status="completed",
                payload={"tenant_id": self.credentials.tenant_id, "grant_type": form["grant_type"]},
            )
        return data

    def _token_from_response(self, data: dict[str, Any]) -> GraphToken:
        expires_in = int(data.get("expires_in", 3600))
        scopes = tuple(str(data.get("scope", "")).split()) if data.get("scope") else self.credentials.scopes
        existing = self.storage.load_token(self._storage_key())
        token = GraphToken(
            access_token=str(data["access_token"]),
            token_type=str(data.get("token_type", "Bearer")),
            expires_at=time.time() + expires_in,
            refresh_token=data.get("refresh_token"),
            scopes=scopes,
        )
        if existing and existing.refresh_token and not token.refresh_token:
            token = replace(token, refresh_token=existing.refresh_token)
        return token

    def _storage_key(self) -> str:
        return f"{self.credentials.tenant_id}:{self.credentials.client_id}"
