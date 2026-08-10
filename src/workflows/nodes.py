"""LangGraph nodes for EVA purchasing need analysis."""

from __future__ import annotations

import logging
import uuid
from datetime import UTC, datetime

from src.llm import LLMClient
from src.prompts.prompt_builder import PromptBuilder
from src.rag.context_assembler import RetrievalContextAssembler
from src.rag.graph_retriever import GraphRetriever
from src.services.models import EVARequestMetadata, EVAResponse

from .state import (
    EVARecommendationState,
    EVANeedAnalysisState,
    EVASpecificationGenerationState,
    EVASupplierComparisonState,
)

logger = logging.getLogger(__name__)


class EVANeedAnalysisNodes:
    """Node implementations for the minimal purchasing need workflow."""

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

    def need_intake_node(self, state: EVANeedAnalysisState) -> EVANeedAnalysisState:
        """Validate and initialize workflow state."""

        need_text = state.get("need_text", "")
        if not need_text or not need_text.strip():
            raise ValueError("need_text must not be empty")

        request_id = state.get("request_id") or str(uuid.uuid4())
        created_at = state.get("created_at") or datetime.now(UTC).isoformat()
        logger.info("Workflow need intake request_id=%s", request_id)
        return {
            **state,
            "request_id": request_id,
            "need_text": need_text.strip(),
            "operation": "analyze_purchasing_need",
            "retrieval_method": "retrieve_by_need_text",
            "prompt_type": "purchasing_need_analysis",
            "created_at": created_at,
            "warnings": list(state.get("warnings", [])),
        }

    def retrieval_node(self, state: EVANeedAnalysisState) -> EVANeedAnalysisState:
        """Retrieve graph context for the purchasing need."""

        logger.info("Workflow retrieval request_id=%s", state["request_id"])
        retrieval_result = self.graph_retriever.retrieve_by_need_text(state["need_text"])
        return {**state, "retrieval_result": retrieval_result}

    def context_assembly_node(self, state: EVANeedAnalysisState) -> EVANeedAnalysisState:
        """Assemble retrieved graph records into a context package."""

        logger.info("Workflow context assembly request_id=%s", state["request_id"])
        context_package = self.context_assembler.assemble(
            state["retrieval_result"],
            max_entities=self.max_context_entities,
        )
        return {**state, "context_package": context_package}

    def prompt_building_node(self, state: EVANeedAnalysisState) -> EVANeedAnalysisState:
        """Build the purchasing need analysis prompt."""

        logger.info("Workflow prompt building request_id=%s", state["request_id"])
        prompt_package = self.prompt_builder.build_prompt(
            state["context_package"],
            state["prompt_type"],
        )
        return {**state, "prompt_package": prompt_package}

    def llm_generation_node(self, state: EVANeedAnalysisState) -> EVANeedAnalysisState:
        """Generate the LLM response for the prompt."""

        logger.info("Workflow LLM generation request_id=%s", state["request_id"])
        llm_response = self.llm_client.generate(state["prompt_package"])
        return {**state, "llm_response": llm_response}

    def response_formatting_node(self, state: EVANeedAnalysisState) -> EVANeedAnalysisState:
        """Format workflow output as an EVAResponse."""

        logger.info("Workflow response formatting request_id=%s", state["request_id"])
        context_package = state["context_package"]
        retrieval_result = state["retrieval_result"]
        prompt_package = state["prompt_package"]
        llm_response = state["llm_response"]

        warnings = list(state.get("warnings", []))
        if context_package.confidence_score == 0:
            warnings.append("No relevant retrieval context was found.")
        if not context_package.source_ids:
            warnings.append("No source IDs are available for traceability.")

        eva_response = EVAResponse(
            metadata=EVARequestMetadata(
                request_id=state["request_id"],
                operation=state["operation"],
                created_at=state["created_at"],
                input_text=state["need_text"],
                retrieval_method=state["retrieval_method"],
                prompt_type=state["prompt_type"],
            ),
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
                "workflow": "purchasing_need_analysis",
            },
        )
        return {**state, "eva_response": eva_response, "warnings": warnings}


