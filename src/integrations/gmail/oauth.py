"""Gmail OAuth authorization-code flow support."""

from __future__ import annotations

import hashlib
import json
import logging
import os
import secrets
import urllib.parse
import urllib.request
from datetime import UTC, datetime, timedelta
from typing import Any, Protocol

from src.integrations.gmail.models import (
    GMAIL_READONLY_SCOPE,
    GmailOAuthToken,
    GoogleOAuthCredentials,
    GoogleOAuthState,
    GoogleOAuthTokenResponse,
)

logger = logging.getLogger(__name__)

GOOGLE_AUTHORIZATION_ENDPOINT = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN_ENDPOINT = "https://oauth2.googleapis.com/token"
DEFAULT_GMAIL_OAUTH_STATE_TTL_MINUTES = 30
MIN_GMAIL_OAUTH_STATE_TTL_MINUTES = 1
MAX_GMAIL_OAUTH_STATE_TTL_MINUTES = 60


class GmailOAuthError(RuntimeError):
    """Raised when Gmail OAuth cannot be completed safely."""


class GmailOAuthConfigurationError(GmailOAuthError):
    """Raised when Gmail OAuth environment configuration is invalid."""


class GmailOAuthStateRepository(Protocol):
    """Persistence contract for OAuth state challenges."""

    def save_state(self, state: GoogleOAuthState) -> GoogleOAuthState:
        """Persist an OAuth state challenge."""

    def get_state_by_hash(self, state_hash: str) -> GoogleOAuthState | None:
        """Return a state challenge by hashed state."""

    def mark_state_used(self, state_hash: str, used_at: str) -> GoogleOAuthState:
        """Mark a state challenge as used."""


class GmailOAuthTokenRepository(Protocol):
    """Persistence contract for Gmail OAuth tokens."""

    def save_token(self, token: GmailOAuthToken) -> GmailOAuthToken:
        """Persist a Gmail refresh token."""

    def get_latest_token(self) -> GmailOAuthToken | None:
        """Return the latest stored Gmail token."""


class OAuthTokenTransport(Protocol):
    """Transport used for OAuth token exchange."""

    def post_form(self, url: str, form: dict[str, str], timeout_seconds: int) -> dict[str, Any]:
        """Send a form POST and return decoded JSON."""


class UrllibOAuthTokenTransport:
    """Standard-library HTTP transport for OAuth token requests."""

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


