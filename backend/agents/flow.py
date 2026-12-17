"""The agent flow, in a fixed order: classify -> investigate -> write.

Sequential on purpose: each step needs the one before. The LLM classifies and writes; plain
Python decides. Any failure, timeout or doubt stops the flow and hands the case to Luis as
manual review, with the reason in plain words. Nothing here moves money.

run_flow() only reads (pass agent_session()). run_case() wraps it and saves the run with the
app's own user, after every step, so the screen can show progress live and the agent's
database user stays read-only.
"""

import asyncio
import logging
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass, field, replace
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any, Literal

from db.config import get_settings
from db.models import AgentRun
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from tools.bank_data import Posting, SubAccountInfo, latest_member_message

from agents.classifier import classify
from agents.investigate import investigate
from agents.jev import combine, second_look
from agents.llm import LLMStepError, StepUsage, StructuredAgent
from agents.rules import Check
from agents.writer import WriterInput, write

log = logging.getLogger(__name__)

CRASHED = "The check didn't finish. Try again, or reply yourself."
RESTARTED = "The check stopped when the app restarted. Try again."
STALLED = "The check stopped before finishing. Try again."


@dataclass
class Step:
    label: str
    state: Literal["running", "done", "failed"]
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
    # The evidence Luis can open, as the queries returned it. The refund uses fee's ids,
    # so Luis approves exactly what he saw, even if the data changes afterwards.
    fee: Posting | None = None
    day: list[Posting] = field(default_factory=list)  # the fee's day, in posting order
    refunds: list[Posting] = field(default_factory=list)  # fee refunds that count
    sub_accounts: list[SubAccountInfo] = field(default_factory=list)


OnStep = Callable[[list[Step]], None]


class _Progress:
    """The steps so far. Tells on_step every time one starts or ends."""

    def __init__(self, on_step: OnStep | None) -> None:
        self.steps: list[Step] = []
        self._on_step = on_step

    def _tell(self) -> None:
        if self._on_step:
            self._on_step(self.steps)

    def begin(self, label: str) -> Step:
        step = Step(label, "running")
        self.steps.append(step)
        self._tell()
        return step

    def done(self, step: Step, usage: StepUsage | None = None, latency_ms: int = 0) -> None:
        step.state = "done"
        if usage:
            step.model_id = usage.model_id
            step.input_tokens, step.output_tokens = usage.input_tokens, usage.output_tokens
            latency_ms = usage.latency_ms
        step.latency_ms = latency_ms
        self._log(step)
        self._tell()

    def _log(self, step: Step) -> None:
        fields = {"step": step.label, "state": step.state, "model_id": step.model_id,
                  "latency_ms": step.latency_ms, "input_tokens": step.input_tokens,
                  "output_tokens": step.output_tokens}  # fmt: skip
        log.info("step", extra=fields)

    def failed(self, step: Step) -> None:
        step.state = "failed"
        self._log(step)
        self._tell()


def _manual(steps: list[Step], headline: str, reason: str, **extra: Any) -> FlowResult:
    return FlowResult("manual", "manual", headline, reason, steps=steps, **extra)


async def run_flow(
    read: Session,
    conversation_id: int,
    classifier: StructuredAgent | None = None,
    writer: StructuredAgent | None = None,
    on_step: OnStep | None = None,
) -> FlowResult:
    """Run the whole flow on one conversation. Never raises for an LLM problem."""
    progress = _Progress(on_step)
    steps = progress.steps
    message = latest_member_message(read, conversation_id)
    if message is None:
        return _manual(steps, "Needs your review", "There's no message from the member yet.")

    # 1. Classify (Haiku): what is this, which language, is it trying to steer us?
    # Jev takes a second look at the same words in parallel, so it adds no wait.
    step = progress.begin("Reading the message")
    try:
        (kind, usage), look = await asyncio.gather(
            classify(message.body, classifier, subject=message.subject),
            second_look(message.body, message.subject),
        )
    except LLMStepError as error:
        progress.failed(step)
        return _manual(steps, "Needs your review", error.reason, error=error.reason)
    progress.done(step, usage)
    kind = combine(kind, look)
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
    step = progress.begin("Checking the account")
    started = time.perf_counter()
    found = investigate(read, message)
    progress.done(step, latency_ms=int((time.perf_counter() - started) * 1000))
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
        fee=found.fee,
        day=found.day,
        refunds=found.refunds,
        sub_accounts=found.sub_accounts,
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
    step = progress.begin("Writing the reply")
    try:
        drafts, usage = await write(case, writer)
    except LLMStepError as error:
        progress.failed(step)
        return replace(
            evidence, headline="Needs your review", reason=error.reason, error=error.reason
        )
    progress.done(step, usage)

    return replace(
        evidence,
        state="ready",
        verdict=verdict.kind,
        policy={"quote": drafts.rule.quote, "source": drafts.rule.source},
        drafts={"approve": drafts.approve, "reject": drafts.reject},
    )