class EVASpecificationGenerationNodes(EVANeedAnalysisNodes):
    """Node implementations for the minimal specification generation workflow."""

    def need_intake_node(
        self, state: EVASpecificationGenerationState
    ) -> EVASpecificationGenerationState:
        """Validate and initialize specification workflow state."""

        need_text = state.get("need_text", "")
        if not need_text or not need_text.strip():
            raise ValueError("need_text must not be empty")

        request_id = state.get("request_id") or str(uuid.uuid4())
        created_at = state.get("created_at") or datetime.now(UTC).isoformat()
        logger.info("Specification workflow need intake request_id=%s", request_id)
        return {
            **state,
            "request_id": request_id,
            "need_text": need_text.strip(),
            "operation": "generate_specification_draft",
            "retrieval_method": "retrieve_complete_procurement_context",
            "prompt_type": "specification_generation",
            "created_at": created_at,
            "warnings": list(state.get("warnings", [])),
        }

    def retrieval_node(
        self, state: EVASpecificationGenerationState
    ) -> EVASpecificationGenerationState:
        """Retrieve complete procurement context for specification generation."""

        logger.info("Specification workflow retrieval request_id=%s", state["request_id"])
        retrieval_result = self.graph_retriever.retrieve_complete_procurement_context(
            state["need_text"]
        )
        return {**state, "retrieval_result": retrieval_result}

    def specification_prompt_node(
        self, state: EVASpecificationGenerationState
    ) -> EVASpecificationGenerationState:
        """Build the specification generation prompt."""

        logger.info(
            "Specification workflow prompt building request_id=%s",
            state["request_id"],
        )
        prompt_package = self.prompt_builder.build_prompt(
            state["context_package"],
            state["prompt_type"],
        )
        return {**state, "prompt_package": prompt_package}

    def response_formatting_node(
        self, state: EVASpecificationGenerationState
    ) -> EVASpecificationGenerationState:
        """Format specification workflow output as an EVAResponse."""

        state = super().response_formatting_node(state)  # type: ignore[arg-type]
        response = state["eva_response"]
        state["eva_response"] = EVAResponse(
            metadata=response.metadata,
            generated_text=response.generated_text,
            llm_response=response.llm_response,
            context_package=response.context_package,
            prompt_package=response.prompt_package,
            source_ids=response.source_ids,
            confidence_score=response.confidence_score,
            warnings=response.warnings,
            metadata_extra={
                **response.metadata_extra,
                "workflow": "specification_generation",
            },
        )
        return state


class EVASupplierComparisonNodes(EVANeedAnalysisNodes):
    """Node implementations for the minimal supplier comparison workflow."""

    def tender_context_node(
        self, state: EVASupplierComparisonState
    ) -> EVASupplierComparisonState:
        """Validate and initialize supplier comparison workflow state."""

        tender_text = state.get("tender_or_need_text", "")
        if not tender_text or not tender_text.strip():
            raise ValueError("tender_or_need_text must not be empty")

        request_id = state.get("request_id") or str(uuid.uuid4())
        created_at = state.get("created_at") or datetime.now(UTC).isoformat()
        logger.info("Supplier comparison workflow intake request_id=%s", request_id)
        return {
            **state,
            "request_id": request_id,
            "tender_or_need_text": tender_text.strip(),
            "operation": "compare_suppliers",
            "retrieval_method": "retrieve_complete_procurement_context",
            "prompt_type": "supplier_comparison",
            "created_at": created_at,
            "warnings": list(state.get("warnings", [])),
        }

    def supplier_response_retrieval_node(
        self, state: EVASupplierComparisonState
    ) -> EVASupplierComparisonState:
        """Retrieve supplier, tender, response, and evaluation context."""

        logger.info(
            "Supplier comparison workflow retrieval request_id=%s",
            state["request_id"],
        )
        retrieval_result = self.graph_retriever.retrieve_complete_procurement_context(
            state["tender_or_need_text"]
        )
        return {**state, "retrieval_result": retrieval_result}

    def supplier_comparison_prompt_node(
        self, state: EVASupplierComparisonState
    ) -> EVASupplierComparisonState:
        """Build the supplier comparison prompt."""

        logger.info(
            "Supplier comparison workflow prompt building request_id=%s",
            state["request_id"],
        )
        prompt_package = self.prompt_builder.build_prompt(
            state["context_package"],
            state["prompt_type"],
        )
        return {**state, "prompt_package": prompt_package}

    def response_formatting_node(
        self, state: EVASupplierComparisonState
    ) -> EVASupplierComparisonState:
        """Format supplier comparison workflow output as an EVAResponse."""

        logger.info(
            "Supplier comparison workflow response formatting request_id=%s",
            state["request_id"],
        )
        context_package = state["context_package"]
        retrieval_result = state["retrieval_result"]
        prompt_package = state["prompt_package"]
        llm_response = state["llm_response"]

        warnings = list(state.get("warnings", []))
        if context_package.confidence_score == 0:
            warnings.append("No relevant retrieval context was found.")
        if not context_package.source_ids:
            warnings.append("No source IDs are available for traceability.")

        eva_response = EVAResponse(
            metadata=EVARequestMetadata(
                request_id=state["request_id"],
                operation=state["operation"],
                created_at=state["created_at"],
                input_text=state["tender_or_need_text"],
                retrieval_method=state["retrieval_method"],
                prompt_type=state["prompt_type"],
            ),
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
                "workflow": "supplier_comparison",
            },
        )
        return {**state, "eva_response": eva_response, "warnings": warnings}


