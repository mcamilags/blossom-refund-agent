"""The agent's read-only queries, run as the agent's own database user."""

from collections.abc import Iterator
from datetime import date
from decimal import Decimal

import pytest
from db.models import Transaction
from sqlalchemy import Engine
from sqlalchemy.orm import Session
from tools.bank_data import (
    day_activity,
    fee_refunds_between,
    fees_between,
    latest_member_message,
    member_sub_accounts,
)

ANA = 301
ANA_CHECKING = 1302
MESSAGE_DAY = date(2026, 9, 15)


@pytest.fixture
def agent(agent_db: Engine, seeded: dict[str, int]) -> Iterator[Session]:
    with Session(agent_db) as session:
        yield session


def test_latest_member_message_skips_staff_replies(agent: Session) -> None:
    message = latest_member_message(agent, 5011)
    assert message is not None
    assert message.message_id == 9118  # 9119 is newer, but written by staff S14
    assert message.member_id == 288


def test_latest_member_message_is_none_without_member_messages(agent: Session) -> None:
    assert latest_member_message(agent, 5009) is None
    assert latest_member_message(agent, 999_999) is None


def test_member_sub_accounts_cover_every_account(agent: Session) -> None:
    subs = member_sub_accounts(agent, ANA)
    assert [(s.id, s.account_number) for s in subs] == [
        (1301, "884210"),
        (1302, "884210"),
        (1303, "884211"),
    ]
    assert subs[0].available == Decimal("210.40")


def test_day_activity_follows_posting_order(agent: Session) -> None:
    day = day_activity(agent, ANA_CHECKING, date(2026, 9, 14))
    assert [(p.order_in_day, p.amount) for p in day] == [
        (0, Decimal("-60.00")),
        (5, Decimal("-35.00")),
        (10, Decimal("1400.00")),
    ]


def test_day_activity_uses_posting_ref_not_id(app_db: Engine, seeded: dict[str, int]) -> None:
    """A row with a lower id but a later posting_ref must still come last."""
    with Session(app_db) as session:
        session.add(
            Transaction(
                id=1,
                sub_account_id=ANA_CHECKING,
                date=date(2026, 9, 14),
                description="Withdrawal ATM",
                amount=Decimal("-20.00"),
                balance_after=Decimal("1305.00"),
                posting_ref="20260914-0020",
            )
        )
        session.flush()
        day = day_activity(session, ANA_CHECKING, date(2026, 9, 14))
        assert [p.id for p in day] == [88001, 88002, 88003, 1]
        session.rollback()


def test_fees_in_the_week_before_the_message(agent: Session) -> None:
    fees = fees_between(agent, ANA, date(2026, 9, 8), MESSAGE_DAY)
    assert [(f.id, f.amount, f.date) for f in fees] == [
        (88002, Decimal("-35.00"), date(2026, 9, 14))
    ]


def test_no_fees_when_the_member_has_no_transactions(agent: Session) -> None:
    assert fees_between(agent, 254, date(2026, 9, 6), date(2026, 9, 13)) == []


def test_fee_refunds_count_every_account_and_fee_type(agent: Session) -> None:
    refunds = fee_refunds_between(agent, ANA, date(2025, 9, 15), MESSAGE_DAY)
    assert [(r.id, r.sub_account_id, r.amount) for r in refunds] == [
        (87390, 1301, Decimal("5.00")),
        (87410, 1302, Decimal("35.00")),
    ]


def test_fee_refunds_respect_the_window(agent: Session) -> None:
    refunds = fee_refunds_between(agent, ANA, date(2026, 2, 1), MESSAGE_DAY)
    assert [r.id for r in refunds] == [87410]


def test_a_paycheck_is_not_a_fee_refund(agent: Session) -> None:
    refunds = fee_refunds_between(agent, ANA, date(2026, 9, 14), date(2026, 9, 14))
    assert refunds == []
