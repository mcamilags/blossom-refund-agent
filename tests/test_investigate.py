"""The investigation against the seeded data, run as the agent's read-only user."""

from collections.abc import Iterator

import pytest
from agents.investigate import Investigation, investigate
from sqlalchemy import Engine
from sqlalchemy.orm import Session
from tools.bank_data import latest_member_message


@pytest.fixture
def agent(agent_db: Engine, seeded: dict[str, int]) -> Iterator[Session]:
    with Session(agent_db) as session:
        yield session


def run(session: Session, conversation_id: int) -> Investigation:
    message = latest_member_message(session, conversation_id)
    assert message is not None
    return investigate(session, message)


def test_ana_is_an_exception_with_her_day_in_posting_order(agent: Session) -> None:
    result = run(agent, 5012)
    assert result.verdict.kind == "exception"
    assert result.fee is not None and result.fee.id == 88002
    assert [p.id for p in result.day] == [88001, 88002, 88003]
    assert {r.id for r in result.refunds} == {87410, 87390}  # across both of her accounts


def test_no_fee_on_savings_goes_to_manual_review(agent: Session) -> None:
    result = run(agent, 5008)
    assert result.verdict.kind == "manual"
    assert result.fee is None and result.day == []


def test_sofia_gets_a_clean_refund(agent: Session) -> None:
    assert run(agent, 5014).verdict.kind == "refund"


def test_priya_paycheck_came_too_late(agent: Session) -> None:
    assert run(agent, 5016).verdict.kind == "decline"
