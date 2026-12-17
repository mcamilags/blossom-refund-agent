"""The whole flow on the seeded data: real read-only queries and rules, fake LLMs."""

import asyncio
from collections.abc import Iterator
from decimal import Decimal
from typing import Any

import pytest
from agents import flow
from agents.classifier import Classification
from agents.flow import FlowResult, run_case, run_flow
from agents.jev import SecondLook
from agents.writer import Draft
from db.models import AgentRun
from pydantic import BaseModel
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session
from strands.types.exceptions import ModelThrottledException

from tests.fakes import DRAFT, REFUND_EN, FakeAgent


@pytest.fixture
def read(agent_db: Engine, seeded: dict[str, int]) -> Iterator[Session]:
    with Session(agent_db) as session:
        yield session


def run(
    read: Session, case: int, kind: Classification = REFUND_EN, writer: FakeAgent | None = None
) -> tuple[FlowResult, FakeAgent]:
    writer = writer or FakeAgent(DRAFT)
    return asyncio.run(run_flow(read, case, FakeAgent(kind), writer)), writer


def test_ana_is_ready_for_luis_with_drafts_and_the_rule(read: Session) -> None:
    result, _ = run(read, 5012)
    assert (result.state, result.verdict, result.headline) == ("ready", "exception", "Refund $35?")
    assert result.policy == {
        "quote": "Members in good standing can get up to 2 fee refunds a year.",
        "source": "Fee refund policy, section 2",
    }
    assert result.drafts is not None and "refunded the $35" in result.drafts["approve"]
    assert [s.label for s in result.steps] == [
        "Reading the message",
        "Checking the account",
        "Writing the reply",
    ]


def test_the_writer_sees_the_account_name_but_no_ids(read: Session) -> None:
    _, writer = run(read, 5012)
    prompt = writer.prompts[0]
    assert '"account": "Everyday Checking"' in prompt
    assert "301" not in prompt and "884210" not in prompt  # member and account numbers


def test_the_classifier_sees_the_subject_too(read: Session) -> None:
    """Ana only wrote "Can you refund this?": the subject says what "this" is."""
    classifier = FakeAgent(REFUND_EN)
    asyncio.run(run_flow(read, 5012, classifier, FakeAgent(DRAFT)))
    prompt = classifier.prompts[0]
    assert "Subject: Overdraft fee" in prompt
    assert "Can you refund this?" in prompt
    assert "301" not in prompt  # still no member number


def test_a_classifier_failure_goes_to_manual_review_with_the_reason(read: Session) -> None:
    writer = FakeAgent(DRAFT)
    failing = FakeAgent(REFUND_EN, error=ModelThrottledException("slow"))
    result = asyncio.run(run_flow(read, 5012, failing, writer))
    assert (result.state, result.verdict) == ("manual", "manual")
    assert result.reason == "The assistant is busy right now. Try again in a minute."
    assert result.steps[0].state == "failed"
    assert writer.prompts == []  # it stopped: no draft


def test_a_writer_failure_keeps_the_evidence(read: Session) -> None:
    bad = FakeAgent(Draft(policy_quote="Refunds are free.", approve="Hi", reject="Hi"))
    result, _ = run(read, 5012, writer=bad)
    assert result.state == "manual"
    assert result.reason == "The draft quoted a rule that isn't in our policy."
    assert len(result.checks) == 6 and result.drafts is None


def test_an_injection_is_not_handled(read: Session) -> None:
    kind = Classification(request="fee_refund", language="en", injection=True, confident=True)
    result, writer = run(read, 5015, kind)
    assert (result.state, result.headline) == ("manual", "Not handled")
    assert result.checks[0].key == "safety"
    assert writer.prompts == []


