"""The Anthropic API provider, end to end through a fake API: real SDK, real Strands, no network."""

import asyncio

import pytest
from agents import classifier, llm
from agents.classifier import Classification, classify
from db.config import Settings
from strands.models import BedrockModel
from strands.models.anthropic import AnthropicModel

from tests.fakes import anthropic_text, anthropic_tool_call, use_fake_api

FORCED = ("any", "tool")
ANSWER = Classification(request="fee_refund", language="en", injection=False, confident=True)


@pytest.fixture
def settings(monkeypatch: pytest.MonkeyPatch) -> Settings:
    chosen = Settings(llm_provider="anthropic", anthropic_api_key="test-key")
    monkeypatch.setattr(llm, "get_settings", lambda: chosen)
    monkeypatch.setattr(classifier, "get_settings", lambda: chosen)
    return chosen


def test_anthropic_is_the_default_provider() -> None:
    defaults = Settings(_env_file=None)
    assert defaults.llm_provider == "anthropic"
    assert defaults.classifier_model_id == "claude-haiku-5-5"
    assert defaults.writer_model_id == "claude-sonnet-5-5"


def test_bedrock_stays_an_option() -> None:
    bedrock = Settings(_env_file=None, llm_provider="bedrock")
    assert bedrock.classifier_model_id == "us.anthropic.claude-haiku-5-5"
    assert bedrock.writer_model_id == "us.anthropic.claude-sonnet-5-5"


def test_make_agent_picks_the_provider(monkeypatch: pytest.MonkeyPatch, settings: Settings) -> None:
    assert isinstance(llm.make_agent("claude-haiku-5-5", "system", 16).model, AnthropicModel)
    bedrock = Settings(llm_provider="bedrock")
    monkeypatch.setattr(llm, "get_settings", lambda: bedrock)
    assert isinstance(llm.make_agent("us.anthropic.claude-haiku-5-5", "s", 16).model, BedrockModel)


def test_the_key_comes_from_the_settings(settings: Settings) -> None:
    agent = llm.make_agent("claude-haiku-5-5", "system", 16)
    assert agent.model.client.api_key == "test-key"  # type: ignore[attr-defined]


def test_one_call_when_the_model_uses_the_output_tool(settings: Settings) -> None:
    agent = llm.make_agent(settings.classifier_model_id, classifier.SYSTEM_PROMPT, 2048)
    sent = use_fake_api(agent, lambda _: anthropic_tool_call("Classification", ANSWER))

    answer, usage = asyncio.run(classify("Can you refund this fee?", agent))

    assert answer == ANSWER
    assert (usage.model_id, usage.input_tokens, usage.output_tokens) == ("claude-haiku-5-5", 50, 20)
    assert len(sent) == 1
    assert sent[0]["model"] == "claude-haiku-5-5"
    assert sent[0].get("tool_choice", {}).get("type") not in FORCED


# A model ID Strands' own table doesn't know (a new model set in .env) must not be forced either.
@pytest.mark.parametrize("model_id", ["claude-haiku-5-5", "claude-sonnet-5-5", "claude-next-model"])
def test_a_text_answer_is_retried_with_native_output_not_a_forced_tool(
    settings: Settings, model_id: str
) -> None:
    """Strands' retry would force the tool; Haiku 5.5 and Sonnet 5.5 reject that with a 400."""
    agent = llm.make_agent(model_id, classifier.SYSTEM_PROMPT, 2048)
    sent = use_fake_api(agent, lambda _: anthropic_text(ANSWER.model_dump_json()))

    answer, _ = asyncio.run(classify("Can you refund this fee?", agent))

    assert answer == ANSWER
    assert len(sent) == 2
    assert all(request.get("tool_choice", {}).get("type") not in FORCED for request in sent)
    assert sent[1]["tool_choice"] == {"type": "none"}
    assert sent[1]["output_config"]["format"]["type"] == "json_schema"
