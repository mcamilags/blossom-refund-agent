"""The agent flow, in a fixed order: classify -> investigate -> write.

Sequential on purpose: each step needs the one before. The LLM classifies and writes; plain
Python decides. Any failure, timeout or doubt stops the flow and hands the case to Luis as
manual review, with the reason in plain words. Nothing here moves money.

run_flow() only reads (pass agent_session()); record_run() saves the result with the app's
own user, so the agent's database user stays read-only.
"""

import time
from dataclasses import asdict, dataclass, field, replace
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any, Literal

from db.models import AgentRun
from sqlalchemy.orm import Session
from tools.bank_data import latest_member_message

from agents.classifier import classify
from agents.investigate import investigate
from agents.llm import LLMStepError, StepUsage, StructuredAgent
from agents.rules import Check
from agents.writer import WriterInput, write


@dataclass
class Step:
    label: str
    state: Literal["done", "failed"]
    model_id: str | None = None
    input_tokens: int = 0
    output_tokens: int = 0
    latency_ms: int = 0


@dataclass
class FlowResult:
    state: Literal["ready", "manual"]
    verdict: Literal["refund", "exception", "decline", "manual", "not_refund"]
    headline: str
    reason: str
    language: Literal["en", "es"] = "en"
    needs_supervisor: bool = False
    amount: Decimal | None = None
    checks: list[Check] = field(default_factory=list)
    policy: dict[str, str] | None = None  # {"quote", "source"}
    drafts: dict[str, str] | None = None  # {"approve", "reject"}
    error: str | None = None  # why an LLM step failed, in plain words
    steps: list[Step] = field(default_factory=list)


def _llm_step(label: str, usage: StepUsage) -> Step:
    return Step(
        label, "done", usage.model_id, usage.input_tokens, usage.output_tokens, usage.latency_ms
    )


def _manual(steps: list[Step], headline: str, reason: str, **extra: Any) -> FlowResult:
    return FlowResult("manual", "manual", headline, reason, steps=steps, **extra)


async def run_flow(
    read: Session,
    conversation_id: int,
    classifier: StructuredAgent | None = None,
    writer: StructuredAgent | None = None,
) -> FlowResult:
    """Run the whole flow on one conversation. Never raises for an LLM problem."""
    steps: list[Step] = []
    message = latest_member_message(read, conversation_id)
    if message is None:
        return _manual(steps, "Needs your review", "There's no message from the member yet.")

    # 1. Classify (Haiku): what is this, which language, is it trying to steer us?
    try:
        kind, usage = await classify(message.body, classifier)
    except LLMStepError as error:
        steps.append(Step("Reading the message", "failed"))
        return _manual(steps, "Needs your review", error.reason, error=error.reason)
    steps.append(_llm_step("Reading the message", usage))
    language = kind.language

    if kind.injection:
        reason = "The message tries to override the assistant's rules. We didn't act on it."
        safety = Check("safety", "Suspicious message", "fail", reason)
        return _manual(steps, "Not handled", reason, language=language, checks=[safety])
    if not kind.confident:
        reason = "We couldn't tell what the member is asking for."
        return _manual(steps, "Needs your review", reason, language=language)
    if kind.request != "fee_refund":
        return FlowResult(
            "ready", "not_refund", "Not a refund request", "This message isn't about a fee.",
            language=language, steps=steps,
        )  # fmt: skip

    # 2. Investigate (plain Python): this is where the money rules live.
    started = time.perf_counter()
    found = investigate(read, message)
    steps.append(Step("Checking the account", "done", latency_ms=_ms_since(started)))
    verdict = found.verdict
    # Luis sees the evidence whatever happens next.
    evidence = FlowResult(
        state="manual",
        verdict="manual",
        headline=verdict.headline,
        reason=verdict.reason,
        language=language,
        needs_supervisor=verdict.needs_supervisor,
        amount=-found.fee.amount if found.fee else None,
        checks=verdict.checks,
        steps=steps,
    )
    if found.fee is None or verdict.kind == "manual":
        return evidence

    # 3. Write (Sonnet): both replies and the policy rule, in the member's language.
    account = next(s.name for s in found.sub_accounts if s.id == found.fee.sub_account_id)
    case = WriterInput(
        language=language,
        verdict=verdict,
        amount=-found.fee.amount,
        fee_day=found.fee.date,
        account_name=account,
        refunds_used=len(found.refunds),
        body=message.body,
    )
    try:
        drafts, usage = await write(case, writer)
    except LLMStepError as error:
        steps.append(Step("Writing the reply", "failed"))
        return replace(
            evidence, headline="Needs your review", reason=error.reason, error=error.reason
        )
    steps.append(_llm_step("Writing the reply", usage))

    return replace(
        evidence,
        state="ready",
        verdict=verdict.kind,
        policy={"quote": drafts.rule.quote, "source": drafts.rule.source},
        drafts={"approve": drafts.approve, "reject": drafts.reject},
    )


def _ms_since(started: float) -> int:
    return int((time.perf_counter() - started) * 1000)


def record_run(app: Session, conversation_id: int, result: FlowResult) -> AgentRun:
    """Save one run, with tokens per step and in total. Uses the app's own database user."""
    steps = [asdict(step) for step in result.steps]
    run = AgentRun(
        conversation_id=conversation_id,
        status="done",
        verdict=result.verdict,
        result=_jsonable(asdict(result)),
        steps=steps,
        error=result.error,
        input_tokens=sum(step.input_tokens for step in result.steps),
        output_tokens=sum(step.output_tokens for step in result.steps),
        finished_at=datetime.now(UTC),
    )
    app.add(run)
    app.commit()
    return run


def _jsonable(value: Any) -> Any:
    """Decimals become strings, so money keeps its cents exactly in JSON."""
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, dict):
        return {k: _jsonable(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_jsonable(v) for v in value]
    return value
