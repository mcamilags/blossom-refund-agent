"""The writer step with a fake agent: no network."""

import asyncio
import json
from datetime import date
from decimal import Decimal

import pytest
from agents.llm import LLMStepError
from agents.policy import find_rule
from agents.rules import Check, Verdict, VerdictKind
from agents.writer import Draft, WriterInput, applicable_rules, build_prompt, write

from tests.fakes import FakeAgent

RULE = "Members in good standing can get up to 2 fee refunds a year."
CASE = WriterInput(
    language="es",
    verdict=Verdict(
        kind="exception",
        headline="Refund $35?",
        reason="A deposit came the same day, but the member has used 2 of 2 refunds this year.",
        needs_supervisor=False,
        checks=[Check("limit", "2 of 2 refunds used", "fail", "")],
    ),
    amount=Decimal("35.00"),
    fee_day=date(2026, 9, 14),
    account_name="Everyday Checking",
    refunds_used=2,
    body="Me cobraron un cargo y mi depósito llegó el mismo día.",
)


def draft(quote: str = RULE, approve: str = "Hola, te devolvimos $35.") -> Draft:
    return Draft(policy_quote=quote, approve=approve, reject="Hola, no podemos devolverlo.")


def test_find_rule_accepts_only_exact_rules() -> None:
    assert find_rule(f'  "{RULE}" ') is not None
    assert find_rule("Members can get up to 5 fee refunds a year.") is None


def test_the_prompt_carries_structured_facts_not_the_ui_headline() -> None:
    prompt = build_prompt(CASE)
    facts = json.loads(prompt.split("<case_facts>")[1].split("</case_facts>")[0])
    assert facts == {
        "language": "Spanish",
        "verdict": "exception",
        "amount": "$35",
        "fee_date": "September 14",
        "account": "Everyday Checking",
        "refunds_used": 2,
        "refund_limit": 2,
        "same_day_deposit": False,
        "unpaid_balance": False,
        "needs_supervisor": False,
    }
    assert "Refund $35?" not in prompt  # the UI headline stays out
    assert "<member_message>" in prompt


def test_the_prompt_carries_only_the_retrieved_policy_documents() -> None:
    documents = build_prompt(CASE).split("<policy_documents>")[1].split("</policy_documents>")[0]
    assert RULE in documents  # Ana is over the limit: the limit rule and what counts
    assert "counts toward the limit" in documents
    assert "same day would have covered" not in documents  # retrieved for refunds, not here
    assert "Fee refund policy, section 2" in documents


@pytest.mark.parametrize("reply", ["Hola, te devolvimos $500.", "Hola, tu sueldo de $1,400 llegó."])
def test_a_draft_cannot_mention_another_amount(reply: str) -> None:
    with pytest.raises(LLMStepError, match="amount that isn't the fee"):
        asyncio.run(write(CASE, FakeAgent(draft(approve=reply))))


def test_write_returns_both_replies_and_the_quoted_rule() -> None:
    drafts, usage = asyncio.run(write(CASE, FakeAgent(draft())))
    assert drafts.approve == "Hola, te devolvimos $35."
    assert drafts.rule.source == "Fee refund policy, section 2"
    assert usage.output_tokens == 30


def test_a_made_up_rule_goes_to_manual_review() -> None:
    with pytest.raises(LLMStepError, match="isn't in our policy"):
        asyncio.run(write(CASE, FakeAgent(draft(quote="Refunds are always free."))))


def test_an_empty_reply_goes_to_manual_review() -> None:
    with pytest.raises(LLMStepError, match="empty"):
        asyncio.run(write(CASE, FakeAgent(draft(approve="  "))))


def verdict_with(
    kind: VerdictKind, failed: tuple[str, ...] = (), supervisor: bool = False
) -> Verdict:
    checks = [Check(key, key, "fail", "") for key in failed]
    return Verdict(kind, "", "", supervisor, checks)


def test_applicable_rules_follow_the_verdict() -> None:
    assert applicable_rules(verdict_with("exception", ("limit",))) == {
        "refund_limit",
        "refund_count",
    }
    assert applicable_rules(verdict_with("refund")) == {
        "same_day_deposit",
        "refund_limit",
        "posting_order",
    }
    assert applicable_rules(verdict_with("decline", ("order",))) == {
        "same_day_deposit",
        "courtesy_pay",
        "posting_order",
    }
    assert applicable_rules(verdict_with("decline", ("debt",))) == {"good_standing"}
    assert "supervisor" in applicable_rules(verdict_with("refund", supervisor=True))


def test_a_real_rule_that_does_not_explain_the_verdict_goes_to_manual_review() -> None:
    same_day = (
        "We refund an overdraft fee when a deposit posted the same day would have covered "
        "the payment."
    )
    with pytest.raises(LLMStepError, match="doesn't explain this decision"):
        asyncio.run(write(CASE, FakeAgent(draft(quote=same_day))))  # Ana is over the limit