class EVARecommendationNodes(EVANeedAnalysisNodes):
    """Node implementations for the minimal recommendation generation workflow."""

    def recommendation_context_node(
        self, state: EVARecommendationState
    ) -> EVARecommendationState:
        """Validate and initialize recommendation workflow state."""

        tender_text = state.get("tender_or_need_text", "")
        if not tender_text or not tender_text.strip():
            raise ValueError("tender_or_need_text must not be empty")

        request_id = state.get("request_id") or str(uuid.uuid4())
        created_at = state.get("created_at") or datetime.now(UTC).isoformat()
        logger.info("Recommendation workflow intake request_id=%s", request_id)
        return {
            **state,
            "request_id": request_id,
            "tender_or_need_text": tender_text.strip(),
            "operation": "generate_recommendation",
            "retrieval_method": "retrieve_complete_procurement_context",
            "prompt_type": "recommendation_generation",
            "created_at": created_at,
            "warnings": list(state.get("warnings", [])),
        }

    def recommendation_retrieval_node(
        self, state: EVARecommendationState
    ) -> EVARecommendationState:
        """Retrieve tender, supplier response, evaluation, and decision context."""

        logger.info(
            "Recommendation workflow retrieval request_id=%s",
            state["request_id"],
        )
        retrieval_result = self.graph_retriever.retrieve_complete_procurement_context(
            state["tender_or_need_text"]
        )
        return {**state, "retrieval_result": retrieval_result}

    def recommendation_prompt_node(
        self, state: EVARecommendationState
    ) -> EVARecommendationState:
        """Build the recommendation generation prompt."""

        logger.info(
            "Recommendation workflow prompt building request_id=%s",
            state["request_id"],
        )
        prompt_package = self.prompt_builder.build_prompt(
            state["context_package"],
            state["prompt_type"],
        )
        return {**state, "prompt_package": prompt_package}

    def response_formatting_node(
        self, state: EVARecommendationState
    ) -> EVARecommendationState:
        """Format recommendation workflow output as an EVAResponse."""

        logger.info(
            "Recommendation workflow response formatting request_id=%s",
            state["request_id"],
        )
        context_package = state["context_package"]
        retrieval_result = state["retrieval_result"]
        prompt_package = state["prompt_package"]
        llm_response = state["llm_response"]

        warnings = list(state.get("warnings", []))
        if context_package.confidence_score == 0:
            warnings.append("No relevant retrieval context was found.")
        if not context_package.source_ids:
            warnings.append("No source IDs are available for traceability.")

        eva_response = EVAResponse(
            metadata=EVARequestMetadata(
                request_id=state["request_id"],
                operation=state["operation"],
                created_at=state["created_at"],
                input_text=state["tender_or_need_text"],
                retrieval_method=state["retrieval_method"],
                prompt_type=state["prompt_type"],
            ),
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
                "workflow": "recommendation_generation",
            },
        )
        return {**state, "eva_response": eva_response, "warnings": warnings}
