"""Data models for EVA's GraphRAG retrieval layer.

These models are retrieval-only. They do not contain prompts, generated text,
LangGraph state, or LLM-specific fields.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class RetrievedEntity:
    """A graph entity retrieved as context for a procurement task."""

    entity_id: str
    entity_type: str | None
    source_path: str | None
    raw_data: dict[str, Any]
    relevance_score: float
    match_reasons: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class EvidencePath:
    """A graph path or direct relationship used as retrieval evidence."""

    source_id: str
    target_id: str
    relationship_types: list[str]
    node_ids: list[str]
    length: int
    description: str


@dataclass(frozen=True)
class RetrievalResult:
    """Structured output returned by EVA GraphRAG retrieval methods."""

    query: str
    retrieved_nodes: list[RetrievedEntity]
    relationship_paths: list[EvidencePath]
    supporting_evidence: list[str]
    source_ids: list[str]
    confidence_score: float
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class ContextSection:
    """A grouped section of retrieval context for future prompt assembly."""

    name: str
    title: str
    entities: list[RetrievedEntity]
    source_ids: list[str]
    confidence_score: float
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class ContextPackage:
    """Prompt-ready structured context package without any generated content."""

    query: str
    sections: list[ContextSection]
    evidence_paths: list[EvidencePath]
    supporting_evidence: list[str]
    source_ids: list[str]
    confidence_score: float
    total_entities: int
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class PromptMetadata:
    """Metadata describing a prepared prompt package."""

    version: str
    prompt_type: str
    generated_at: str


@dataclass(frozen=True)
class PromptPackage:
    """Structured prompt payload prepared for a future LLM call."""

    metadata: PromptMetadata
    system_instructions: str
    retrieved_context: str
    evidence: str
    constraints: str
    expected_output_format: str
    full_prompt: str
    source_ids: list[str]
    confidence_score: float
    # Longest answer for this prompt; None keeps the configured default.
    max_tokens: int | None = None
