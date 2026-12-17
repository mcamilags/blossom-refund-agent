"""Timeouts and retries of every LLM call fit inside the step's total time limit."""

import httpx2
import pytest
from agents import llm
from agents.llm import (
    ANTHROPIC_MAX_WAIT_S,
    CONNECT_TIMEOUT_S,
    backoff_budget_s,
    make_agent,
    read_timeout_s,
)
from anthropic._models import FinalRequestOptions
from db.config import Settings

PROVIDERS = ["anthropic", "bedrock"]


@pytest.mark.parametrize("provider", PROVIDERS)
@pytest.mark.parametrize(("total", "attempts"), [(60, 3), (45, 2), (90, 4), (30, 1)])
def test_every_retry_fits_in_the_total(provider: str, total: float, attempts: int) -> None:
    worst = attempts * (CONNECT_TIMEOUT_S + read_timeout_s(total, attempts, provider))
    assert worst + backoff_budget_s(attempts, provider) <= total + 1e-9


def test_the_default_budget() -> None:
    settings = Settings()
    assert (settings.llm_timeout_s, settings.llm_max_attempts) == (60, 3)
    # Bedrock: (1 + 5) + (2 + 5), two backoff waits with botocore's retry-after extra.
    assert backoff_budget_s(3, "bedrock") == 13
    assert read_timeout_s(60, 3, "bedrock") == pytest.approx(12.67, abs=0.01)
    # Anthropic: two waits, each capped at 5 seconds, retry-after included.
    assert backoff_budget_s(3, "anthropic") == 10
    assert read_timeout_s(60, 3, "anthropic") == pytest.approx(13.67, abs=0.01)


@pytest.mark.parametrize("provider", PROVIDERS)
def test_a_budget_too_small_for_its_retries_is_refused(provider: str) -> None:
    with pytest.raises(ValueError, match="LLM_TIMEOUT_S"):
        read_timeout_s(20, 3, provider)


def test_the_bedrock_client_uses_the_budget(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(llm, "get_settings", lambda: Settings(llm_provider="bedrock"))
    agent = make_agent("us.anthropic.claude-haiku-5-5", "system", max_tokens=16)
    config = agent.model.client.meta.config  # type: ignore[attr-defined]
    assert config.connect_timeout == CONNECT_TIMEOUT_S
    assert config.read_timeout == pytest.approx(read_timeout_s(60, 3, "bedrock"))
    assert config.retries == {"mode": "standard", "total_max_attempts": 3}  # first try included


def _anthropic_client(monkeypatch: pytest.MonkeyPatch) -> object:
    monkeypatch.setattr(llm, "get_settings", lambda: Settings(llm_provider="anthropic"))
    return make_agent("claude-haiku-5-5", "system", max_tokens=16).model.client  # type: ignore[attr-defined]


def test_the_anthropic_client_uses_the_budget(monkeypatch: pytest.MonkeyPatch) -> None:
    client = _anthropic_client(monkeypatch)
    assert client.timeout.connect == CONNECT_TIMEOUT_S  # type: ignore[attr-defined]
    assert client.timeout.read == pytest.approx(read_timeout_s(60, 3, "anthropic"))  # type: ignore[attr-defined]
    assert client.max_retries == 2  # type: ignore[attr-defined]  # retries only: 3 attempts in all


@pytest.mark.parametrize("retry_after", ["120", "6"])
def test_a_long_retry_after_is_capped(monkeypatch: pytest.MonkeyPatch, retry_after: str) -> None:
    """The SDK would sleep as long as the API asks, past the step's time limit."""
    client = _anthropic_client(monkeypatch)
    options = FinalRequestOptions.construct(method="post", url="/v1/messages")
    headers = httpx2.Headers({"retry-after": retry_after})
    wait = client._calculate_retry_timeout(1, options, headers)  # type: ignore[attr-defined]
    assert wait == ANTHROPIC_MAX_WAIT_S


def test_short_waits_are_left_alone(monkeypatch: pytest.MonkeyPatch) -> None:
    client = _anthropic_client(monkeypatch)
    options = FinalRequestOptions.construct(method="post", url="/v1/messages")
    wait = client._calculate_retry_timeout(1, options, httpx2.Headers({"retry-after": "2"}))  # type: ignore[attr-defined]
    assert wait == 2
