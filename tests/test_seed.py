from collections import defaultdict
from decimal import Decimal

from db.models import Conversation, SubAccount, Transaction
from db.seed import TABLES, seed
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session


def test_seed_loads_every_row(seeded: dict[str, int]) -> None:
    assert seeded == {model.__tablename__: len(rows) for model, rows in TABLES}


def test_seed_can_run_twice_without_duplicates(app_db: Engine, seeded: dict[str, int]) -> None:
    assert set(seed(app_db).values()) == {0}


def test_seed_keeps_anas_case_exactly_as_the_brief(app_db: Engine, seeded: dict[str, int]) -> None:
    with Session(app_db) as session:
        day = session.scalars(
            select(Transaction).where(Transaction.sub_account_id == 1302).order_by(Transaction.id)
        ).all()
        assert [(t.id, t.amount, t.posting_ref) for t in day if t.id >= 88001] == [
            (88001, Decimal("-60.00"), "20260914-0000"),
            (88002, Decimal("-35.00"), "20260914-0005"),
            (88003, Decimal("1400.00"), "20260914-0010"),
        ]
        assert session.get_one(Conversation, 5012).member_id == 301
        assert session.get_one(SubAccount, 1301).available == Decimal("210.40")


def test_seed_balances_add_up_within_each_day(app_db: Engine, seeded: dict[str, int]) -> None:
    """Each transaction's balance_after is the previous one plus its amount."""
    with Session(app_db) as session:
        days: dict[tuple[int, str], list[Transaction]] = defaultdict(list)
        for t in session.scalars(select(Transaction).order_by(Transaction.posting_ref)):
            days[(t.sub_account_id, t.posting_ref[:8])].append(t)
    for transactions in days.values():
        for before, after in zip(transactions, transactions[1:], strict=False):
            assert before.balance_after + after.amount == after.balance_after, after.id
