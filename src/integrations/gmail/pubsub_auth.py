"""Google Pub/Sub authenticated push OIDC verification."""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from typing import Any, Protocol

from src.integrations.gmail.watch import GmailWatchConfigurationError, GmailWatchError

GOOGLE_OIDC_ISSUERS = {"https://accounts.google.com", "accounts.google.com"}


class PubSubOIDCVerifier(Protocol):
    """Verifies one Google OIDC bearer token."""

    def verify(self, token: str, audience: str) -> dict[str, Any]:
        """Return verified token claims or raise a GmailWatchError."""


@dataclass(frozen=True)
class GmailPubSubOIDCConfig:
    """Optional authenticated push verification settings."""

    audience: str | None
    service_account_email: str | None

    @property
    def enabled(self) -> bool:
        return bool(self.audience)


class GooglePubSubOIDCVerifier:
    """Verify Google-signed Pub/Sub push OIDC JWTs using Google's verifier."""

    def verify(self, token: str, audience: str) -> dict[str, Any]:
        try:
            from google.auth.transport import requests as google_requests
            from google.oauth2 import id_token
        except ImportError as exc:
            raise GmailWatchConfigurationError(
                "Google OIDC verification requires google-auth to be installed."
            ) from exc
        try:
            claims = id_token.verify_oauth2_token(
                token,
                google_requests.Request(),
                audience,
            )
        except Exception as exc:
            raise GmailWatchError("Pub/Sub OIDC token could not be verified.") from exc
        if not isinstance(claims, dict):
            raise GmailWatchError("Pub/Sub OIDC token returned malformed claims.")
        return claims


class GmailPubSubOIDCService:
    """Validate Pub/Sub push Authorization headers without logging credentials."""

    def __init__(
        self,
        config: GmailPubSubOIDCConfig,
        verifier: PubSubOIDCVerifier | None = None,
    ) -> None:
        self.config = config
        self.verifier = verifier or GooglePubSubOIDCVerifier()

    @classmethod
    def config_from_env(cls) -> GmailPubSubOIDCConfig:
        """Load OIDC push verification configuration."""

        audience = _optional_safe_value(os.getenv("GMAIL_PUBSUB_OIDC_AUDIENCE"), "GMAIL_PUBSUB_OIDC_AUDIENCE", 500)
        service_account = _optional_safe_email(
            os.getenv("GMAIL_PUBSUB_PUSH_SERVICE_ACCOUNT_EMAIL"),
            "GMAIL_PUBSUB_PUSH_SERVICE_ACCOUNT_EMAIL",
        )
        return GmailPubSubOIDCConfig(audience=audience, service_account_email=service_account)

    def verify_authorization_header(self, authorization: str | None) -> dict[str, Any]:
        """Verify authenticated push headers and return safe claims."""

        if not self.config.enabled:
            raise GmailWatchConfigurationError(
                "Pub/Sub push is refused until GMAIL_PUBSUB_OIDC_AUDIENCE is configured."
            )
        if not authorization or not authorization.startswith("Bearer "):
            raise GmailWatchError("Pub/Sub authenticated push token is required.")
        token = authorization.removeprefix("Bearer ").strip()
        if not token:
            raise GmailWatchError("Pub/Sub authenticated push token is required.")
        try:
            claims = self.verifier.verify(token, self.config.audience or "")
        except GmailWatchConfigurationError:
            raise
        except Exception:
            raise GmailWatchError("Pub/Sub OIDC token could not be verified.") from None
        issuer = str(claims.get("iss") or "")
        if issuer not in GOOGLE_OIDC_ISSUERS:
            raise GmailWatchError("Pub/Sub OIDC token issuer is not trusted.")
        if self.config.service_account_email:
            email = str(claims.get("email") or "").strip().lower()
            if email != self.config.service_account_email.lower():
                raise GmailWatchError("Pub/Sub OIDC token service account did not match configuration.")
        return {
            "issuer": issuer,
            "audience": claims.get("aud"),
            "email": claims.get("email"),
            "subject": claims.get("sub"),
        }


def _optional_safe_value(value: str | None, name: str, maximum: int) -> str | None:
    if value is None or not value.strip():
        return None
    text = value.strip()
    if len(text) > maximum:
        raise GmailWatchConfigurationError(f"{name} must be {maximum} characters or fewer.")
    if re.search(r"[\x00-\x1f\x7f]", text):
        raise GmailWatchConfigurationError(f"{name} must not contain control characters.")
    return text


def _optional_safe_email(value: str | None, name: str) -> str | None:
    text = _optional_safe_value(value, name, 320)
    if text is None:
        return None
    if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", text):
        raise GmailWatchConfigurationError(f"{name} must be a valid service account email.")
    return text
