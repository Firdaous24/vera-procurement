"""Protections applied to every request, before any route."""

from __future__ import annotations

from starlette.types import ASGIApp, Message, Receive, Scope, Send

MAX_BODY_BYTES = 10 * 1024 * 1024
# These routes answer callers who have not signed in.
MAX_PUBLIC_BODY_BYTES = 256 * 1024
PUBLIC_PATHS = frozenset(
    {
        "/auth/login",
        "/integrations/gmail/pubsub/notifications",
        "/integrations/microsoft365/graph/notifications",
    }
)
HEADERS = (
    (b"x-content-type-options", b"nosniff"),
    (b"x-frame-options", b"DENY"),
    (b"referrer-policy", b"no-referrer"),
)


class _BodyTooLargeError(Exception):
    pass


class RequestProtectionMiddleware:
    """Refuse bodies that are too large and add the usual security headers."""

    def __init__(self, app: ASGIApp) -> None:
        self._app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self._app(scope, receive, send)
            return
        limit = MAX_PUBLIC_BODY_BYTES if scope["path"] in PUBLIC_PATHS else MAX_BODY_BYTES
        started = False

        async def protected_send(message: Message) -> None:
            nonlocal started
            if message["type"] == "http.response.start":
                started = True
                known = {name.lower() for name, _value in message.get("headers", [])}
                message = {
                    **message,
                    "headers": [
                        *message.get("headers", []),
                        *(header for header in HEADERS if header[0] not in known),
                    ],
                }
            await send(message)

        declared = dict(scope["headers"]).get(b"content-length", b"0")
        if declared.isdigit() and int(declared) > limit:
            await _refuse(protected_send)
            return
        received = 0
        too_large = False

        async def counted_receive() -> Message:
            # The declared length may be missing or wrong: count what really arrives.
            nonlocal received, too_large
            message = await receive()
            received += len(message.get("body", b""))
            if received > limit:
                too_large = True
                raise _BodyTooLargeError
            return message

        async def guarded_send(message: Message) -> None:
            if not too_large:
                await protected_send(message)

        try:
            await self._app(scope, counted_receive, guarded_send)
        except Exception:
            if not too_large:
                raise
        if too_large and not started:
            await _refuse(protected_send)


async def _refuse(send: Send) -> None:
    body = b'{"detail":"Request is too large."}'
    await send(
        {
            "type": "http.response.start",
            "status": 413,
            "headers": [
                (b"content-type", b"application/json"),
                (b"content-length", str(len(body)).encode()),
            ],
        }
    )
    await send({"type": "http.response.body", "body": body})
