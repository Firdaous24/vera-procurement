"""LLM provider abstractions for EVA.

NVIDIA is the primary provider and uses an OpenAI-compatible API surface.
Future providers such as Groq and Ollama are represented by the same interface.
"""

from __future__ import annotations

import logging
import time
from abc import ABC, abstractmethod
from datetime import UTC, datetime
from typing import Any

from src.rag.models import PromptPackage

from .models import LLMConfig, LLMResponse

logger = logging.getLogger(__name__)


class LLMProviderError(RuntimeError):
    """Raised when an LLM provider cannot complete a request."""


class LLMTimeoutError(LLMProviderError):
    """Raised when an LLM provider request times out after retries."""


class BaseLLM(ABC):
    """Base interface for EVA LLM providers."""

    @abstractmethod
    def generate(self, prompt_package: PromptPackage) -> LLMResponse:
        """Generate text for a prepared prompt package."""

    @abstractmethod
    def health_check(self) -> bool:
        """Return whether the provider is configured and reachable enough to use."""


class NvidiaLLMProvider(BaseLLM):
    """NVIDIA API provider using an OpenAI-compatible client style."""

    provider_name = "nvidia"

    def __init__(self, config: LLMConfig, client: Any | None = None) -> None:
        self.config = config
        self._client = client

    def generate(self, prompt_package: PromptPackage) -> LLMResponse:
        """Call the NVIDIA OpenAI-compatible chat completions endpoint."""

        self._ensure_configured()
        client = self._get_client()
        messages = [
            {"role": "system", "content": prompt_package.system_instructions},
            {"role": "user", "content": prompt_package.full_prompt},
        ]

        logger.info(
            "Generating LLM response provider=%s model=%s prompt_type=%s",
            self.provider_name,
            self.config.model,
            prompt_package.metadata.prompt_type,
        )

        last_error: Exception | None = None
        for attempt in range(self.config.max_retries + 1):
            start = time.perf_counter()
            try:
                response = client.chat.completions.create(
                    model=self.config.model,
                    messages=messages,
                    max_tokens=prompt_package.max_tokens or self.config.max_tokens,
                    temperature=0.2,
                )
                latency = round(time.perf_counter() - start, 3)
                return LLMResponse(
                    generated_text=_extract_generated_text(response),
                    provider=self.provider_name,
                    model=self.config.model,
                    usage=_extract_usage(response),
                    latency=latency,
                    timestamp=datetime.now(UTC).isoformat(),
                )
            except Exception as exc:  # pragma: no cover - exact SDK errors vary
                last_error = exc
                logger.warning(
                    "LLM generation attempt %s/%s failed for provider=%s model=%s: %s",
                    attempt + 1,
                    self.config.max_retries + 1,
                    self.provider_name,
                    self.config.model,
                    exc.__class__.__name__,
                )
                if attempt >= self.config.max_retries:
                    break
                time.sleep(min(2**attempt, 5))

        if _is_timeout_error(last_error):
            raise LLMTimeoutError(
                "LLM provider request timed out after retries. "
                "Increase LLM_TIMEOUT_SECONDS or try again later."
            ) from last_error
        raise LLMProviderError("LLM generation failed after retries") from last_error

    def health_check(self) -> bool:
        """Check whether required NVIDIA provider settings are present."""

        try:
            self._ensure_configured()
        except LLMProviderError:
            return False
        return True

    def _ensure_configured(self) -> None:
        if not self.config.api_key:
            raise LLMProviderError("Missing LLM API key")
        if not self.config.base_url:
            raise LLMProviderError("Missing LLM base URL")
        if not self.config.model:
            raise LLMProviderError("Missing LLM model")

    def _get_client(self) -> Any:
        if self._client is not None:
            return self._client

        try:
            from openai import OpenAI
        except ImportError as exc:  # pragma: no cover - environment dependent
            raise LLMProviderError(
                "The openai package is required for NVIDIA LLM integration"
            ) from exc

        self._client = OpenAI(
            api_key=self.config.api_key,
            base_url=self.config.base_url,
            timeout=self.config.timeout_seconds,
            max_retries=0,
        )
        return self._client


class UnsupportedLLMProvider(BaseLLM):
    """Placeholder provider for configured but not-yet-implemented providers."""

    def __init__(self, provider_name: str) -> None:
        self.provider_name = provider_name

    def generate(self, prompt_package: PromptPackage) -> LLMResponse:
        raise LLMProviderError(
            f"Provider {self.provider_name!r} is not implemented yet"
        )

    def health_check(self) -> bool:
        return False


class MockLLMProvider(BaseLLM):
    """Deterministic provider used by tests and local dry runs."""

    def __init__(
        self,
        response_text: str = "Mock VERA response",
        provider: str = "mock",
        model: str = "mock-model",
    ) -> None:
        self.response_text = response_text
        self.provider = provider
        self.model = model
        self.calls: list[PromptPackage] = []

    def generate(self, prompt_package: PromptPackage) -> LLMResponse:
        self.calls.append(prompt_package)
        return LLMResponse(
            generated_text=self.response_text,
            provider=self.provider,
            model=self.model,
            usage={"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0},
            latency=0.0,
            timestamp=datetime.now(UTC).isoformat(),
        )

    def health_check(self) -> bool:
        return True


def create_provider(config: LLMConfig, client: Any | None = None) -> BaseLLM:
    """Create an LLM provider from configuration."""

    provider = config.provider.lower()
    if provider == "nvidia":
        return NvidiaLLMProvider(config, client=client)
    if provider in {"groq", "ollama"}:
        return UnsupportedLLMProvider(provider)
    raise LLMProviderError(f"Unknown LLM provider: {config.provider}")


def _extract_generated_text(response: Any) -> str:
    if isinstance(response, dict):
        return response["choices"][0]["message"]["content"] or ""
    return response.choices[0].message.content or ""


def _extract_usage(response: Any) -> dict[str, Any]:
    usage = response.get("usage") if isinstance(response, dict) else getattr(response, "usage", None)
    if usage is None:
        return {}
    if isinstance(usage, dict):
        return dict(usage)
    if hasattr(usage, "model_dump"):
        return dict(usage.model_dump())
    if hasattr(usage, "__dict__"):
        return dict(usage.__dict__)
    return {}


def _is_timeout_error(error: Exception | None) -> bool:
    if error is None:
        return False
    error_name = error.__class__.__name__.lower()
    return "timeout" in error_name or "timed out" in str(error).lower()
