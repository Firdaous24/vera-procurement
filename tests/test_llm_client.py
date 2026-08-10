import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from src.llm import LLMClient, MockLLMProvider, load_llm_config
from src.llm.models import LLMConfig
from src.llm.providers import (
    LLMProviderError,
    LLMTimeoutError,
    NvidiaLLMProvider,
    UnsupportedLLMProvider,
    create_provider,
)
from src.rag.models import PromptMetadata, PromptPackage


def make_prompt_package() -> PromptPackage:
    return PromptPackage(
        metadata=PromptMetadata(
            version="v1-test",
            prompt_type="purchasing_need_analysis",
            generated_at="2026-07-03T00:00:00+00:00",
        ),
        system_instructions="You are EVA.",
        retrieved_context="Context",
        evidence="Evidence",
        constraints="Constraints",
        expected_output_format="JSON",
        full_prompt="Full prompt",
        source_ids=["PN1"],
        confidence_score=0.8,
    )


class FakeCompletions:
    def __init__(self, failures_before_success: int = 0) -> None:
        self.failures_before_success = failures_before_success
        self.calls = []

    def create(self, **kwargs):
        self.calls.append(kwargs)
        if len(self.calls) <= self.failures_before_success:
            raise TimeoutError("temporary timeout")
        return SimpleNamespace(
            choices=[
                SimpleNamespace(
                    message=SimpleNamespace(content="Generated procurement analysis")
                )
            ],
            usage=SimpleNamespace(
                prompt_tokens=10,
                completion_tokens=5,
                total_tokens=15,
            ),
        )


class FakeOpenAIClient:
    def __init__(self, failures_before_success: int = 0) -> None:
        self.chat = SimpleNamespace(
            completions=FakeCompletions(failures_before_success)
        )


class LLMClientTests(unittest.TestCase):
    def test_mock_provider_does_not_call_external_api(self) -> None:
        provider = MockLLMProvider(response_text="mocked")
        client = LLMClient(provider)

        response = client.generate(make_prompt_package())

        self.assertEqual(response.generated_text, "mocked")
        self.assertEqual(response.provider, "mock")
        self.assertTrue(client.health_check())
        self.assertEqual(len(provider.calls), 1)

    def test_nvidia_provider_uses_openai_compatible_chat_completion(self) -> None:
        fake_client = FakeOpenAIClient()
        provider = NvidiaLLMProvider(
            LLMConfig(api_key="test-key", max_tokens=321),
            client=fake_client,
        )

        response = provider.generate(make_prompt_package())

        call = fake_client.chat.completions.calls[0]
        self.assertEqual(call["model"], "meta/llama-3.3-70b-instruct")
        self.assertEqual(call["max_tokens"], 321)
        self.assertEqual(call["messages"][0]["role"], "system")
        self.assertEqual(call["messages"][1]["content"], "Full prompt")
        self.assertEqual(response.generated_text, "Generated procurement analysis")
        self.assertEqual(response.usage["total_tokens"], 15)
        self.assertEqual(response.provider, "nvidia")

    def test_nvidia_provider_retries_transient_failures(self) -> None:
        fake_client = FakeOpenAIClient(failures_before_success=1)
        provider = NvidiaLLMProvider(
            LLMConfig(api_key="test-key", max_retries=2),
            client=fake_client,
        )

        response = provider.generate(make_prompt_package())

        self.assertEqual(response.generated_text, "Generated procurement analysis")
        self.assertEqual(len(fake_client.chat.completions.calls), 2)

    def test_nvidia_provider_raises_after_retries(self) -> None:
        provider = NvidiaLLMProvider(
            LLMConfig(api_key="test-key", max_retries=1),
            client=FakeOpenAIClient(failures_before_success=3),
        )

        with self.assertRaises(LLMTimeoutError) as ctx:
            provider.generate(make_prompt_package())
        self.assertIn("LLM_TIMEOUT_SECONDS", str(ctx.exception))

    def test_health_check_requires_api_key(self) -> None:
        self.assertFalse(NvidiaLLMProvider(LLMConfig(api_key=None)).health_check())
        self.assertTrue(NvidiaLLMProvider(LLMConfig(api_key="test-key")).health_check())

    def test_load_llm_config_reads_dotenv_and_resolves_nvidia_api_key(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            env_file = Path(tmp_dir) / ".env"
            env_file.write_text(
                "NVIDIA_API_KEY=secret-from-file\n"
                "LLM_PROVIDER=nvidia\n"
                "LLM_BASE_URL=https://integrate.api.nvidia.com/v1\n"
                "LLM_API_KEY=${NVIDIA_API_KEY}\n"
                "LLM_MODEL=meta/llama-3.3-70b-instruct\n"
                "ANSWER_MAX_TOKENS=1200\n"
                "LLM_TIMEOUT_SECONDS=180\n",
                encoding="utf-8",
            )

            with patch.dict(os.environ, {}, clear=True):
                config = load_llm_config(env_file)

        self.assertEqual(config.provider, "nvidia")
        self.assertEqual(config.api_key, "secret-from-file")
        self.assertEqual(config.max_tokens, 1200)
        self.assertEqual(config.timeout_seconds, 180.0)

    def test_load_llm_config_uses_120_second_default_timeout(self) -> None:
        with patch.dict(os.environ, {}, clear=True):
            config = load_llm_config(env_file=Path("missing.env"))

        self.assertEqual(config.timeout_seconds, 120.0)

    def test_create_provider_supports_future_provider_placeholders(self) -> None:
        provider = create_provider(LLMConfig(provider="groq"))

        self.assertIsInstance(provider, UnsupportedLLMProvider)
        self.assertFalse(provider.health_check())

    def test_create_provider_rejects_unknown_provider(self) -> None:
        with self.assertRaises(LLMProviderError):
            create_provider(LLMConfig(provider="unknown"))


if __name__ == "__main__":
    unittest.main()