class GmailOAuthService:
    """Build Gmail OAuth URLs, validate state, and exchange codes for tokens."""

    def __init__(
        self,
        credentials: GoogleOAuthCredentials,
        state_repository: GmailOAuthStateRepository,
        token_repository: GmailOAuthTokenRepository,
        *,
        transport: OAuthTokenTransport | None = None,
        timeout_seconds: int = 30,
        state_ttl_minutes: int = DEFAULT_GMAIL_OAUTH_STATE_TTL_MINUTES,
    ) -> None:
        self.credentials = credentials
        self.state_repository = state_repository
        self.token_repository = token_repository
        self.transport = transport or UrllibOAuthTokenTransport()
        self.timeout_seconds = timeout_seconds
        self.state_ttl_minutes = state_ttl_minutes

    @classmethod
    def credentials_from_env(cls) -> GoogleOAuthCredentials:
        """Load Gmail OAuth credentials from environment variables."""

        values = {
            "GOOGLE_CLIENT_ID": os.getenv("GOOGLE_CLIENT_ID", "").strip(),
            "GOOGLE_CLIENT_SECRET": os.getenv("GOOGLE_CLIENT_SECRET", "").strip(),
            "GMAIL_OAUTH_REDIRECT_URI": os.getenv("GMAIL_OAUTH_REDIRECT_URI", "").strip(),
        }
        missing = [key for key, value in values.items() if not value]
        if missing:
            raise GmailOAuthConfigurationError(
                "Missing Gmail OAuth configuration variable(s): "
                + ", ".join(missing)
            )
        redirect_uri = values["GMAIL_OAUTH_REDIRECT_URI"]
        parsed_redirect = urllib.parse.urlparse(redirect_uri)
        if parsed_redirect.scheme not in {"http", "https"} or not parsed_redirect.netloc:
            raise GmailOAuthConfigurationError(
                "GMAIL_OAUTH_REDIRECT_URI must be an absolute http or https URL."
            )
        return GoogleOAuthCredentials(
            client_id=values["GOOGLE_CLIENT_ID"],
            client_secret=values["GOOGLE_CLIENT_SECRET"],
            redirect_uri=redirect_uri,
        )

    @classmethod
    def state_ttl_minutes_from_env(cls) -> int:
        """Load and validate the OAuth state TTL from environment variables."""

        raw_value = os.getenv(
            "GMAIL_OAUTH_STATE_TTL_MINUTES",
            str(DEFAULT_GMAIL_OAUTH_STATE_TTL_MINUTES),
        ).strip()
        try:
            value = int(raw_value)
        except ValueError as exc:
            raise GmailOAuthConfigurationError(
                "GMAIL_OAUTH_STATE_TTL_MINUTES must be an integer between "
                f"{MIN_GMAIL_OAUTH_STATE_TTL_MINUTES} and "
                f"{MAX_GMAIL_OAUTH_STATE_TTL_MINUTES}."
            ) from exc
        if not (
            MIN_GMAIL_OAUTH_STATE_TTL_MINUTES
            <= value
            <= MAX_GMAIL_OAUTH_STATE_TTL_MINUTES
        ):
            raise GmailOAuthConfigurationError(
                "GMAIL_OAUTH_STATE_TTL_MINUTES must be between "
                f"{MIN_GMAIL_OAUTH_STATE_TTL_MINUTES} and "
                f"{MAX_GMAIL_OAUTH_STATE_TTL_MINUTES}."
            )
        return value

    def authorization_url(self) -> tuple[str, str]:
        """Create a Google OAuth authorization URL and persist a state challenge."""

        state = secrets.token_urlsafe(32)
        state_hash = hash_oauth_state(state)
        now = _utc_now()
        expires_at = _datetime_to_iso(
            datetime.now(UTC) + timedelta(minutes=self.state_ttl_minutes)
        )
        saved_state = self.state_repository.save_state(
            GoogleOAuthState(
                state_id=secrets.token_urlsafe(16),
                state_hash=state_hash,
                created_at=now,
                expires_at=expires_at,
            )
        )
        logger.warning(
            "Gmail OAuth authorize state generated state_hash=%s "
            "created_at=%s expires_at=%s state_id=%s database_path=%s",
            state_hash,
            saved_state.created_at,
            saved_state.expires_at,
            saved_state.state_id,
            _repository_database_path(self.state_repository),
        )
        params = {
            "client_id": self.credentials.client_id,
            "redirect_uri": self.credentials.redirect_uri,
            "response_type": "code",
            "scope": " ".join(self.credentials.scopes),
            "access_type": "offline",
            "prompt": "consent",
            "state": state,
            "include_granted_scopes": "true",
        }
        return (
            f"{GOOGLE_AUTHORIZATION_ENDPOINT}?{urllib.parse.urlencode(params)}",
            state,
        )

    def handle_callback(self, code: str, state: str) -> GmailOAuthToken:
        """Validate state, exchange authorization code, and persist refresh token."""

        if not code.strip():
            raise GmailOAuthError("OAuth authorization code is required.")
        self.validate_state(state)
        token_response = self.exchange_code(code)
        if not token_response.refresh_token:
            raise GmailOAuthError(
                "Google token response did not include a refresh_token. "
                "Ensure access_type=offline and prompt=consent are used."
            )
        now = _utc_now()
        token = self.token_repository.save_token(
            GmailOAuthToken(
                token_id=secrets.token_urlsafe(16),
                refresh_token=token_response.refresh_token,
                scope=token_response.scope,
                token_type=token_response.token_type,
                created_at=now,
                updated_at=now,
                metadata={
                    "expires_in": token_response.expires_in,
                    "scope": token_response.scope,
                },
            )
        )
        self.state_repository.mark_state_used(hash_oauth_state(state), now)
        logger.info("Stored Gmail OAuth credential metadata token_id=%s", token.token_id)
        return token

    def validate_state(self, state: str) -> GoogleOAuthState:
        """Validate an OAuth state value without exposing it in logs."""

        if not state.strip():
            raise GmailOAuthError("OAuth state is required.")
        state_hash = hash_oauth_state(state)
        stored = self.state_repository.get_state_by_hash(state_hash)
        current_time = datetime.now(UTC)
        expired = (
            _parse_iso(stored.expires_at) < current_time
            if stored is not None
            else None
        )
        logger.warning(
            "Gmail OAuth callback state received state_hash=%s "
            "lookup_result=%s state_id=%s created_at=%s expires_at=%s "
            "current_at=%s expired=%s used_at=%s database_path=%s",
            state_hash,
            "found" if stored is not None else "missing",
            stored.state_id if stored is not None else None,
            stored.created_at if stored is not None else None,
            stored.expires_at if stored is not None else None,
            _datetime_to_iso(current_time),
            expired,
            stored.used_at if stored is not None else None,
            _repository_database_path(self.state_repository),
        )
        if stored is None:
            raise GmailOAuthError("Invalid OAuth state.")
        if stored.used_at is not None:
            raise GmailOAuthError("OAuth state has already been used.")
        if expired:
            raise GmailOAuthError("OAuth state has expired.")
        return stored

    def exchange_code(self, code: str) -> GoogleOAuthTokenResponse:
        """Exchange an authorization code for Google OAuth tokens."""

        form = {
            "client_id": self.credentials.client_id,
            "client_secret": self.credentials.client_secret,
            "code": code,
            "grant_type": "authorization_code",
            "redirect_uri": self.credentials.redirect_uri,
        }
        try:
            data = self.transport.post_form(
                GOOGLE_TOKEN_ENDPOINT,
                form,
                self.timeout_seconds,
            )
        except Exception as exc:
            raise GmailOAuthError(f"Google OAuth token exchange failed: {exc}") from exc
        if "access_token" not in data:
            raise GmailOAuthError("Google OAuth token response did not include access_token.")
        return GoogleOAuthTokenResponse(
            access_token=str(data["access_token"]),
            refresh_token=data.get("refresh_token"),
            scope=str(data.get("scope", GMAIL_READONLY_SCOPE)),
            token_type=str(data.get("token_type", "Bearer")),
            expires_in=int(data["expires_in"]) if data.get("expires_in") is not None else None,
            raw_response=dict(data),
        )


def hash_oauth_state(state: str) -> str:
    """Hash OAuth state before persistence."""

    return hashlib.sha256(state.encode("utf-8")).hexdigest()


def _utc_now() -> str:
    return _datetime_to_iso(datetime.now(UTC))


def _datetime_to_iso(value: datetime) -> str:
    return value.astimezone(UTC).isoformat()


def _parse_iso(value: str) -> datetime:
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC)


def _repository_database_path(repository: Any) -> str | None:
    database = getattr(repository, "database", None)
    database_path = getattr(database, "database_path", None)
    return str(database_path) if database_path is not None else None
