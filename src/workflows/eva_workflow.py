"""Minimal LangGraph workflow for EVA purchasing need analysis."""

from __future__ import annotations

import logging
from typing import Any

from langgraph.graph import END, StateGraph

from src.llm import LLMClient
from src.prompts.prompt_builder import PromptBuilder
from src.rag.context_assembler import RetrievalContextAssembler
from src.rag.graph_retriever import GraphRetriever
from src.services.models import EVAResponse

from .nodes import (
    EVARecommendationNodes,
    EVANeedAnalysisNodes,
    EVASpecificationGenerationNodes,
    EVASupplierComparisonNodes,
)
from .state import (
    EVARecommendationState,
    EVANeedAnalysisState,
    EVASpecificationGenerationState,
    EVASupplierComparisonState,
)

logger = logging.getLogger(__name__)


class EVAPurchasingNeedWorkflow:
    """LangGraph workflow for analyzing a purchasing need."""

    def __init__(
        self,
        *,
        graph_retriever: GraphRetriever,
        context_assembler: RetrievalContextAssembler | None = None,
        prompt_builder: PromptBuilder | None = None,
        llm_client: LLMClient,
        max_context_entities: int = 50,
    ) -> None:
        self.nodes = EVANeedAnalysisNodes(
            graph_retriever=graph_retriever,
            context_assembler=context_assembler,
            prompt_builder=prompt_builder,
            llm_client=llm_client,
            max_context_entities=max_context_entities,
        )
        self.graph = self._build_graph()

    def analyze_purchasing_need(self, need_text: str) -> EVAResponse:
        """Run the purchasing need analysis workflow."""

        final_state = self.invoke({"need_text": need_text})
        return final_state["eva_response"]

    def invoke(self, state: EVANeedAnalysisState) -> EVANeedAnalysisState:
        """Invoke the compiled LangGraph workflow and return final state."""

        logger.info("Invoking EVA purchasing need workflow")
        return self.graph.invoke(state)

    def _build_graph(self) -> Any:
        workflow = StateGraph(EVANeedAnalysisState)
        workflow.add_node("need_intake_node", self.nodes.need_intake_node)
        workflow.add_node("retrieval_node", self.nodes.retrieval_node)
        workflow.add_node("context_assembly_node", self.nodes.context_assembly_node)
        workflow.add_node("prompt_building_node", self.nodes.prompt_building_node)
        workflow.add_node("llm_generation_node", self.nodes.llm_generation_node)
        workflow.add_node("response_formatting_node", self.nodes.response_formatting_node)

        workflow.set_entry_point("need_intake_node")
        workflow.add_edge("need_intake_node", "retrieval_node")
        workflow.add_edge("retrieval_node", "context_assembly_node")
        workflow.add_edge("context_assembly_node", "prompt_building_node")
        workflow.add_edge("prompt_building_node", "llm_generation_node")
        workflow.add_edge("llm_generation_node", "response_formatting_node")
        workflow.add_edge("response_formatting_node", END)
        return workflow.compile()


class EVASpecificationGenerationWorkflow:
    """LangGraph workflow for specification generation support."""

    def __init__(
        self,
        *,
        graph_retriever: GraphRetriever,
        context_assembler: RetrievalContextAssembler | None = None,
        prompt_builder: PromptBuilder | None = None,
        llm_client: LLMClient,
        max_context_entities: int = 50,
    ) -> None:
        self.nodes = EVASpecificationGenerationNodes(
            graph_retriever=graph_retriever,
            context_assembler=context_assembler,
            prompt_builder=prompt_builder,
            llm_client=llm_client,
            max_context_entities=max_context_entities,
        )
        self.graph = self._build_graph()

    def generate_specification_draft(self, need_text: str) -> EVAResponse:
        """Run the specification generation workflow."""

        final_state = self.invoke({"need_text": need_text})
        return final_state["eva_response"]

    def invoke(
        self, state: EVASpecificationGenerationState
    ) -> EVASpecificationGenerationState:
        """Invoke the compiled LangGraph workflow and return final state."""

        logger.info("Invoking EVA specification generation workflow")
        return self.graph.invoke(state)

    def _build_graph(self) -> Any:
        workflow = StateGraph(EVASpecificationGenerationState)
        workflow.add_node("need_intake_node", self.nodes.need_intake_node)
        workflow.add_node("retrieval_node", self.nodes.retrieval_node)
        workflow.add_node("context_assembly_node", self.nodes.context_assembly_node)
        workflow.add_node("specification_prompt_node", self.nodes.specification_prompt_node)
        workflow.add_node("llm_generation_node", self.nodes.llm_generation_node)
        workflow.add_node("response_formatting_node", self.nodes.response_formatting_node)

        workflow.set_entry_point("need_intake_node")
        workflow.add_edge("need_intake_node", "retrieval_node")
        workflow.add_edge("retrieval_node", "context_assembly_node")
        workflow.add_edge("context_assembly_node", "specification_prompt_node")
        workflow.add_edge("specification_prompt_node", "llm_generation_node")
        workflow.add_edge("llm_generation_node", "response_formatting_node")
        workflow.add_edge("response_formatting_node", END)
        return workflow.compile()


