"""Timeouts and retries of every Bedrock call fit inside the step's total time limit."""

import pytest
from agents import llm
from agents.llm import CONNECT_TIMEOUT_S, backoff_budget_s, make_agent, read_timeout_s
from db.config import Settings


@pytest.mark.parametrize(("total", "attempts"), [(60, 3), (45, 2), (90, 4), (30, 1)])
def test_every_retry_fits_in_the_total(total: float, attempts: int) -> None:
    worst = attempts * (CONNECT_TIMEOUT_S + read_timeout_s(total, attempts))
    assert worst + backoff_budget_s(attempts) <= total + 1e-9


def test_the_default_budget() -> None:
    settings = Settings()
    assert (settings.llm_timeout_s, settings.llm_max_attempts) == (60, 3)
    assert backoff_budget_s(3) == 13  # (1 + 5) + (2 + 5): two waits, retry-after included
    assert read_timeout_s(60, 3) == pytest.approx(12.67, abs=0.01)


def test_a_budget_too_small_for_its_retries_is_refused() -> None:
    with pytest.raises(ValueError, match="LLM_TIMEOUT_S"):
        read_timeout_s(20, 3)


def test_the_bedrock_client_uses_the_budget(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(llm, "get_settings", lambda: Settings(llm_provider="bedrock"))
    agent = make_agent("us.anthropic.claude-haiku-5-5", "system", max_tokens=16)
    config = agent.model.client.meta.config  # type: ignore[attr-defined]
    assert config.connect_timeout == CONNECT_TIMEOUT_S
    assert config.read_timeout == pytest.approx(read_timeout_s(60, 3))
    assert config.retries == {"mode": "standard", "total_max_attempts": 3}  # first try included
