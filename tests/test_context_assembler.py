import unittest

from src.rag.context_assembler import RetrievalContextAssembler
from src.rag.models import EvidencePath, RetrievalResult, RetrievedEntity


def entity(
    entity_id: str,
    entity_type: str,
    score: float,
    reason: str = "test",
) -> RetrievedEntity:
    return RetrievedEntity(
        entity_id=entity_id,
        entity_type=entity_type,
        source_path=f"kb/{entity_id}.json",
        raw_data={"id": entity_id, "entity_type": entity_type},
        relevance_score=score,
        match_reasons=[reason],
    )


def path(source_id: str, target_id: str, relationship_type: str) -> EvidencePath:
    return EvidencePath(
        source_id=source_id,
        target_id=target_id,
        relationship_types=[relationship_type],
        node_ids=[source_id, target_id],
        length=1,
        description=f"{source_id} -[{relationship_type}]-> {target_id}",
    )


def result(*entities: RetrievedEntity) -> RetrievalResult:
    return RetrievalResult(
        query="Need laptops",
        retrieved_nodes=list(entities),
        relationship_paths=[path("PN1", "CAT1", "BELONGS_TO")],
        supporting_evidence=["Evidence A", "Evidence A", "Evidence B"],
        source_ids=[entity.entity_id for entity in entities],
        confidence_score=0.8,
        metadata={"retrieval_method": "test"},
    )


class ContextAssemblerTests(unittest.TestCase):
    def test_assembles_sections_by_procurement_entity_type(self) -> None:
        assembler = RetrievalContextAssembler()
        package = assembler.assemble(
            result(
                entity("PN1", "PurchasingNeed", 0.9),
                entity("CAT1", "PurchasingCategory", 0.8),
                entity("ST1", "SpecificationTemplate", 0.7),
                entity("AC1", "AdministrativeClause", 0.6),
                entity("TC1", "TechnicalClause", 0.6),
                entity("EC1", "EvaluationGrid", 0.5),
                entity("PS1", "PreviousSpecification", 0.4),
                entity("SUP1", "Supplier", 0.4),
            )
        )

        section_names = [section.name for section in package.sections]

        self.assertEqual(
            section_names,
            [
                "purchasing_need",
                "category",
                "templates",
                "administrative_clauses",
                "technical_clauses",
                "evaluation_grids",
                "previous_specifications",
                "suppliers",
            ],
        )
        self.assertEqual(package.total_entities, 8)
        self.assertEqual(package.source_ids[0], "PN1")
        self.assertGreater(package.confidence_score, 0)

    def test_deduplicates_entities_and_keeps_highest_score(self) -> None:
        assembler = RetrievalContextAssembler()
        package = assembler.assemble(
            [
                result(entity("ST1", "SpecificationTemplate", 0.6, "text_match")),
                result(entity("ST1", "SpecificationTemplate", 0.9, "graph_match")),
            ]
        )

        template_section = next(
            section for section in package.sections if section.name == "templates"
        )

        self.assertEqual(package.total_entities, 1)
        self.assertEqual(template_section.entities[0].relevance_score, 0.9)
        self.assertEqual(
            template_section.entities[0].match_reasons,
            ["text_match", "graph_match"],
        )

    def test_limits_context_size_with_max_entities(self) -> None:
        assembler = RetrievalContextAssembler()
        package = assembler.assemble(
            result(
                entity("PN1", "PurchasingNeed", 0.9),
                entity("CAT1", "PurchasingCategory", 0.8),
                entity("ST1", "SpecificationTemplate", 0.7),
            ),
            max_entities=2,
        )

        self.assertEqual(package.total_entities, 2)
        self.assertEqual(package.source_ids, ["PN1", "CAT1"])
        self.assertTrue(package.metadata["truncated"])

    def test_preserves_evidence_paths_and_deduplicates_supporting_evidence(self) -> None:
        assembler = RetrievalContextAssembler()
        package = assembler.assemble(
            [
                result(entity("PN1", "PurchasingNeed", 0.9)),
                result(entity("CAT1", "PurchasingCategory", 0.8)),
            ]
        )

        self.assertEqual(len(package.evidence_paths), 1)
        self.assertEqual(package.supporting_evidence, ["Evidence A", "Evidence B"])

    def test_rejects_invalid_max_entities(self) -> None:
        assembler = RetrievalContextAssembler()

        with self.assertRaises(ValueError):
            assembler.assemble(result(entity("PN1", "PurchasingNeed", 0.9)), max_entities=0)


if __name__ == "__main__":
    unittest.main()
