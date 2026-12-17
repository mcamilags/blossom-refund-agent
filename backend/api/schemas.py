"""The API contract: a field-for-field copy of frontend/src/api/types.ts.

Used as response models, so FastAPI checks every response against the contract. Fields are
camelCase on the wire; optional ones are left out when empty, like `undefined` in TypeScript.
"""

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints
from pydantic.alias_generators import to_camel

CaseState = Literal["new", "running", "ready", "manual", "done"]
VerdictKind = Literal["refund", "exception", "decline", "manual", "not_refund"]
Action = Literal["approve", "edit", "reject"]

MAX_REPLY = 2000  # characters; a reply to a member is a few sentences


class Model(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)


class CaseSummary(Model):
    id: int
    member_name: str
    subject: str
    preview: str
    received_at: str
    state: CaseState
    verdict: VerdictKind | None = None
    needs_supervisor: bool | None = None


class Check(Model):
    key: str
    label: str
    result: Literal["pass", "fail", "unknown"]
    detail: str


class Posting(Model):
    order: int
    date: str
    description: str
    amount: float
    balance_after: float
    is_fee: bool | None = None


class PastRefund(Model):
    date: str
    description: str
    amount: float
    account_name: str
    counts: bool


class RunStep(Model):
    label: str
    state: Literal["waiting", "running", "done", "failed"]


class Run(Model):
    state: Literal["idle", "running", "done", "failed"]
    steps: list[RunStep]
    error: str | None = None
    cost: float | None = None  # US$, once the run is done; None when a model has no price


class Message(Model):
    body: str
    language: Literal["en", "es"]


class Account(Model):
    name: str
    last4: str


class AccountBalance(Account):
    balance: float


class Policy(Model):
    quote: str
    source: str


class Drafts(Model):
    approve: str
    reject: str


class Decision(Model):
    action: Action
    by: str
    at: str
    reply: str


class HistoryItem(Model):
    at: str
    who: str
    what: str
    why: str | None = None


class CaseDetail(Model):
    id: int
    member_name: str
    subject: str
    received_at: str
    state: CaseState
    needs_supervisor: bool | None = None
    message: Message
    account: Account | None = None
    accounts: list[AccountBalance] | None = None
    run: Run
    verdict: VerdictKind | None = None
    headline: str | None = None
    reason: str | None = None
    amount: float | None = None
    day: list[Posting] | None = None
    past_refunds: list[PastRefund] | None = None
    checks: list[Check] | None = None
    policy: Policy | None = None
    drafts: Drafts | None = None
    decision: Decision | None = None
    history: list[HistoryItem] | None = None


class DecisionInput(Model):
    """What Luis sends. Anything else is refused with a 422."""

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True, extra="forbid")

    action: Action
    reply: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=MAX_REPLY)
    ]
    idempotency_key: str = Field(min_length=8, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")