class EVASupplierComparisonWorkflow:
    """LangGraph workflow for supplier comparison support."""

    def __init__(
        self,
        *,
        graph_retriever: GraphRetriever,
        context_assembler: RetrievalContextAssembler | None = None,
        prompt_builder: PromptBuilder | None = None,
        llm_client: LLMClient,
        max_context_entities: int = 50,
    ) -> None:
        self.nodes = EVASupplierComparisonNodes(
            graph_retriever=graph_retriever,
            context_assembler=context_assembler,
            prompt_builder=prompt_builder,
            llm_client=llm_client,
            max_context_entities=max_context_entities,
        )
        self.graph = self._build_graph()

    def compare_suppliers(self, tender_or_need_text: str) -> EVAResponse:
        """Run the supplier comparison workflow."""

        final_state = self.invoke({"tender_or_need_text": tender_or_need_text})
        return final_state["eva_response"]

    def invoke(self, state: EVASupplierComparisonState) -> EVASupplierComparisonState:
        """Invoke the compiled LangGraph workflow and return final state."""

        logger.info("Invoking EVA supplier comparison workflow")
        return self.graph.invoke(state)

    def _build_graph(self) -> Any:
        workflow = StateGraph(EVASupplierComparisonState)
        workflow.add_node("tender_context_node", self.nodes.tender_context_node)
        workflow.add_node(
            "supplier_response_retrieval_node",
            self.nodes.supplier_response_retrieval_node,
        )
        workflow.add_node("context_assembly_node", self.nodes.context_assembly_node)
        workflow.add_node(
            "supplier_comparison_prompt_node",
            self.nodes.supplier_comparison_prompt_node,
        )
        workflow.add_node("llm_generation_node", self.nodes.llm_generation_node)
        workflow.add_node("response_formatting_node", self.nodes.response_formatting_node)

        workflow.set_entry_point("tender_context_node")
        workflow.add_edge("tender_context_node", "supplier_response_retrieval_node")
        workflow.add_edge("supplier_response_retrieval_node", "context_assembly_node")
        workflow.add_edge("context_assembly_node", "supplier_comparison_prompt_node")
        workflow.add_edge("supplier_comparison_prompt_node", "llm_generation_node")
        workflow.add_edge("llm_generation_node", "response_formatting_node")
        workflow.add_edge("response_formatting_node", END)
        return workflow.compile()


class EVARecommendationWorkflow:
    """LangGraph workflow for recommendation generation support."""

    def __init__(
        self,
        *,
        graph_retriever: GraphRetriever,
        context_assembler: RetrievalContextAssembler | None = None,
        prompt_builder: PromptBuilder | None = None,
        llm_client: LLMClient,
        max_context_entities: int = 50,
    ) -> None:
        self.nodes = EVARecommendationNodes(
            graph_retriever=graph_retriever,
            context_assembler=context_assembler,
            prompt_builder=prompt_builder,
            llm_client=llm_client,
            max_context_entities=max_context_entities,
        )
        self.graph = self._build_graph()

    def generate_recommendation(self, tender_or_need_text: str) -> EVAResponse:
        """Run the recommendation generation workflow."""

        final_state = self.invoke({"tender_or_need_text": tender_or_need_text})
        return final_state["eva_response"]

    def invoke(self, state: EVARecommendationState) -> EVARecommendationState:
        """Invoke the compiled LangGraph workflow and return final state."""

        logger.info("Invoking EVA recommendation workflow")
        return self.graph.invoke(state)

    def _build_graph(self) -> Any:
        workflow = StateGraph(EVARecommendationState)
        workflow.add_node(
            "recommendation_context_node",
            self.nodes.recommendation_context_node,
        )
        workflow.add_node(
            "recommendation_retrieval_node",
            self.nodes.recommendation_retrieval_node,
        )
        workflow.add_node("context_assembly_node", self.nodes.context_assembly_node)
        workflow.add_node(
            "recommendation_prompt_node",
            self.nodes.recommendation_prompt_node,
        )
        workflow.add_node("llm_generation_node", self.nodes.llm_generation_node)
        workflow.add_node("response_formatting_node", self.nodes.response_formatting_node)

        workflow.set_entry_point("recommendation_context_node")
        workflow.add_edge("recommendation_context_node", "recommendation_retrieval_node")
        workflow.add_edge("recommendation_retrieval_node", "context_assembly_node")
        workflow.add_edge("context_assembly_node", "recommendation_prompt_node")
        workflow.add_edge("recommendation_prompt_node", "llm_generation_node")
        workflow.add_edge("llm_generation_node", "response_formatting_node")
        workflow.add_edge("response_formatting_node", END)
        return workflow.compile()
