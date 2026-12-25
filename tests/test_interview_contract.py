"""The browser and the server ask, count and read the same interview.

The screens use interview.json; the answers of interview.example.json are written
by the screens (questions.test.ts checks it) and read here by the server.
"""

import json
import unittest
from datetime import date
from pathlib import Path

import src.persistence  # noqa: F401  (first: src.tender needs it complete)
from src.ai_brain.brain_service import OPEN_POINTS, SECTION_QUESTIONS
from src.procurement import (
    ProcurementAnswersUpdate,
    ProcurementSessionCreate,
    approved_dossiers,
)
from src.procurement.models import ProcurementAnswer, ProcurementAnswerInput
from src.procurement.requirement_checks import check_requirements
from src.procurement.session_service import (
    CORE_QUESTION_QUEUE,
    QUESTION_LABELS,
    REQUIRED_QUESTIONS,
    ProcurementSessionService,
    _evaluation_total,
    _largest_number,
)
from src.tender.offer_scoring import read_rules

FOLDER = Path(__file__).resolve().parent.parent / "frontend/src/features/assistant"


def read(name: str) -> dict:
    return json.loads((FOLDER / name).read_text(encoding="utf-8"))


class InterviewContractTests(unittest.TestCase):
    def setUp(self) -> None:
        self.rules = read("interview.json")
        self.example = read("interview.example.json")
        self.answers = {
            question: ProcurementAnswer(**answer)
            for question, answer in self.example["answers"].items()
        }

    def test_both_sides_know_the_same_subjects(self) -> None:
        self.assertEqual(self.rules["subjects"], CORE_QUESTION_QUEUE)
        self.assertEqual(set(self.rules["subjects"]), REQUIRED_QUESTIONS)
        self.assertEqual(set(self.rules["subjects"]), set(QUESTION_LABELS))
        self.assertEqual(set(self.rules["subjects"]), set(self.rules["gaps"]))
        written = {item for questions in SECTION_QUESTIONS.values() for item in questions}
        self.assertEqual(written, {*self.rules["subjects"], self.rules["finalNote"]})

    def test_both_sides_have_the_same_limits_and_words(self) -> None:
        self.assertEqual(tuple(self.rules["reusable"]), approved_dossiers.REUSABLE)
        longest = ProcurementAnswerInput.model_json_schema()["properties"]["answer"]["maxLength"]
        self.assertEqual(self.rules["maxText"], longest)
        for subject, words in OPEN_POINTS.items():
            self.assertEqual(self.rules["gaps"][subject], words)

    def test_the_server_reads_what_the_screens_write(self) -> None:
        service = ProcurementSessionService()
        session = service.create_session(ProcurementSessionCreate(user_id="buyer")).session
        saved = service.save_answers(
            session.session_id,
            ProcurementAnswersUpdate(
                expected_revision=session.revision_number,
                answers=[
                    ProcurementAnswerInput(
                        question_id=question,
                        answer=answer.value,
                        skipped=answer.skipped,
                        data=answer.data,
                    )
                    for question, answer in self.answers.items()
                ],
            ),
        ).session
        self.assertTrue(saved.generation_gate.generation_allowed)
        self.assertEqual(saved.readiness, 90)
        self.assertEqual(saved.missing_information, [])

        self.assertEqual(_largest_number(self.answers["scope_primary"], "quantity"), 1510)
        self.assertEqual(_largest_number(self.answers["commercial_primary"], "amount"), 1_200_000)
        remarks = check_requirements(self.answers, today=date(2026, 12, 24))
        self.assertNotIn("conflict", {item.kind for item in remarks})

    def test_the_points_are_the_same_everywhere(self) -> None:
        answer = self.answers["supplier_evaluation_primary"]
        typed = [(item["name"], item["weight"]) for item in answer.data["criteria"]]
        rules = read_rules(answer.value)
        self.assertEqual([(item.name, item.weight) for item in rules.criteria], typed)
        self.assertEqual(rules.total, self.rules["weightTotal"])
        self.assertEqual(_evaluation_total(answer.value), self.rules["weightTotal"])

    def test_the_interview_and_the_scoring_count_decimals_alike(self) -> None:
        for text in ("prix 62,5 %, délai 37,5 %", "prix 60 %, délai 39.6 %", "prix 50 %"):
            with self.subTest(text=text):
                self.assertEqual(_evaluation_total(text), read_rules(text).total)


if __name__ == "__main__":
    unittest.main()
