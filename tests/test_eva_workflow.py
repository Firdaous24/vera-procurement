import unittest

from src.llm import LLMClient, MockLLMProvider
from src.rag.models import EvidencePath, RetrievalResult, RetrievedEntity
from src.workflows import EVAPurchasingNeedWorkflow, EVASpecificationGenerationWorkflow
from src.workflows import EVARecommendationWorkflow, EVASupplierComparisonWorkflow


class FakeGraphRetriever:
    def __init__(self) -> None:
        self.calls: list[str] = []

    def retrieve_by_need_text(self, text: str) -> RetrievalResult:
        self.calls.append(text)
        return self._result(text)

    def retrieve_complete_procurement_context(self, text: str) -> RetrievalResult:
        self.calls.append(text)
        return self._result(text)

    @staticmethod
    def _result(text: str) -> RetrievalResult:
        return RetrievalResult(
            query=text,
            retrieved_nodes=[
                RetrievedEntity(
                    entity_id="PN_WORKFLOW",
                    entity_type="PurchasingNeed",
                    source_path="kb/purchasing_needs/workflow.json",
                    raw_data={"title": "Laptop refresh", "department": "Finance"},
                    relevance_score=0.9,
                    match_reasons=["workflow_test"],
                ),
                RetrievedEntity(
                    entity_id="CAT_IT_EQUIPMENT",
                    entity_type="PurchasingCategory",
                    source_path="kb/categories/categories.json",
                    raw_data={"name": "IT Equipment"},
                    relevance_score=0.8,
                    match_reasons=["category"],
                ),
            ],
            relationship_paths=[
                EvidencePath(
                    source_id="PN_WORKFLOW",
                    target_id="CAT_IT_EQUIPMENT",
                    relationship_types=["BELONGS_TO"],
                    node_ids=["PN_WORKFLOW", "CAT_IT_EQUIPMENT"],
                    length=1,
                    description="PN_WORKFLOW -[BELONGS_TO]-> CAT_IT_EQUIPMENT",
                )
            ],
            supporting_evidence=["Workflow need belongs to IT Equipment"],
            source_ids=["PN_WORKFLOW", "CAT_IT_EQUIPMENT"],
            confidence_score=0.85,
        )


