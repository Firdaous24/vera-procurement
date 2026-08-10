import unittest

from src.evaluation import EvaluationCriterionResult, SupplierEvaluationResult
from src.ranking import SupplierRankingService


class SupplierRankingTests(unittest.TestCase):
    def test_ranks_suppliers_by_score_priority(self) -> None:
        service = SupplierRankingService()

        result = service.rank(
            [
                _evaluation("Bravo", overall=88, compliance=95, commercial=80, technical=85),
                _evaluation("Acme", overall=92, compliance=90, commercial=85, technical=90),
                _evaluation("CyberOne", overall=88, compliance=97, commercial=75, technical=82),
            ]
        )

        self.assertEqual(result.ranking[0].supplier_name, "Acme")
        self.assertEqual(result.ranking[0].position, 1)
        self.assertEqual(result.best_supplier.supplier_name, "Acme")
        self.assertEqual(result.score_difference, 4)
        self.assertEqual(
            result.recommendation.recommended_supplier_name,
            "Acme",
        )
        self.assertIn(
            "Supplier ranked first by overall score",
            result.recommendation.decision_rationale[0],
        )

    def test_uses_compliance_as_tie_breaker(self) -> None:
        service = SupplierRankingService()

        result = service.rank(
            [
                _evaluation("Supplier A", overall=90, compliance=80, commercial=95, technical=90),
                _evaluation("Supplier B", overall=90, compliance=92, commercial=80, technical=88),
            ]
        )

        self.assertEqual(result.ranking[0].supplier_name, "Supplier B")
        self.assertFalse(result.ties_detected)

    def test_detects_ties(self) -> None:
        service = SupplierRankingService()

        result = service.rank(
            [
                _evaluation("Supplier A", overall=90, compliance=90, commercial=90, technical=90),
                _evaluation("Supplier B", overall=90, compliance=90, commercial=90, technical=90),
            ]
        )

        self.assertTrue(result.ties_detected)
        self.assertTrue(result.ranking[0].is_tied)
        self.assertTrue(result.ranking[1].is_tied)
        self.assertEqual(result.score_difference, 0)
        self.assertIn("tied for first place", result.recommendation.recommendation_summary)

    def test_empty_ranking(self) -> None:
        result = SupplierRankingService().rank([])

        self.assertEqual(result.ranking, [])
        self.assertIsNone(result.best_supplier)
        self.assertIsNone(result.score_difference)
        self.assertFalse(result.ties_detected)
        self.assertIsNone(result.recommendation.recommended_supplier_name)

    def test_winning_supplier_risks_are_summarized(self) -> None:
        result = SupplierRankingService().rank(
            [
                _evaluation(
                    "Risky Winner",
                    overall=91,
                    compliance=91,
                    commercial=91,
                    technical=91,
                    risks=["Clarification required."],
                ),
                _evaluation("Runner Up", overall=89, compliance=89, commercial=89, technical=89),
            ]
        )

        self.assertEqual(
            result.recommendation.winning_supplier_risks,
            ["Clarification required."],
        )
        self.assertIn(
            "risks must be resolved",
            result.recommendation.recommendation_summary,
        )


def _evaluation(
    supplier_name: str,
    *,
    overall: float,
    compliance: float,
    commercial: float,
    technical: float,
    risks: list[str] | None = None,
) -> SupplierEvaluationResult:
    return SupplierEvaluationResult(
        message_id=f"MSG-{supplier_name}",
        supplier_name=supplier_name,
        supplier_email=f"{supplier_name.lower().replace(' ', '.')}@example.com",
        tender_reference="RFP-2026-IT",
        technical_score=technical,
        commercial_score=commercial,
        compliance_score=compliance,
        overall_score=overall,
        criterion_results=[
            EvaluationCriterionResult(
                criterion="overall",
                passed=True,
                score=overall,
                weight=1.0,
                reason="Synthetic test score.",
            )
        ],
        strengths=["Complete response."],
        weaknesses=[],
        risks=risks or [],
        recommendation_hint="Synthetic test recommendation.",
    )


if __name__ == "__main__":
    unittest.main()
