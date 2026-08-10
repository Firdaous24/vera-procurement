import unittest
from datetime import datetime

from src.prompts.prompt_builder import PromptBuilder
from src.prompts.templates import PROMPT_TEMPLATES
from src.rag.models import (
    ContextPackage,
    ContextSection,
    EvidencePath,
    RetrievedEntity,
)


def make_entity(entity_id: str, entity_type: str) -> RetrievedEntity:
    return RetrievedEntity(
        entity_id=entity_id,
        entity_type=entity_type,
        source_path=f"kb/{entity_id}.json",
        raw_data={"title": f"{entity_type} title", "id": entity_id},
        relevance_score=0.8,
        match_reasons=["test_match"],
    )


def make_context_package() -> ContextPackage:
    need = make_entity("PN1", "PurchasingNeed")
    template = make_entity("ST1", "SpecificationTemplate")
    supplier = make_entity("SUP1", "Supplier")
    return ContextPackage(
        query="Need laptops for finance",
        sections=[
            ContextSection(
                name="purchasing_need",
                title="Purchasing Need",
                entities=[need],
                source_ids=["PN1"],
                confidence_score=0.9,
            ),
            ContextSection(
                name="templates",
                title="Specification Templates",
                entities=[template],
                source_ids=["ST1"],
                confidence_score=0.8,
            ),
            ContextSection(
                name="suppliers",
                title="Suppliers",
                entities=[supplier],
                source_ids=["SUP1"],
                confidence_score=0.7,
            ),
        ],
        evidence_paths=[
            EvidencePath(
                source_id="PN1",
                target_id="ST1",
                relationship_types=["USES"],
                node_ids=["PN1", "ST1"],
                length=1,
                description="PN1 -[USES]-> ST1",
            )
        ],
        supporting_evidence=["Template ST1 is linked to PN1"],
        source_ids=["PN1", "ST1", "SUP1"],
        confidence_score=0.82,
        total_entities=3,
    )


class PromptBuilderTests(unittest.TestCase):
    def test_builds_prompt_for_each_supported_prompt_type(self) -> None:
        builder = PromptBuilder()
        context = make_context_package()

        for prompt_type in PROMPT_TEMPLATES:
            with self.subTest(prompt_type=prompt_type):
                package = builder.build_prompt(context, prompt_type)

                self.assertEqual(package.metadata.prompt_type, prompt_type)
                self.assertEqual(package.metadata.version, PROMPT_TEMPLATES[prompt_type].version)
                self.assertIn("## Retrieved Context", package.full_prompt)
                self.assertIn("## Evidence", package.full_prompt)
                self.assertIn("## Constraints", package.full_prompt)
                self.assertIn("## Expected Output Format", package.full_prompt)
                self.assertEqual(package.source_ids, ["PN1", "ST1", "SUP1"])
                self.assertEqual(package.confidence_score, 0.82)

    def test_prompt_metadata_contains_iso_generated_at(self) -> None:
        package = PromptBuilder().build_purchasing_need_analysis_prompt(
            make_context_package()
        )

        parsed = datetime.fromisoformat(package.metadata.generated_at)

        self.assertIsNotNone(parsed.tzinfo)

    def test_supports_version_override_and_additional_constraints(self) -> None:
        package = PromptBuilder().build_specification_generation_prompt(
            make_context_package(),
            version="v2.0-test",
            additional_constraints=["Use concise procurement language."],
        )

        self.assertEqual(package.metadata.version, "v2.0-test")
        self.assertIn("Use concise procurement language.", package.constraints)
        self.assertIn("Use concise procurement language.", package.full_prompt)

    def test_renders_context_sections_and_entities(self) -> None:
        package = PromptBuilder().build_supplier_comparison_prompt(
            make_context_package()
        )

        self.assertIn("## Purchasing Need", package.retrieved_context)
        self.assertIn("## Specification Templates", package.retrieved_context)
        self.assertIn("## Suppliers", package.retrieved_context)
        self.assertIn("id=PN1", package.retrieved_context)
        self.assertIn("id=SUP1", package.retrieved_context)

    def test_renders_evidence_paths_and_supporting_evidence(self) -> None:
        package = PromptBuilder().build_recommendation_generation_prompt(
            make_context_package()
        )

        self.assertIn("PN1 -[USES]-> ST1", package.evidence)
        self.assertIn("Template ST1 is linked to PN1", package.evidence)

    def test_rejects_unsupported_prompt_type(self) -> None:
        with self.assertRaises(ValueError):
            PromptBuilder().build_prompt(make_context_package(), "unsupported")


if __name__ == "__main__":
    unittest.main()