class EVAPurchasingNeedWorkflowTests(unittest.TestCase):
    def test_workflow_returns_structured_eva_response(self) -> None:
        retriever = FakeGraphRetriever()
        provider = MockLLMProvider("Workflow mock response")
        workflow = EVAPurchasingNeedWorkflow(
            graph_retriever=retriever,  # type: ignore[arg-type]
            llm_client=LLMClient(provider),
            max_context_entities=10,
        )

        response = workflow.analyze_purchasing_need("Need laptops for Finance")

        self.assertEqual(retriever.calls, ["Need laptops for Finance"])
        self.assertEqual(response.generated_text, "Workflow mock response")
        self.assertEqual(response.metadata.operation, "analyze_purchasing_need")
        self.assertEqual(response.metadata.prompt_type, "purchasing_need_analysis")
        self.assertEqual(response.metadata.retrieval_method, "retrieve_by_need_text")
        self.assertEqual(response.source_ids, ["PN_WORKFLOW", "CAT_IT_EQUIPMENT"])
        self.assertEqual(response.metadata_extra["workflow"], "purchasing_need_analysis")
        self.assertEqual(len(provider.calls), 1)

    def test_workflow_invoke_returns_final_state(self) -> None:
        workflow = EVAPurchasingNeedWorkflow(
            graph_retriever=FakeGraphRetriever(),  # type: ignore[arg-type]
            llm_client=LLMClient(MockLLMProvider("Workflow mock response")),
        )

        final_state = workflow.invoke({"need_text": "Need laptops"})

        self.assertIn("retrieval_result", final_state)
        self.assertIn("context_package", final_state)
        self.assertIn("prompt_package", final_state)
        self.assertIn("llm_response", final_state)
        self.assertIn("eva_response", final_state)

    def test_workflow_rejects_empty_need_text(self) -> None:
        workflow = EVAPurchasingNeedWorkflow(
            graph_retriever=FakeGraphRetriever(),  # type: ignore[arg-type]
            llm_client=LLMClient(MockLLMProvider("Workflow mock response")),
        )

        with self.assertRaises(ValueError):
            workflow.analyze_purchasing_need(" ")

    def test_specification_workflow_returns_structured_eva_response(self) -> None:
        retriever = FakeGraphRetriever()
        provider = MockLLMProvider("Specification workflow mock response")
        workflow = EVASpecificationGenerationWorkflow(
            graph_retriever=retriever,  # type: ignore[arg-type]
            llm_client=LLMClient(provider),
            max_context_entities=10,
        )

        response = workflow.generate_specification_draft("Need laptops for Finance")

        self.assertEqual(retriever.calls, ["Need laptops for Finance"])
        self.assertEqual(response.generated_text, "Specification workflow mock response")
        self.assertEqual(response.metadata.operation, "generate_specification_draft")
        self.assertEqual(response.metadata.prompt_type, "specification_generation")
        self.assertEqual(
            response.metadata.retrieval_method,
            "retrieve_complete_procurement_context",
        )
        self.assertEqual(response.metadata_extra["workflow"], "specification_generation")
        self.assertEqual(len(provider.calls), 1)

    def test_specification_workflow_rejects_empty_need_text(self) -> None:
        workflow = EVASpecificationGenerationWorkflow(
            graph_retriever=FakeGraphRetriever(),  # type: ignore[arg-type]
            llm_client=LLMClient(MockLLMProvider("Workflow mock response")),
        )

        with self.assertRaises(ValueError):
            workflow.generate_specification_draft("")

    def test_supplier_comparison_workflow_returns_structured_eva_response(self) -> None:
        retriever = FakeGraphRetriever()
        provider = MockLLMProvider("Supplier comparison workflow mock response")
        workflow = EVASupplierComparisonWorkflow(
            graph_retriever=retriever,  # type: ignore[arg-type]
            llm_client=LLMClient(provider),
            max_context_entities=10,
        )

        response = workflow.compare_suppliers("Compare laptop tender offers")

        self.assertEqual(retriever.calls, ["Compare laptop tender offers"])
        self.assertEqual(
            response.generated_text,
            "Supplier comparison workflow mock response",
        )
        self.assertEqual(response.metadata.operation, "compare_suppliers")
        self.assertEqual(response.metadata.prompt_type, "supplier_comparison")
        self.assertEqual(
            response.metadata.retrieval_method,
            "retrieve_complete_procurement_context",
        )
        self.assertEqual(response.metadata_extra["workflow"], "supplier_comparison")
        self.assertEqual(len(provider.calls), 1)

    def test_supplier_comparison_workflow_rejects_empty_text(self) -> None:
        workflow = EVASupplierComparisonWorkflow(
            graph_retriever=FakeGraphRetriever(),  # type: ignore[arg-type]
            llm_client=LLMClient(MockLLMProvider("Workflow mock response")),
        )

        with self.assertRaises(ValueError):
            workflow.compare_suppliers(" ")

    def test_recommendation_workflow_returns_structured_eva_response(self) -> None:
        retriever = FakeGraphRetriever()
        provider = MockLLMProvider("Recommendation workflow mock response")
        workflow = EVARecommendationWorkflow(
            graph_retriever=retriever,  # type: ignore[arg-type]
            llm_client=LLMClient(provider),
            max_context_entities=10,
        )

        response = workflow.generate_recommendation("Recommend supplier for laptops")

        self.assertEqual(retriever.calls, ["Recommend supplier for laptops"])
        self.assertEqual(
            response.generated_text,
            "Recommendation workflow mock response",
        )
        self.assertEqual(response.metadata.operation, "generate_recommendation")
        self.assertEqual(response.metadata.prompt_type, "recommendation_generation")
        self.assertEqual(
            response.metadata.retrieval_method,
            "retrieve_complete_procurement_context",
        )
        self.assertEqual(response.metadata_extra["workflow"], "recommendation_generation")
        self.assertEqual(len(provider.calls), 1)

    def test_recommendation_workflow_rejects_empty_text(self) -> None:
        workflow = EVARecommendationWorkflow(
            graph_retriever=FakeGraphRetriever(),  # type: ignore[arg-type]
            llm_client=LLMClient(MockLLMProvider("Workflow mock response")),
        )

        with self.assertRaises(ValueError):
            workflow.generate_recommendation(" ")


if __name__ == "__main__":
    unittest.main()