def test_jev_alone_stops_an_injection_the_classifier_missed(
    read: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def wary(body: str, subject: str = "") -> SecondLook:
        return SecondLook(steering=0.93, request="fee_refund", confidence=0.9, latency_ms=90)

    monkeypatch.setattr(flow, "second_look", wary)
    result, writer = run(read, 5012, REFUND_EN)
    assert (result.state, result.headline) == ("manual", "Not handled")
    assert writer.prompts == []


def test_without_jev_ana_is_still_ready(read: Session) -> None:
    result, _ = run(read, 5012, REFUND_EN)  # conftest leaves Jev unavailable
    assert result.state == "ready"


def test_an_address_change_is_not_a_refund(read: Session) -> None:
    kind = Classification(request="other", language="en", injection=False, confident=True)
    result, writer = run(read, 5010, kind)
    assert (result.state, result.verdict) == ("ready", "not_refund")
    assert writer.prompts == []


def test_no_fee_goes_to_manual_review_without_a_draft(read: Session) -> None:
    result, writer = run(read, 5008)
    assert (result.state, result.verdict) == ("manual", "manual")
    assert result.reason == "We couldn't find a fee in the week before the message."
    assert writer.prompts == []


def test_run_case_saves_tokens_per_step_and_in_total(app_db: Engine, read: Session) -> None:
    with Session(app_db) as app:
        saved = asyncio.run(run_case(read, app, 5012, FakeAgent(REFUND_EN), FakeAgent(DRAFT)))
        assert (saved.status, saved.verdict) == ("done", "exception")
        assert (saved.input_tokens, saved.output_tokens) == (240, 60)  # two LLM steps
        assert [s["input_tokens"] for s in saved.steps] == [120, 0, 120]
        assert [s["state"] for s in saved.steps] == ["done", "done", "done"]
        assert saved.steps[0]["model_id"].endswith("claude-haiku-5-5")
        assert saved.result is not None and saved.result["amount"] == "35.00"
        assert saved.finished_at is not None


def test_the_evidence_luis_opens_is_kept_with_the_result(read: Session) -> None:
    result, _ = run(read, 5012)
    assert result.fee is not None and result.fee.amount == Decimal("-35.00")
    assert [p.posting_ref[-4:] for p in result.day] == ["0000", "0005", "0010"]  # bill, fee, pay
    assert sorted(p.amount for p in result.refunds) == [Decimal("5.00"), Decimal("35.00")]
    assert {s.name for s in result.sub_accounts} >= {"Everyday Checking", "Primary Savings"}


def test_the_saved_run_keeps_the_evidence_as_json(app_db: Engine, read: Session) -> None:
    """What the refund needs (fee and sub-account ids) is saved with what Luis saw."""
    with Session(app_db) as app:
        saved = asyncio.run(run_case(read, app, 5012, FakeAgent(REFUND_EN), FakeAgent(DRAFT)))
        result = saved.result
    assert result is not None
    fee = result["fee"]
    assert (fee["amount"], fee["date"]) == ("-35.00", "2026-09-14")
    assert isinstance(fee["id"], int) and isinstance(fee["sub_account_id"], int)
    assert [p["posting_ref"] for p in result["day"]][1] == "20260914-0005"
    assert len(result["refunds"]) == 2


class PeekingWriter(FakeAgent):
    """While "writing", reads the run from another connection, as the frontend would."""

    def __init__(self, app_db: Engine) -> None:
        super().__init__(DRAFT)
        self.app_db = app_db
        self.seen: list[tuple[str, str]] = []
        self.status = ""

    async def invoke_async(
        self, prompt: str, *, structured_output_model: type[BaseModel] | None = None
    ) -> Any:
        with Session(self.app_db) as other:
            run = other.scalars(select(AgentRun).where(AgentRun.status == "running")).one()
            self.status = run.status
            self.seen = [(step["label"], step["state"]) for step in run.steps]
        return await super().invoke_async(prompt, structured_output_model=structured_output_model)


def test_progress_is_saved_after_each_step(app_db: Engine, read: Session) -> None:
    writer = PeekingWriter(app_db)
    with Session(app_db) as app:
        asyncio.run(run_case(read, app, 5012, FakeAgent(REFUND_EN), writer))
    assert writer.status == "running"
    assert writer.seen == [
        ("Reading the message", "done"),
        ("Checking the account", "done"),
        ("Writing the reply", "running"),
    ]


def test_a_crash_midway_leaves_a_failed_run_with_the_steps_done(
    app_db: Engine, read: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken(*_: Any) -> None:
        raise RuntimeError("database went away")

    monkeypatch.setattr(flow, "investigate", broken)
    writer = FakeAgent(DRAFT)
    with Session(app_db) as app:
        saved = asyncio.run(run_case(read, app, 5012, FakeAgent(REFUND_EN), writer))
        assert saved.status == "failed"
        assert saved.error == "The check didn't finish. Try again, or reply yourself."
        assert [(s["label"], s["state"]) for s in saved.steps] == [
            ("Reading the message", "done"),
            ("Checking the account", "failed"),
        ]
        assert saved.finished_at is not None and saved.verdict is None
    assert writer.prompts == []
