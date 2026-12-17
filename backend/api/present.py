"""Turn stored facts into what Luis sees. Pure functions: no database, no LLM.

The agent run keeps raw facts (core descriptions, ids, Decimal as text). Here they become the
contract's shapes, in plain words, with no internal ids: last 4 digits of an account at most.
"""

import re
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from agents.cost import run_cost
from agents.flow import STALLED, is_stalled
from db.models import AgentRun, AuditEvent, Decision
from tools.bank_data import CaseMessage

from api import schemas

PLANNED_STEPS = ["Reading the message", "Checking the account", "Writing the reply"]
UNKNOWN_MEMBER = "Unknown member"
STAFF = "Luis"  # shortcut: no login yet; take the name from the session once there is one

# Core description -> plain words. First match wins; group 1 is the counterparty.
_PATTERNS = [
    (re.compile(r"^Deposit ACH (.+?)\*PAYROLL$", re.I), "Paycheck from {}"),
    (re.compile(r"^Deposit Fee Refund (.+)$", re.I), "{} refund"),
    (re.compile(r"^Fee Withdrawal ; (.+)$", re.I), "{}"),
    (re.compile(r"^Withdrawal Debit Card (.+)$", re.I), "Card payment to {}"),
    (re.compile(r"^Withdrawal ACH (.+)$", re.I), "Payment to {}"),
]


def plain_description(raw: str) -> str:
    """'Deposit ACH ACME LOGISTICS*PAYROLL' -> 'Paycheck from Acme Logistics'.

    Unknown formats pass through unchanged rather than guessed.
    """
    for pattern, template in _PATTERNS:
        if match := pattern.match(raw.strip()):
            return template.format(_readable(match.group(1)))
    return raw


def _readable(name: str) -> str:
    """Shouting names become title case; fee names keep the case the core gave them."""
    if name.isupper():
        return name.title()
    words = name.split()
    # "Courtesy Pay Fee" -> "Courtesy Pay fee", "Out of Network Fee" -> "Out of network fee"
    if words and words[-1].lower() == "fee":
        return " ".join([words[0], *(w if w == "Pay" else w.lower() for w in words[1:])])
    return name


@dataclass(frozen=True)
class CaseRecord:
    """Everything the API knows about one conversation."""

    id: int
    subject: str
    member_name: str | None
    message: CaseMessage | None
    received: datetime
    run: AgentRun | None
    decision: Decision | None
    history: list[AuditEvent] = field(default_factory=list)  # oldest first


def case_state(case: CaseRecord) -> schemas.CaseState:
    if case.decision is not None:
        return "done"
    if case.run is None:
        return "new"
    if case.run.status == "running" and not is_stalled(case.run):
        return "running"
    if case.run.status != "done" or not case.run.result:
        return "manual"  # the run crashed: Luis gets the case with run.error
    state: schemas.CaseState = case.run.result["state"]
    return state


def summary(case: CaseRecord) -> schemas.CaseSummary:
    result = _result(case)
    body = case.message.body if case.message else ""
    return schemas.CaseSummary(
        id=case.id,
        member_name=case.member_name or UNKNOWN_MEMBER,
        subject=case.subject,
        preview=body.splitlines()[0] if body else "",
        received_at=case.received.isoformat(),
        state=case_state(case),
        verdict=result.get("verdict"),
        needs_supervisor=result.get("needs_supervisor"),
    )


def detail(case: CaseRecord) -> schemas.CaseDetail:
    result = _result(case)
    accounts = {a["id"]: a for a in result.get("sub_accounts", [])}
    fee = result.get("fee")
    fee_account = accounts.get(fee["sub_account_id"]) if fee else None
    return schemas.CaseDetail(
        id=case.id,
        member_name=case.member_name or UNKNOWN_MEMBER,
        subject=case.subject,
        received_at=case.received.isoformat(),
        state=case_state(case),
        needs_supervisor=result.get("needs_supervisor"),
        message=schemas.Message(
            body=case.message.body if case.message else "",
            language=result.get("language", "en"),
        ),
        account=_account(fee_account) if fee_account else None,
        accounts=[_balance(a) for a in accounts.values()] or None,
        run=_run(case.run),
        verdict=result.get("verdict"),
        headline=result.get("headline"),
        reason=result.get("reason") or (case.run.error if case.run else None),
        amount=float(result["amount"]) if result.get("amount") else None,
        day=[_posting(i, p, fee) for i, p in enumerate(result.get("day", []), 1)] or None,
        past_refunds=[_refund(r, accounts) for r in reversed(result.get("refunds", []))] or None,
        checks=[schemas.Check(**c) for c in result.get("checks", [])] or None,
        policy=result.get("policy"),
        drafts=result.get("drafts"),
        decision=_decision(case.decision) if case.decision else None,
        history=[h for e in case.history if (h := _history(e))] or None,
    )


