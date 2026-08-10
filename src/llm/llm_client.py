"""High-level LLM client for EVA."""

from __future__ import annotations

import logging
import os
from pathlib import Path

from src.rag.models import PromptPackage

from .models import LLMConfig, LLMResponse
from .providers import BaseLLM, create_provider

logger = logging.getLogger(__name__)


class LLMClient:
    """Thin client wrapper around a configured LLM provider."""

    def __init__(self, provider: BaseLLM) -> None:
        self.provider = provider

    @classmethod
    def from_env(cls, env_file: str | Path = ".env") -> "LLMClient":
        """Create an LLM client from environment variables."""

        return cls(create_provider(load_llm_config(env_file)))

    def generate(self, prompt_package: PromptPackage) -> LLMResponse:
        """Generate text from a prepared prompt package."""

        return self.provider.generate(prompt_package)

    def health_check(self) -> bool:
        """Return whether the configured provider is usable."""

        return self.provider.health_check()


def load_llm_config(env_file: str | Path = ".env") -> LLMConfig:
    """Load LLM configuration from ``.env`` and process environment."""

    try:
        from dotenv import load_dotenv
    except ImportError:
        logger.debug("python-dotenv is not installed; using process environment only")
    else:
        load_dotenv(dotenv_path=env_file)

    provider = os.getenv("LLM_PROVIDER", "nvidia")
    api_key = _resolve_api_key()
    return LLMConfig(
        provider=provider,
        base_url=os.getenv("LLM_BASE_URL", "https://integrate.api.nvidia.com/v1"),
        api_key=api_key,
        model=os.getenv("LLM_MODEL", "meta/llama-3.3-70b-instruct"),
        max_tokens=_int_env("ANSWER_MAX_TOKENS", 1200),
        timeout_seconds=_float_env("LLM_TIMEOUT_SECONDS", 120.0),
        max_retries=_int_env("LLM_MAX_RETRIES", 2),
    )


def _resolve_api_key() -> str | None:
    llm_api_key = os.getenv("LLM_API_KEY")
    if llm_api_key and llm_api_key != "${NVIDIA_API_KEY}":
        return llm_api_key
    return os.getenv("NVIDIA_API_KEY")


def _int_env(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, str(default)))
    except ValueError:
        logger.warning("Invalid integer value for %s; using default %s", name, default)
        return default


def _float_env(name: str, default: float) -> float:
    try:
        return float(os.getenv(name, str(default)))
    except ValueError:
        logger.warning("Invalid float value for %s; using default %s", name, default)
        return default