async def run_case(
    read: Session,
    app: Session,
    conversation_id: int,
    classifier: StructuredAgent | None = None,
    writer: StructuredAgent | None = None,
) -> AgentRun:
    """Start a run and execute it right away (see start_run and execute_run)."""
    run, _ = start_run(app, conversation_id)
    return await execute_run(read, app, run, classifier, writer)


def stall_after() -> timedelta:
    """Longer than any run can take: both LLM steps at their limit, plus room for the database."""
    # shortcut: a time rule, not a heartbeat; add heartbeats when runs move to a worker queue.
    return timedelta(seconds=2 * get_settings().llm_timeout_s + 60)


def is_stalled(run: AgentRun, now: datetime | None = None) -> bool:
    """A run still "running" past the longest possible check: its task died without a word."""
    now = now or datetime.now(UTC)
    return run.status == "running" and run.started_at < now - stall_after()


def end_run(run: AgentRun, reason: str) -> None:
    """Mark a run failed with a plain reason; steps still running are marked failed too."""
    run.status, run.error, run.finished_at = "failed", reason, datetime.now(UTC)
    run.steps = [
        {**step, "state": "failed"} if step["state"] == "running" else step for step in run.steps
    ]


def start_run(app: Session, conversation_id: int) -> tuple[AgentRun, bool]:
    """Create the conversation's running run, or return the one already going.

    The database decides (unique index on running runs), so two clicks at the same moment
    start one run. A stalled run is ended first, so no conversation stays blocked.
    Returns (run, created).
    """
    stalled = select(AgentRun).where(
        AgentRun.conversation_id == conversation_id,
        AgentRun.status == "running",
        AgentRun.started_at < datetime.now(UTC) - stall_after(),
    )
    for old in app.scalars(stalled):
        end_run(old, STALLED)
    run = AgentRun(conversation_id=conversation_id, status="running", steps=[])
    app.add(run)
    try:
        app.commit()
        return run, True
    except IntegrityError:
        app.rollback()
    running = select(AgentRun).where(
        AgentRun.conversation_id == conversation_id, AgentRun.status == "running"
    )
    return app.scalars(running).one(), False


def fail_stale_runs(app: Session) -> int:
    """At start-up, end runs a restart cut short, so they don't block their conversation."""
    stale = app.scalars(select(AgentRun).where(AgentRun.status == "running")).all()
    for run in stale:
        end_run(run, RESTARTED)
    app.commit()
    return len(stale)


async def execute_run(
    read: Session,
    app: Session,
    run: AgentRun,
    classifier: StructuredAgent | None = None,
    writer: StructuredAgent | None = None,
) -> AgentRun:
    """Run the flow and keep app.agent_runs up to date after every step.

    `read` is the agent's read-only session; `app` is the app's own, the only one that writes.
    Anything unexpected (a bug, the database going away) ends the run as "failed" with the
    steps done so far and a plain message, never a stack trace.
    """
    conversation_id = run.conversation_id
    seen: list[Step] = []

    def save_steps(steps: list[Step]) -> None:
        seen[:] = steps
        run.steps = [asdict(step) for step in steps]  # a new list, so SQLAlchemy sees the change
        app.commit()

    try:
        result = await run_flow(read, conversation_id, classifier, writer, on_step=save_steps)
    except Exception as error:
        log.exception("Agent run crashed: %s", type(error).__name__)
        app.rollback()
        for step in seen:
            if step.state == "running":
                step.state = "failed"
        run.status, run.error = "failed", CRASHED
        run.steps = [asdict(step) for step in seen]
        run.finished_at = datetime.now(UTC)
        app.commit()
        return run

    run.status = "done"
    run.verdict = result.verdict
    run.result = _jsonable(asdict(result))
    run.steps = [asdict(step) for step in result.steps]
    run.error = result.error
    run.input_tokens = sum(step.input_tokens for step in result.steps)
    run.output_tokens = sum(step.output_tokens for step in result.steps)
    run.finished_at = datetime.now(UTC)
    app.commit()
    return run


def _jsonable(value: Any) -> Any:
    """Decimals become strings, so money keeps its cents exactly in JSON. Dates become ISO."""
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, dict):
        return {k: _jsonable(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_jsonable(v) for v in value]
    return value
