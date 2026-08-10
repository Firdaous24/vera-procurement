import unittest

from src.llm import LLMClient, MockLLMProvider
from src.rag.models import EvidencePath, RetrievalResult, RetrievedEntity
from src.services.eva_service import EVAService


class FakeGraphRetriever:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str]] = []

    def retrieve_by_need_text(self, text: str) -> RetrievalResult:
        self.calls.append(("retrieve_by_need_text", text))
        return make_retrieval_result(text)

    def retrieve_complete_procurement_context(self, text: str) -> RetrievalResult:
        self.calls.append(("retrieve_complete_procurement_context", text))
        return make_retrieval_result(text)


def make_retrieval_result(query: str) -> RetrievalResult:
    return RetrievalResult(
        query=query,
        retrieved_nodes=[
            RetrievedEntity(
                entity_id="PN_TEST",
                entity_type="PurchasingNeed",
                source_path="kb/purchasing_needs/test.json",
                raw_data={"title": "Laptop refresh", "department": "Finance"},
                relevance_score=0.9,
                match_reasons=["text_match"],
            ),
            RetrievedEntity(
                entity_id="ST_TEST",
                entity_type="SpecificationTemplate",
                source_path="kb/specification_templates/test.json",
                raw_data={"title": "IT hardware template"},
                relevance_score=0.8,
                match_reasons=["graph_match"],
            ),
        ],
        relationship_paths=[
            EvidencePath(
                source_id="PN_TEST",
                target_id="ST_TEST",
                relationship_types=["USES"],
                node_ids=["PN_TEST", "ST_TEST"],
                length=1,
                description="PN_TEST -[USES]-> ST_TEST",
            )
        ],
        supporting_evidence=["PN_TEST uses ST_TEST"],
        source_ids=["PN_TEST", "ST_TEST"],
        confidence_score=0.85,
    )


class EVAServiceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.retriever = FakeGraphRetriever()
        self.mock_provider = MockLLMProvider("Mock service response")
        self.service = EVAService(
            graph_retriever=self.retriever,  # type: ignore[arg-type]
            llm_client=LLMClient(self.mock_provider),
            max_context_entities=10,
        )

    def test_analyze_purchasing_need_runs_expected_pipeline(self) -> None:
        response = self.service.analyze_purchasing_need("Need laptops")

        self.assertEqual(
            self.retriever.calls,
            [("retrieve_by_need_text", "Need laptops")],
        )
        self.assertEqual(response.generated_text, "Mock service response")
        self.assertEqual(response.metadata.operation, "analyze_purchasing_need")
        self.assertEqual(response.metadata.prompt_type, "purchasing_need_analysis")
        self.assertEqual(response.metadata.retrieval_method, "retrieve_by_need_text")
        self.assertEqual(response.source_ids, ["PN_TEST", "ST_TEST"])
        self.assertEqual(len(self.mock_provider.calls), 1)

    def test_generate_specification_draft_uses_specification_prompt(self) -> None:
        response = self.service.generate_specification_draft("Need laptops")

        self.assertEqual(
            self.retriever.calls,
            [("retrieve_complete_procurement_context", "Need laptops")],
        )
        self.assertEqual(response.metadata.operation, "generate_specification_draft")
        self.assertEqual(response.metadata.prompt_type, "specification_generation")
        self.assertIn("specification_generation", response.prompt_package.full_prompt)

    def test_compare_suppliers_uses_supplier_comparison_prompt(self) -> None:
        response = self.service.compare_suppliers("Tender for laptops")

        self.assertEqual(response.metadata.operation, "compare_suppliers")
        self.assertEqual(response.metadata.prompt_type, "supplier_comparison")
        self.assertEqual(
            self.retriever.calls,
            [("retrieve_complete_procurement_context", "Tender for laptops")],
        )

    def test_generate_recommendation_uses_recommendation_prompt(self) -> None:
        response = self.service.generate_recommendation("Tender for laptops")

        self.assertEqual(response.metadata.operation, "generate_recommendation")
        self.assertEqual(response.metadata.prompt_type, "recommendation_generation")
        self.assertEqual(response.metadata_extra["llm_provider"], "mock")
        self.assertEqual(response.metadata_extra["llm_model"], "mock-model")

    def test_rejects_empty_input(self) -> None:
        with self.assertRaises(ValueError):
            self.service.analyze_purchasing_need("   ")

        self.assertEqual(self.retriever.calls, [])
        self.assertEqual(self.mock_provider.calls, [])


if __name__ == "__main__":
    unittest.main()
