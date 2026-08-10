"""Models for EVA's LLM integration layer."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class LLMConfig:
    """Configuration used to create an LLM provider."""

    provider: str = "nvidia"
    base_url: str = "https://integrate.api.nvidia.com/v1"
    api_key: str | None = None
    model: str = "meta/llama-3.3-70b-instruct"
    max_tokens: int = 1200
    timeout_seconds: float = 120.0
    max_retries: int = 2


@dataclass(frozen=True)
class LLMResponse:
    """Structured response returned by an LLM provider."""

    generated_text: str
    provider: str
    model: str
    usage: dict[str, Any] = field(default_factory=dict)
    latency: float = 0.0
    timestamp: str = ""
