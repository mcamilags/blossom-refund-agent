"""Database tables.

Two schemas:
- core: the brief's five tables, exactly as given. They stand in for the core banking
  system and Magic's messages. The agent reads them with a read-only user.
- app:  what this app owns: who the members are by name, agent runs, Luis's decisions,
  refund requests to the core, and the audit log.

Money is NUMERIC(12, 2) and Decimal in Python, never float.
"""

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    MetaData,
    Numeric,
    String,
    Text,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

Money = Numeric(12, 2)

# Stable constraint names, so migrations are predictable.
NAMING = {
    "ix": "ix_%(table_name)s_%(column_0_name)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING)


# --- core: the brief's tables ------------------------------------------------------------


class Conversation(Base):
    """A message thread between a member and the credit union. One case = one conversation."""

    __tablename__ = "conversations"
    __table_args__ = (
        CheckConstraint(
            "status IN ('waiting_for_bank', 'waiting_for_member', 'read_by_bank', 'closed')",
            name="status",
        ),
        {"schema": "core"},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    member_id: Mapped[int] = mapped_column(Integer, index=True)
    subject: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(32))
    created_at: Mapped[datetime] = mapped_column(DateTime)


class Message(Base):
    __tablename__ = "messages"
    __table_args__ = {"schema": "core"}

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    conversation_id: Mapped[int] = mapped_column(ForeignKey("core.conversations.id"), index=True)
    # A member id, or a staff id starting with S. Not a foreign key, as in the brief.
    author_id: Mapped[str] = mapped_column(String(32))
    body: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime)


class Account(Base):
    """A member's membership account. A member can have more than one."""

    __tablename__ = "accounts"
    __table_args__ = {"schema": "core"}

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    member_id: Mapped[int] = mapped_column(Integer, index=True)
    credit_union_id: Mapped[int] = mapped_column(Integer)
    account_number: Mapped[str] = mapped_column(String(32))  # text: may start with zeros
    is_primary: Mapped[bool]


class SubAccount(Base):
    """Savings, checking or loan inside a membership account."""

    __tablename__ = "sub_accounts"
    __table_args__ = (
        CheckConstraint("type IN ('SAVINGS', 'CHECKING', 'LOAN')", name="type"),
        {"schema": "core"},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    account_id: Mapped[int] = mapped_column(ForeignKey("core.accounts.id"), index=True)
    type: Mapped[str] = mapped_column(String(16))
    name: Mapped[str] = mapped_column(Text)
    balance: Mapped[Decimal] = mapped_column(Money)
    available: Mapped[Decimal] = mapped_column(Money)


class Transaction(Base):
    """Every movement of money, as the core reports it. posting_ref = date + order in the day."""

    __tablename__ = "transactions"
    __table_args__ = (
        CheckConstraint(r"posting_ref ~ '^\d{8}-\d{4}$'", name="posting_ref_format"),
        Index("ix_transactions_sub_account_date", "sub_account_id", "date"),
        {"schema": "core"},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    sub_account_id: Mapped[int] = mapped_column(ForeignKey("core.sub_accounts.id"))
    date: Mapped[date] = mapped_column(Date)
    description: Mapped[str] = mapped_column(Text)
    amount: Mapped[Decimal] = mapped_column(Money)  # negative = money out
    balance_after: Mapped[Decimal] = mapped_column(Money)
    posting_ref: Mapped[str] = mapped_column(String(13))


# --- app: what this app owns -------------------------------------------------------------


class MemberProfile(Base):
    """Display names Luis sees in Magic. The brief has no customers table, so the app keeps
    names here. The agent never reads this table: it doesn't need names to decide."""

    __tablename__ = "member_profiles"
    __table_args__ = {"schema": "app"}

    member_id: Mapped[int] = mapped_column(Integer, primary_key=True)
    display_name: Mapped[str] = mapped_column(Text)


class AgentRun(Base):
    """One run of the agent flow on a conversation. Survives restarts."""

    __tablename__ = "agent_runs"
    __table_args__ = (
        CheckConstraint("status IN ('running', 'done', 'failed')", name="status"),
        # One running run per conversation; finished ones stay as history (migration 0002).
        Index(
            "uq_agent_runs_one_running",
            "conversation_id",
            unique=True,
            postgresql_where=text("status = 'running'"),
        ),
        {"schema": "app"},
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID, primary_key=True, default=uuid.uuid4)
    conversation_id: Mapped[int] = mapped_column(ForeignKey("core.conversations.id"), index=True)
    status: Mapped[str] = mapped_column(String(16), default="running")
    verdict: Mapped[str | None] = mapped_column(String(16))
    result: Mapped[dict[str, Any] | None] = mapped_column(JSONB)  # what the UI shows
    steps: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, default=list)  # live progress
    error: Mapped[str | None] = mapped_column(Text)  # plain words, shown to Luis
    input_tokens: Mapped[int] = mapped_column(Integer, default=0)
    output_tokens: Mapped[int] = mapped_column(Integer, default=0)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Decision(Base):
    """Luis's call on a conversation. One per conversation; the idempotency key makes a
    repeated request return the same decision instead of creating a second one."""

    __tablename__ = "decisions"
    __table_args__ = (
        CheckConstraint("action IN ('approve', 'edit', 'reject')", name="action"),
        {"schema": "app"},
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID, primary_key=True, default=uuid.uuid4)
    conversation_id: Mapped[int] = mapped_column(ForeignKey("core.conversations.id"), unique=True)
    run_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("app.agent_runs.id"))
    idempotency_key: Mapped[str] = mapped_column(String(64), unique=True)
    action: Mapped[str] = mapped_column(String(8))
    reply: Mapped[str] = mapped_column(Text)
    decided_by: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class RefundRequest(Base):
    """The one explicit refund action, sent to the core banking system. At most one per
    decision, enforced by the unique constraint."""

    __tablename__ = "refund_requests"
    __table_args__ = (
        CheckConstraint("amount > 0", name="positive_amount"),
        CheckConstraint("status IN ('pending', 'posted', 'failed')", name="status"),
        {"schema": "app"},
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID, primary_key=True, default=uuid.uuid4)
    decision_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("app.decisions.id"), unique=True)
    sub_account_id: Mapped[int] = mapped_column(ForeignKey("core.sub_accounts.id"))
    fee_transaction_id: Mapped[int] = mapped_column(ForeignKey("core.transactions.id"), unique=True)
    amount: Mapped[Decimal] = mapped_column(Money)
    status: Mapped[str] = mapped_column(String(16), default="pending")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class AuditEvent(Base):
    """Who did what, when and why. Append only."""

    __tablename__ = "audit_events"
    __table_args__ = {"schema": "app"}

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    actor: Mapped[str] = mapped_column(String(64))  # "agent" or a staff name
    action: Mapped[str] = mapped_column(String(64))
    conversation_id: Mapped[int | None] = mapped_column(Integer, index=True)
    details: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
