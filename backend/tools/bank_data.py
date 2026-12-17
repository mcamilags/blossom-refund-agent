"""Read-only queries the agent uses to investigate a case.

They take a Session from db.session.agent_session(), so they run as the
read-only database user. They return plain, frozen records rather than ORM
objects, so nothing the agent holds can be written back by accident.

Order inside a day always comes from posting_ref (YYYYMMDD-order), never from
the date or the id: that is how the core banking system really posted them.
"""

from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal

from db.models import Account, Conversation, Message, SubAccount, Transaction
from sqlalchemy import Select, select
from sqlalchemy.orm import Session

# How the core banking system writes fees and fee refunds in `description`.
FEE_PATTERN = "Fee Withdrawal%"
FEE_REFUND_PATTERN = "%Fee Refund%"


@dataclass(frozen=True)
class CaseMessage:
    conversation_id: int
    member_id: int
    subject: str
    message_id: int
    body: str
    sent_at: datetime


@dataclass(frozen=True)
class SubAccountInfo:
    id: int
    account_number: str
    is_primary_account: bool
    type: str
    name: str
    balance: Decimal
    available: Decimal


@dataclass(frozen=True)
class Posting:
    id: int
    sub_account_id: int
    date: date
    description: str
    amount: Decimal
    balance_after: Decimal
    posting_ref: str

    @property
    def order_in_day(self) -> int:
        return int(self.posting_ref.split("-")[1])


def latest_member_message(session: Session, conversation_id: int) -> CaseMessage | None:
    """The newest message the member wrote. Staff messages (author S...) are skipped."""
    row = session.execute(
        select(Conversation, Message)
        .join(Message, Message.conversation_id == Conversation.id)
        .where(Conversation.id == conversation_id, ~Message.author_id.startswith("S"))
        .order_by(Message.created_at.desc(), Message.id.desc())
        .limit(1)
    ).first()
    if row is None:
        return None
    conversation, message = row
    return CaseMessage(
        conversation_id=conversation.id,
        member_id=conversation.member_id,
        subject=conversation.subject,
        message_id=message.id,
        body=message.body,
        sent_at=message.created_at,
    )


def member_sub_accounts(session: Session, member_id: int) -> list[SubAccountInfo]:
    """Every savings, checking and loan the member has, across all their accounts."""
    rows = session.execute(
        select(Account, SubAccount)
        .join(SubAccount, SubAccount.account_id == Account.id)
        .where(Account.member_id == member_id)
        .order_by(Account.is_primary.desc(), Account.id, SubAccount.id)
    ).all()
    return [
        SubAccountInfo(
            id=sub.id,
            account_number=account.account_number,
            is_primary_account=account.is_primary,
            type=sub.type,
            name=sub.name,
            balance=sub.balance,
            available=sub.available,
        )
        for account, sub in rows
    ]


def _member_postings(member_id: int) -> Select[Transaction]:
    return (
        select(Transaction)
        .join(SubAccount, SubAccount.id == Transaction.sub_account_id)
        .join(Account, Account.id == SubAccount.account_id)
        .where(Account.member_id == member_id)
        .order_by(Transaction.posting_ref, Transaction.id)
    )


def _postings(session: Session, query: Select[Transaction]) -> list[Posting]:
    return [
        Posting(
            id=t.id,
            sub_account_id=t.sub_account_id,
            date=t.date,
            description=t.description,
            amount=t.amount,
            balance_after=t.balance_after,
            posting_ref=t.posting_ref,
        )
        for t in session.scalars(query)
    ]


def fees_between(session: Session, member_id: int, start: date, end: date) -> list[Posting]:
    """Fees charged to the member from start to end, both days included."""
    query = _member_postings(member_id).where(
        Transaction.date.between(start, end),
        Transaction.amount < 0,
        Transaction.description.ilike(FEE_PATTERN),
    )
    return _postings(session, query)


def fee_refunds_between(session: Session, member_id: int, start: date, end: date) -> list[Posting]:
    """Fee refunds the member got from start to end, of any fee type and on any account."""
    query = _member_postings(member_id).where(
        Transaction.date.between(start, end),
        Transaction.amount > 0,
        Transaction.description.ilike(FEE_REFUND_PATTERN),
    )
    return _postings(session, query)


def day_activity(session: Session, sub_account_id: int, day: date) -> list[Posting]:
    """Everything that posted to one sub-account on one day, in the real posting order."""
    query = (
        select(Transaction)
        .where(Transaction.sub_account_id == sub_account_id, Transaction.date == day)
        .order_by(Transaction.posting_ref, Transaction.id)
    )
    return _postings(session, query)
