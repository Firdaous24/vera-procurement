"""LangGraph state definitions for EVA workflows."""

from __future__ import annotations

from typing import TypedDict

from src.llm.models import LLMResponse
from src.rag.models import ContextPackage, PromptPackage, RetrievalResult
from src.services.models import EVAResponse


class EVANeedAnalysisState(TypedDict, total=False):
    """Shared state for the purchasing need analysis workflow."""

    request_id: str
    need_text: str
    operation: str
    retrieval_method: str
    prompt_type: str
    created_at: str
    retrieval_result: RetrievalResult
    context_package: ContextPackage
    prompt_package: PromptPackage
    llm_response: LLMResponse
    eva_response: EVAResponse
    warnings: list[str]


class EVASpecificationGenerationState(TypedDict, total=False):
    """Shared state for the specification generation workflow."""

    request_id: str
    need_text: str
    operation: str
    retrieval_method: str
    prompt_type: str
    created_at: str
    retrieval_result: RetrievalResult
    context_package: ContextPackage
    prompt_package: PromptPackage
    llm_response: LLMResponse
    eva_response: EVAResponse
    warnings: list[str]


class EVASupplierComparisonState(TypedDict, total=False):
    """Shared state for the supplier comparison workflow."""

    request_id: str
    tender_or_need_text: str
    operation: str
    retrieval_method: str
    prompt_type: str
    created_at: str
    retrieval_result: RetrievalResult
    context_package: ContextPackage
    prompt_package: PromptPackage
    llm_response: LLMResponse
    eva_response: EVAResponse
    warnings: list[str]


class EVARecommendationState(TypedDict, total=False):
    """Shared state for the recommendation generation workflow."""

    request_id: str
    tender_or_need_text: str
    operation: str
    retrieval_method: str
    prompt_type: str
    created_at: str
    retrieval_result: RetrievalResult
    context_package: ContextPackage
    prompt_package: PromptPackage
    llm_response: LLMResponse
    eva_response: EVAResponse
    warnings: list[str]
