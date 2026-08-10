import unittest

from src.llm.models import LLMResponse
from src.rag.models import ContextPackage, PromptMetadata, PromptPackage
from src.services.models import EVARequestMetadata, EVAResponse
from src.validation import (
    ValidationDecision,
    ValidationRecordNotFoundError,
    ValidationRequest,
    ValidationService,
    ValidationStatus,
)


class ValidationServiceTests(unittest.TestCase):
    def test_create_validation_record_starts_pending(self) -> None:
        service = ValidationService()

        record = service.create_validation_record(
            ValidationRequest(
                target_id="REQ-001",
                validation_type="recommendation_generation",
                requested_by="procurement",
                summary="Validate award recommendation",
            ),
            validation_id="VAL-001",
        )

        self.assertEqual(record.validation_id, "VAL-001")
        self.assertEqual(record.status, ValidationStatus.PENDING)
        self.assertEqual(record.request.target_id, "REQ-001")
        self.assertIsNone(record.decision)

    def test_update_validation_decision(self) -> None:
        service = ValidationService()
        service.create_validation_record(
            ValidationRequest(
                target_id="REQ-001",
                validation_type="recommendation_generation",
            ),
            validation_id="VAL-001",
        )

        record = service.update_validation_decision(
            "VAL-001",
            ValidationDecision(
                status=ValidationStatus.APPROVED,
                decided_by="procurement_manager",
                comments="Approved after committee review.",
            ),
        )

        self.assertEqual(record.status, ValidationStatus.APPROVED)
        self.assertIsNotNone(record.decision)
        self.assertEqual(record.decision.decided_by, "procurement_manager")

    def test_get_missing_validation_record_raises(self) -> None:
        service = ValidationService()

        with self.assertRaises(ValidationRecordNotFoundError):
            service.get_validation_record("missing")

    def test_attach_validation_to_response_metadata(self) -> None:
        service = ValidationService()
        record = service.create_validation_record(
            ValidationRequest(
                target_id="REQ-001",
                validation_type="recommendation_generation",
            ),
            validation_id="VAL-001",
        )
        response = _make_response()

        updated = service.attach_validation_to_response(response, record)

        self.assertNotIn("validation", response.metadata_extra)
        self.assertEqual(
            updated.metadata_extra["validation"]["validation_id"],
            "VAL-001",
        )
        self.assertEqual(updated.metadata_extra["validation"]["status"], "pending")


def _make_response() -> EVAResponse:
    context = ContextPackage(
        query="Recommend supplier",
        sections=[],
        evidence_paths=[],
        supporting_evidence=[],
        source_ids=[],
        confidence_score=0.0,
        total_entities=0,
    )
    prompt = PromptPackage(
        metadata=PromptMetadata(
            version="v1-test",
            prompt_type="recommendation_generation",
            generated_at="2026-07-09T00:00:00+00:00",
        ),
        system_instructions="system",
        retrieved_context="context",
        evidence="evidence",
        constraints="constraints",
        expected_output_format="format",
        full_prompt="full prompt",
        source_ids=[],
        confidence_score=0.0,
    )
    llm = LLMResponse(
        generated_text="Mock recommendation",
        provider="mock",
        model="mock-model",
        usage={"total_tokens": 0},
        latency=0.0,
        timestamp="2026-07-09T00:00:00+00:00",
    )
    return EVAResponse(
        metadata=EVARequestMetadata(
            request_id="REQ-001",
            operation="generate_recommendation",
            created_at="2026-07-09T00:00:00+00:00",
            input_text="Recommend supplier",
            retrieval_method="mock",
            prompt_type="recommendation_generation",
        ),
        generated_text=llm.generated_text,
        llm_response=llm,
        context_package=context,
        prompt_package=prompt,
        source_ids=[],
        confidence_score=0.0,
    )


if __name__ == "__main__":
    unittest.main()
