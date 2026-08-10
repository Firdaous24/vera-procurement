"""End-to-end EVA service orchestration.

This service connects retrieval, context assembly, prompt preparation, and LLM
generation. It does not implement LangGraph, FastAPI, UI behavior, or file
generation.
"""

from __future__ import annotations

import logging
import uuid
from datetime import UTC, datetime
from typing import Callable

from src.llm import LLMClient
from src.prompts.prompt_builder import PromptBuilder
from src.rag.context_assembler import RetrievalContextAssembler
from src.rag.graph_retriever import GraphRetriever
from src.rag.models import RetrievalResult

from .models import EVARequestMetadata, EVAResponse

logger = logging.getLogger(__name__)


class EVAService:
    """Application service that orchestrates EVA's implemented components."""

    def __init__(
        self,
        *,
        graph_retriever: GraphRetriever,
        context_assembler: RetrievalContextAssembler | None = None,
        prompt_builder: PromptBuilder | None = None,
        llm_client: LLMClient,
        max_context_entities: int = 50,
    ) -> None:
        self.graph_retriever = graph_retriever
        self.context_assembler = context_assembler or RetrievalContextAssembler()
        self.prompt_builder = prompt_builder or PromptBuilder()
        self.llm_client = llm_client
        self.max_context_entities = max_context_entities

    def analyze_purchasing_need(self, need_text: str) -> EVAResponse:
        """Analyze a purchasing need using retrieved KB context."""

        return self._run_pipeline(
            input_text=need_text,
            operation="analyze_purchasing_need",
            prompt_type="purchasing_need_analysis",
            retrieval_method="retrieve_by_need_text",
            retrieval_fn=self.graph_retriever.retrieve_by_need_text,
        )

    def generate_specification_draft(self, need_text: str) -> EVAResponse:
        """Prepare an LLM response for a future specification draft."""

        return self._run_pipeline(
            input_text=need_text,
            operation="generate_specification_draft",
            prompt_type="specification_generation",
            retrieval_method="retrieve_complete_procurement_context",
            retrieval_fn=self.graph_retriever.retrieve_complete_procurement_context,
        )

    def compare_suppliers(self, tender_or_need_text: str) -> EVAResponse:
        """Compare suppliers for a tender or purchasing need text."""

        return self._run_pipeline(
            input_text=tender_or_need_text,
            operation="compare_suppliers",
            prompt_type="supplier_comparison",
            retrieval_method="retrieve_complete_procurement_context",
            retrieval_fn=self.graph_retriever.retrieve_complete_procurement_context,
        )

    def generate_recommendation(self, tender_or_need_text: str) -> EVAResponse:
        """Generate a decision-support recommendation response."""

        return self._run_pipeline(
            input_text=tender_or_need_text,
            operation="generate_recommendation",
            prompt_type="recommendation_generation",
            retrieval_method="retrieve_complete_procurement_context",
            retrieval_fn=self.graph_retriever.retrieve_complete_procurement_context,
        )

    def _run_pipeline(
        self,
        *,
        input_text: str,
        operation: str,
        prompt_type: str,
        retrieval_method: str,
        retrieval_fn: Callable[[str], RetrievalResult],
    ) -> EVAResponse:
        if not input_text or not input_text.strip():
            raise ValueError("input_text must not be empty")

        request_id = str(uuid.uuid4())
        logger.info(
            "Starting EVA service operation=%s request_id=%s",
            operation,
            request_id,
        )

        retrieval_result = retrieval_fn(input_text)
        context_package = self.context_assembler.assemble(
            retrieval_result,
            max_entities=self.max_context_entities,
        )
        prompt_package = self.prompt_builder.build_prompt(
            context_package,
            prompt_type,
        )
        llm_response = self.llm_client.generate(prompt_package)

        warnings = []
        if context_package.confidence_score == 0:
            warnings.append("No relevant retrieval context was found.")
        if not context_package.source_ids:
            warnings.append("No source IDs are available for traceability.")

        metadata = EVARequestMetadata(
            request_id=request_id,
            operation=operation,
            created_at=datetime.now(UTC).isoformat(),
            input_text=input_text,
            retrieval_method=retrieval_method,
            prompt_type=prompt_type,
        )

        logger.info(
            "Completed EVA service operation=%s request_id=%s sources=%s",
            operation,
            request_id,
            len(context_package.source_ids),
        )

        return EVAResponse(
            metadata=metadata,
            generated_text=llm_response.generated_text,
            llm_response=llm_response,
            context_package=context_package,
            prompt_package=prompt_package,
            source_ids=list(context_package.source_ids),
            confidence_score=context_package.confidence_score,
            warnings=warnings,
            metadata_extra={
                "retrieval_confidence": retrieval_result.confidence_score,
                "prompt_version": prompt_package.metadata.version,
                "llm_provider": llm_response.provider,
                "llm_model": llm_response.model,
            },
        )
