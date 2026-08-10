"""Service-level models for EVA orchestration."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from src.llm.models import LLMResponse
from src.rag.models import ContextPackage, PromptPackage


@dataclass(frozen=True)
class EVARequestMetadata:
    """Metadata describing an EVA service request."""

    request_id: str
    operation: str
    created_at: str
    input_text: str
    retrieval_method: str
    prompt_type: str


@dataclass(frozen=True)
class EVAResponse:
    """Structured response returned by EVA service methods."""

    metadata: EVARequestMetadata
    generated_text: str
    llm_response: LLMResponse
    context_package: ContextPackage
    prompt_package: PromptPackage
    source_ids: list[str]
    confidence_score: float
    warnings: list[str] = field(default_factory=list)
    metadata_extra: dict[str, Any] = field(default_factory=dict)