def _result(case: CaseRecord) -> dict[str, Any]:
    """The last finished run's result; nothing while a run is going or after a crash."""
    if case.run is None or case.run.status != "done":
        return {}
    return case.run.result or {}


def _run(run: AgentRun | None) -> schemas.Run:
    if run is None:
        return schemas.Run(state="idle", steps=[_waiting(label) for label in PLANNED_STEPS])
    if is_stalled(run):  # its task died; show it as failed so Luis can try again
        steps = [schemas.RunStep(label=s["label"], state="failed") for s in run.steps]
        return schemas.Run(state="failed", steps=steps, error=STALLED)
    steps = [schemas.RunStep(label=s["label"], state=s["state"]) for s in run.steps]
    if run.status == "running":  # show what's still ahead
        steps += [_waiting(label) for label in PLANNED_STEPS[len(steps) :]]
    spent = run_cost(run.steps) if run.status != "running" else None
    cost = float(spent) if spent is not None else None
    return schemas.Run(state=run.status, steps=steps, error=run.error, cost=cost)


def _waiting(label: str) -> schemas.RunStep:
    return schemas.RunStep(label=label, state="waiting")


def _account(sub: dict[str, Any]) -> schemas.Account:
    return schemas.Account(name=sub["name"], last4=sub["account_number"][-4:])


def _balance(sub: dict[str, Any]) -> schemas.AccountBalance:
    return schemas.AccountBalance(
        name=sub["name"], last4=sub["account_number"][-4:], balance=float(sub["balance"])
    )


def _posting(order: int, posting: dict[str, Any], fee: dict[str, Any] | None) -> schemas.Posting:
    return schemas.Posting(
        order=order,
        date=posting["date"],
        description=plain_description(posting["description"]),
        amount=float(posting["amount"]),
        balance_after=float(posting["balance_after"]),
        is_fee=True if fee and posting["id"] == fee["id"] else None,
    )


def _refund(posting: dict[str, Any], accounts: dict[int, dict[str, Any]]) -> schemas.PastRefund:
    account = accounts.get(posting["sub_account_id"])
    return schemas.PastRefund(
        date=posting["date"],
        description=plain_description(posting["description"]),
        amount=float(posting["amount"]),
        account_name=account["name"] if account else "Another account",
        counts=True,  # the flow keeps only refunds inside the policy's 12 months
    )


VERDICT_WORDS = {
    "refund": "refund recommended",
    "exception": "refund as an exception",
    "decline": "decline recommended",
    "manual": "needs your review",
    "not_refund": "not a refund request",
}


def _history(event: AuditEvent) -> schemas.HistoryItem | None:
    """One audit event in plain words. Events Luis doesn't need to see are left out."""
    details = event.details or {}
    who = "Assistant" if event.actor == "agent" else event.actor
    why = None
    if event.action == "run_started":
        what = "Started a check"
    elif event.action == "run_finished":
        verdict = VERDICT_WORDS.get(details.get("verdict") or "")
        what = f"Finished the check: {verdict}" if verdict else "The check didn't finish"
    elif event.action == "decided":
        amount = details.get("refund_amount")
        if not amount:
            what = "Sent the reply without a refund"
        elif details.get("action") == "edit":
            what = f"Edited the reply and approved a ${amount} refund"
        else:
            what = f"Approved a ${amount} refund and sent the reply"
        why = details.get("reason")
    else:
        return None
    return schemas.HistoryItem(at=event.at.isoformat(), who=who, what=what, why=why)


def _decision(decision: Decision) -> schemas.Decision:
    return schemas.Decision(
        action=decision.action,
        by=decision.decided_by,
        at=decision.created_at.isoformat(),
        reply=decision.reply,
    )
