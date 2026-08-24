"""Lightweight runtime maintenance loops for Gmail Pub/Sub processing."""

from __future__ import annotations

import asyncio
import logging
import os
from dataclasses import dataclass
from datetime import UTC, datetime

from src.integrations.gmail.watch import GmailWatchConfigurationError, GmailWatchService

logger = logging.getLogger(__name__)

DEFAULT_RECOVERY_INTERVAL_SECONDS = 60
DEFAULT_RECOVERY_BATCH_SIZE = 25
DEFAULT_WATCH_RENEW_CHECK_INTERVAL_SECONDS = 3600
DEFAULT_WATCH_RENEW_BEFORE_SECONDS = 86400


@dataclass(frozen=True)
class GmailMaintenanceConfig:
    """Validated runtime maintenance settings."""

    recovery_enabled: bool = True
    recovery_interval_seconds: int = DEFAULT_RECOVERY_INTERVAL_SECONDS
    recovery_batch_size: int = DEFAULT_RECOVERY_BATCH_SIZE
    watch_auto_renew_enabled: bool = True
    watch_renew_check_interval_seconds: int = DEFAULT_WATCH_RENEW_CHECK_INTERVAL_SECONDS
    watch_renew_before_seconds: int = DEFAULT_WATCH_RENEW_BEFORE_SECONDS


class GmailMaintenanceRuntime:
    """Owns cancellable Gmail recovery and watch-renewal tasks."""

    def __init__(
        self,
        *,
        service_factory,
        config: GmailMaintenanceConfig,
    ) -> None:
        self.service_factory = service_factory
        self.config = config
        self._tasks: list[asyncio.Task[None]] = []
        self._stopping = asyncio.Event()
        self._recovery_lock = asyncio.Lock()
        self._renew_lock = asyncio.Lock()
        self.last_recovery_run_at: str | None = None
        self.last_recovery_error: str | None = None
        self.last_renewal_check_at: str | None = None
        self.last_renewal_error: str | None = None

    @classmethod
    def config_from_env(cls) -> GmailMaintenanceConfig:
        """Load validated Gmail maintenance loop configuration."""

        return GmailMaintenanceConfig(
            recovery_enabled=_bool_from_env("GMAIL_PUBSUB_RECOVERY_ENABLED", True),
            recovery_interval_seconds=_int_from_env("GMAIL_PUBSUB_RECOVERY_INTERVAL_SECONDS", 60, 5, 86400),
            recovery_batch_size=_int_from_env("GMAIL_PUBSUB_RECOVERY_BATCH_SIZE", 25, 1, 200),
            watch_auto_renew_enabled=_bool_from_env("GMAIL_WATCH_AUTO_RENEW_ENABLED", True),
            watch_renew_check_interval_seconds=_int_from_env(
                "GMAIL_WATCH_RENEW_CHECK_INTERVAL_SECONDS",
                3600,
                60,
                86400,
            ),
            watch_renew_before_seconds=_int_from_env("GMAIL_WATCH_RENEW_BEFORE_SECONDS", 86400, 60, 604800),
        )

    async def start(self) -> None:
        """Start enabled maintenance loops without blocking API startup."""

        if self._tasks:
            return
        self._stopping.clear()
        if self.config.recovery_enabled:
            self._tasks.append(asyncio.create_task(self._recovery_loop(), name="gmail-pubsub-recovery"))
        if self.config.watch_auto_renew_enabled:
            self._tasks.append(asyncio.create_task(self._watch_renewal_loop(), name="gmail-watch-renewal"))
        if self._tasks:
            logger.info("Started Gmail maintenance runtime tasks=%s", len(self._tasks))

    async def stop(self) -> None:
        """Cancel maintenance loops cleanly."""

        self._stopping.set()
        for task in self._tasks:
            task.cancel()
        if self._tasks:
            await asyncio.gather(*self._tasks, return_exceptions=True)
        self._tasks.clear()

    async def run_recovery_once(self) -> int:
        """Recover pending/retryable notifications once."""

        if self._recovery_lock.locked():
            return 0
        async with self._recovery_lock:
            service: GmailWatchService = self.service_factory()
            recovered = await asyncio.to_thread(
                service.recover_pending_notifications,
                limit=self.config.recovery_batch_size,
            )
            self.last_recovery_run_at = datetime.now(UTC).isoformat()
            self.last_recovery_error = None
            return len(recovered)

    async def run_watch_renewal_once(self) -> bool:
        """Check and renew the Gmail watch once."""

        if self._renew_lock.locked():
            return False
        async with self._renew_lock:
            service: GmailWatchService = self.service_factory()
            await asyncio.to_thread(service.renew_watch_if_needed)
            self.last_renewal_check_at = datetime.now(UTC).isoformat()
            self.last_renewal_error = None
            return True

    async def _recovery_loop(self) -> None:
        while not self._stopping.is_set():
            try:
                await self.run_recovery_once()
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                self.last_recovery_error = _safe_runtime_error(exc)
                logger.warning("Gmail Pub/Sub recovery loop failed safely error_type=%s", type(exc).__name__)
            await self._sleep(self.config.recovery_interval_seconds)

    async def _watch_renewal_loop(self) -> None:
        while not self._stopping.is_set():
            try:
                await self.run_watch_renewal_once()
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                self.last_renewal_error = _safe_runtime_error(exc)
                logger.warning("Gmail watch renewal loop failed safely error_type=%s", type(exc).__name__)
            await self._sleep(self.config.watch_renew_check_interval_seconds)

    async def _sleep(self, seconds: int) -> None:
        try:
            await asyncio.wait_for(self._stopping.wait(), timeout=seconds)
        except TimeoutError:
            return


def _bool_from_env(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    value = raw.strip().lower()
    if value in {"1", "true", "yes", "on"}:
        return True
    if value in {"0", "false", "no", "off"}:
        return False
    raise GmailWatchConfigurationError(f"{name} must be true or false.")


def _int_from_env(name: str, default: int, minimum: int, maximum: int) -> int:
    raw = os.getenv(name, str(default)).strip()
    try:
        value = int(raw)
    except ValueError as exc:
        raise GmailWatchConfigurationError(f"{name} must be an integer between {minimum} and {maximum}.") from exc
    if not minimum <= value <= maximum:
        raise GmailWatchConfigurationError(f"{name} must be between {minimum} and {maximum}.")
    return value


def _safe_runtime_error(exc: Exception) -> str:
    return " ".join(str(exc).split())[:300] or "Gmail maintenance task failed safely."
