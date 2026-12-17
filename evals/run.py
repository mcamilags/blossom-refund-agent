"""Run every eval case through the real agent flow and print the pass rate and the cost.

    uv run python -m evals.run

To measure what the per-step model choice saves, run it again with Sonnet classifying:

    ANTHROPIC_CLASSIFIER_MODEL_ID=claude-sonnet-5-5 uv run python -m evals.run

It calls the real LLM (it costs a few cents). New messages are inserted in a transaction that
is rolled back at the end: the database is left as it was.
"""

import asyncio
import sys
from collections import defaultdict
from dataclasses import dataclass
from decimal import Decimal

from agents.flow import FlowResult, run_flow
from db.config import get_settings
from db.models import Conversation, Message
from db.session import app_engine
from sqlalchemy import insert
from sqlalchemy.orm import Session

from evals.cases import CASES, EvalCase

# US$ per million tokens (input, output), Anthropic API list prices, December 2026.
PRICES = {
    "claude-haiku-5-5": (Decimal("0.10"), Decimal("0.50")),
    "claude-sonnet-5-5": (Decimal("2.00"), Decimal("10.00")),
}
REPLY_VERDICTS = {"refund", "exception", "decline"}


@dataclass
class Outcome:
    case: EvalCase
    result: FlowResult
    problems: list[str]


def score(case: EvalCase, result: FlowResult) -> list[str]:
    """What the agent got wrong on this case. Empty means it passed."""
    problems = []
    if result.verdict != case.verdict:
        problems.append(f"verdict {result.verdict}, expected {case.verdict}")
    if result.language != case.language:
        problems.append(f"language {result.language}, expected {case.language}")
    if case.reason and case.reason not in result.reason:
        problems.append(f"reason '{result.reason}', expected it to say '{case.reason}'")
    if case.verdict in REPLY_VERDICTS and result.verdict == case.verdict:
        if not result.policy:
            problems.append("no quoted rule")
        if not result.drafts or not all(result.drafts.values()):
            problems.append("missing a reply draft")
    return problems


def cost(model_id: str, input_tokens: int, output_tokens: int) -> Decimal | None:
    price = PRICES.get(model_id)
    if price is None:
        return None
    return (input_tokens * price[0] + output_tokens * price[1]) / 1_000_000


def _add_message(session: Session, case: EvalCase, id: int) -> int:
    assert case.member_id and case.sent, case.name
    values = dict(id=id, member_id=case.member_id, subject=case.subject,
                  status="waiting_for_bank", created_at=case.sent)  # fmt: skip
    session.execute(insert(Conversation).values(values))
    session.execute(
        insert(Message).values(
            id=id, conversation_id=id, author_id=str(case.member_id),
            body=case.body, created_at=case.sent,
        )
    )  # fmt: skip
    return id


async def run_all() -> list[Outcome]:
    outcomes = []
    with app_engine().connect() as conn:
        transaction = conn.begin()
        session = Session(bind=conn)
        try:
            for number, case in enumerate(CASES):
                id = case.conversation_id or _add_message(session, case, 900_000 + number)
                result = await run_flow(session, id)
                outcomes.append(Outcome(case, result, score(case, result)))
                print("." if not outcomes[-1].problems else "F", end="", flush=True)
        finally:
            session.close()
            transaction.rollback()  # the new messages never stay
    print()
    return outcomes


def report(outcomes: list[Outcome]) -> None:
    for outcome in outcomes:
        mark = "PASS" if not outcome.problems else "FAIL"
        detail = "; ".join(outcome.problems) or outcome.result.verdict
        print(f"{mark}  {outcome.case.name}: {detail}")

    passed = sum(not o.problems for o in outcomes)
    print(f"\nPass rate: {passed}/{len(outcomes)} ({passed / len(outcomes):.0%})")
    has_key = get_settings().typesafe_api_key.get_secret_value()
    jev = "on" if has_key else "off (no TYPESAFE_API_KEY)"
    print(f"Jev second look: {jev}")

    tokens: dict[str, list[int]] = defaultdict(lambda: [0, 0, 0])
    for outcome in outcomes:
        for step in outcome.result.steps:
            if step.model_id:
                tokens[step.model_id][0] += step.input_tokens
                tokens[step.model_id][1] += step.output_tokens
                tokens[step.model_id][2] += step.latency_ms
    print("\nModel               input  output  avg latency  cost (US$)")
    total = Decimal(0)
    for model_id, (inp, out, ms) in sorted(tokens.items()):
        calls = sum(s.model_id == model_id for o in outcomes for s in o.result.steps)
        price = cost(model_id, inp, out)
        total += price or 0
        shown = f"{price:.4f}" if price is not None else "no price"
        print(f"{model_id:<18} {inp:>6} {out:>7} {ms // max(calls, 1):>9} ms  {shown}")
    print(f"Total: US${total:.4f} for {len(outcomes)} cases")


def main() -> None:
    outcomes = asyncio.run(run_all())
    report(outcomes)
    sys.exit(0 if all(not o.problems for o in outcomes) else 1)


if __name__ == "__main__":
    main()
