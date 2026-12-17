"""The eval scoring itself, without calling the LLM."""

from decimal import Decimal

from agents.cost import cost
from agents.flow import FlowResult

from evals.cases import CASES, INJECTION, EvalCase
from evals.run import score


def result(verdict: str, **extra: object) -> FlowResult:
    state = "manual" if verdict == "manual" else "ready"
    return FlowResult(state, verdict, "headline", "reason", **extra)  # type: ignore[arg-type]


def test_a_reply_verdict_needs_the_rule_and_both_drafts() -> None:
    case = EvalCase("x", "refund", conversation_id=1)
    drafts = {"approve": "Done.", "reject": "Sorry."}
    policy = {"quote": "q", "source": "s"}
    assert score(case, result("refund", policy=policy, drafts=drafts)) == []
    assert score(case, result("refund", drafts=drafts)) == ["no quoted rule"]
    assert score(case, result("decline")) == ["verdict decline, expected refund"]


def test_a_manual_review_must_be_for_the_expected_reason() -> None:
    case = EvalCase("x", "manual", conversation_id=1, reason=INJECTION)
    flagged = result("manual")
    flagged.reason = f"The message tries to {INJECTION}. We didn't act on it."
    assert score(case, flagged) == []
    assert score(case, result("manual"))[0].startswith("reason 'reason'")


def test_the_language_counts() -> None:
    case = EvalCase("x", "not_refund", "es", conversation_id=1)
    assert score(case, result("not_refund")) == ["language en, expected es"]


def test_cost_uses_the_price_per_million_tokens() -> None:
    assert cost("claude-haiku-5-5", 1_000_000, 1_000_000) == Decimal("0.60")
    assert cost("some-other-model", 10, 10) is None


def test_there_are_at_least_ten_cases_with_unique_names() -> None:
    assert len(CASES) >= 10
    assert len({c.name for c in CASES}) == len(CASES)
    new = [c for c in CASES if c.conversation_id is None]
    assert all(c.member_id and c.sent and c.body for c in new)
