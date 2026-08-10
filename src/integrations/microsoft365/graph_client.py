"""Microsoft Graph client abstraction."""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Protocol

from src.integrations.microsoft365.auth import MicrosoftGraphAuthService
from src.integrations.microsoft365.models import GraphRequest, GraphResponse


class MicrosoftGraphError(RuntimeError):
    """Raised when Microsoft Graph returns an unrecoverable error."""

    def __init__(self, message: str, *, status_code: int | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code


class MicrosoftGraphRateLimitError(MicrosoftGraphError):
    """Raised when Graph remains rate limited after retries."""


class GraphTransport(Protocol):
    """Transport protocol for Graph API requests."""

    def send(
        self,
        *,
        method: str,
        url: str,
        headers: dict[str, str],
        json_body: dict[str, Any] | None,
        binary_body: bytes | None,
        timeout_seconds: int,
    ) -> GraphResponse:
        """Send a Graph API request."""


class UrllibGraphTransport:
    """Standard-library Microsoft Graph transport."""

    def send(
        self,
        *,
        method: str,
        url: str,
        headers: dict[str, str],
        json_body: dict[str, Any] | None,
        binary_body: bytes | None,
        timeout_seconds: int,
    ) -> GraphResponse:
        body: bytes | None = binary_body
        request_headers = dict(headers)
        if json_body is not None:
            body = json.dumps(json_body).encode("utf-8")
            request_headers.setdefault("Content-Type", "application/json")
        request = urllib.request.Request(
            url,
            data=body,
            headers=request_headers,
            method=method.upper(),
        )
        try:
            with urllib.request.urlopen(request, timeout=timeout_seconds) as response:
                text = response.read().decode("utf-8")
                data = json.loads(text) if text else None
                return GraphResponse(
                    status_code=response.status,
                    data=data,
                    headers=dict(response.headers.items()),
                    text=text,
                )
        except urllib.error.HTTPError as exc:
            text = exc.read().decode("utf-8")
            data: dict[str, Any] | list[Any] | None
            try:
                data = json.loads(text)
            except json.JSONDecodeError:
                data = None
            return GraphResponse(
                status_code=exc.code,
                data=data,
                headers=dict(exc.headers.items()),
                text=text,
            )


class MicrosoftGraphClient:
    """Small OpenAPI-independent Graph client with retry handling."""

    def __init__(
        self,
        auth_service: MicrosoftGraphAuthService,
        *,
        transport: GraphTransport | None = None,
        base_url: str = "https://graph.microsoft.com/v1.0",
        timeout_seconds: int = 30,
        max_retries: int = 3,
        retry_backoff_seconds: float = 0.2,
    ) -> None:
        self.auth_service = auth_service
        self.transport = transport or UrllibGraphTransport()
        self.base_url = base_url.rstrip("/")
        self.timeout_seconds = timeout_seconds
        self.max_retries = max_retries
        self.retry_backoff_seconds = retry_backoff_seconds

    def request(self, request: GraphRequest) -> GraphResponse:
        """Send a Graph request with auth, retry, and rate-limit handling."""

        token = self.auth_service.get_access_token()
        headers = {
            "Authorization": f"{token.token_type} {token.access_token}",
            "Accept": "application/json",
            **request.headers,
        }
        if request.content_type:
            headers["Content-Type"] = request.content_type
        url = self._url_for(request.path, request.query)
        last_response: GraphResponse | None = None
        for attempt in range(self.max_retries + 1):
            response = self.transport.send(
                method=request.method,
                url=url,
                headers=headers,
                json_body=request.json_body,
                binary_body=request.binary_body,
                timeout_seconds=self.timeout_seconds,
            )
            last_response = response
            if response.status_code == 401 and attempt == 0:
                token = self.auth_service.get_access_token(force_refresh=True)
                headers["Authorization"] = f"{token.token_type} {token.access_token}"
                continue
            if response.status_code in {429, 503, 504}:
                if attempt >= self.max_retries:
                    break
                time.sleep(self._retry_delay(response, attempt))
                continue
            if response.status_code >= 400:
                raise MicrosoftGraphError(
                    f"Microsoft Graph request failed with status {response.status_code}: {response.text}",
                    status_code=response.status_code,
                )
            return response
        if last_response and last_response.status_code == 429:
            raise MicrosoftGraphRateLimitError(
                "Microsoft Graph rate limit persisted after retries.",
                status_code=last_response.status_code,
            )
        raise MicrosoftGraphError(
            f"Microsoft Graph request failed after retries with status {last_response.status_code if last_response else 'unknown'}.",
            status_code=last_response.status_code if last_response else None,
        )

    def _url_for(self, path: str, query: dict[str, str]) -> str:
        normalized = path if path.startswith("/") else f"/{path}"
        url = f"{self.base_url}{normalized}"
        if query:
            url = f"{url}?{urllib.parse.urlencode(query)}"
        return url

    def _retry_delay(self, response: GraphResponse, attempt: int) -> float:
        retry_after = response.headers.get("Retry-After") or response.headers.get("retry-after")
        if retry_after:
            try:
                return min(float(retry_after), 5.0)
            except ValueError:
                pass
        return self.retry_backoff_seconds * (2**attempt)
