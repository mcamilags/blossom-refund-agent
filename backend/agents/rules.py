"""Refund decision rules: plain Python, no database and no LLM.

Everything here touches money, so it is deterministic and tested. The inputs are the
frozen records from tools.bank_data; the reasons are written for Luis, in plain words.
"""

import re
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from typing import Literal

from tools.bank_data import Posting, SubAccountInfo

# The fee is searched from this many calendar days before the message up to its day.
FEE_SEARCH_DAYS = 7
# The brief's example policy: "Members in good standing can get up to 2 fee refunds a year."
MAX_REFUNDS_PER_YEAR = 2
# What Luis can approve without a supervisor. The brief gives no number: our assumption.
LUIS_APPROVAL_LIMIT = Decimal("50")

_DOLLARS = re.compile(r"\$\s?(\d{1,3}(?:,\d{3})*|\d+)(\.\d{2})?")


def fee_search_window(message_day: date) -> tuple[date, date]:
    """First and last day to search for the fee, both included."""
    return message_day - timedelta(days=FEE_SEARCH_DAYS), message_day


def amounts_mentioned(text: str) -> set[Decimal]:
    """Dollar amounts written in the member's message, e.g. "$35" or "$1,400.00"."""
    return {
        Decimal(whole.replace(",", "") + (cents or ".00"))
        for whole, cents in _DOLLARS.findall(text)
    }


@dataclass(frozen=True)
class FeeMatch:
    fee: Posting | None
    reason: str | None  # set when no single fee could be chosen: the case goes to manual review


def pick_fee(candidates: list[Posting], mentioned: set[Decimal]) -> FeeMatch:
    """The one fee the member is asking about, or the reason we can't tell. No guessing.

    An amount in the message narrows the candidates only when it matches one of them:
    "my $60 bill" must not hide the $35 fee the member is really asking about.
    """
    matching = [fee for fee in candidates if -fee.amount in mentioned]
    fees = matching or candidates
    if len(fees) == 1:
        return FeeMatch(fee=fees[0], reason=None)
    if not fees:
        return FeeMatch(fee=None, reason="We couldn't find a fee in the week before the message.")
    return FeeMatch(
        fee=None,
        reason=f"We found {len(fees)} fees that week and couldn't tell which one the member means.",
    )


def covering_deposit(fee: Posting, day: list[Posting]) -> Posting | None:
    """The same-day deposit, posted after the fee, that would have avoided it.

    `day` is everything that posted to the fee's sub-account on the fee's day. Had the
    deposits after the fee posted first, the balance would not have gone below zero: we
    return the deposit that closes that gap, or None.
    """
    balance_before_fee = fee.balance_after - fee.amount
    if balance_before_fee >= 0:
        return None  # the account wasn't overdrawn, so a deposit doesn't explain this fee
    gap = -balance_before_fee
    later = sorted(
        (p for p in day if p.order_in_day > fee.order_in_day),
        key=lambda p: p.order_in_day,
    )
    deposited = Decimal(0)
    for posting in later:
        assert posting.sub_account_id == fee.sub_account_id and posting.date == fee.date
        if posting.amount > 0 and "fee refund" not in posting.description.lower():
            deposited += posting.amount
            if deposited >= gap:
                return posting
    return None


def refund_window(message_day: date) -> tuple[date, date]:
    """The 12 months before the message, both days included."""
    try:
        start = message_day.replace(year=message_day.year - 1)
    except ValueError:  # Feb 29 has no match a year earlier
        start = message_day.replace(year=message_day.year - 1, day=28)
    return start, message_day


def refunds_that_count(refunds: list[Posting], message_day: date) -> list[Posting]:
    """Fee refunds in the last 12 months, of any fee type and on any account."""
    start, end = refund_window(message_day)
    return [r for r in refunds if start <= r.date <= end]


def unpaid_balances(sub_accounts: list[SubAccountInfo]) -> list[SubAccountInfo]:
    """Sub-accounts below zero today: the member isn't in good standing."""
    return [s for s in sub_accounts if s.available < 0]


Result = Literal["pass", "fail", "unknown"]
VerdictKind = Literal["refund", "exception", "decline", "manual"]


@dataclass(frozen=True)
class Check:
    key: str
    label: str  # what was checked, in plain words
    result: Result
    detail: str  # what was found


@dataclass(frozen=True)
class Verdict:
    kind: VerdictKind
    headline: str  # the one line Luis reads first
    reason: str  # why, in one or two sentences
    needs_supervisor: bool
    checks: list[Check]


def money(amount: Decimal) -> str:
    """$35, $1,400, $12.50: how Luis reads amounts."""
    text = f"${abs(amount):,.2f}"
    return text.removesuffix(".00")


def _days_before(day: date, message_day: date) -> str:
    days = (message_day - day).days
    if days == 0:
        return "the same day as the message"
    return "the day before the message" if days == 1 else f"{days} days before the message"


def decide(
    match: FeeMatch,
    day: list[Posting],
    refunds: list[Posting],
    sub_accounts: list[SubAccountInfo],
    message_day: date,
) -> Verdict:
    """The recommendation for Luis, with every check behind it.

    `day` is what posted to the fee's sub-account on the fee's day; `refunds` are the
    member's fee refunds (only the last 12 months count); `sub_accounts` are all of theirs.
    """
    fee = match.fee
    if fee is None:
        reason = match.reason or "We couldn't tell which fee the member means."
        return Verdict(
            kind="manual",
            headline="Needs your review",
            reason=reason,
            needs_supervisor=False,
            checks=[Check("fee", "Couldn't pick the fee", "unknown", reason)],
        )

    amount = -fee.amount
    deposit = covering_deposit(fee, day)
    counted = refunds_that_count(refunds, message_day)
    unpaid = unpaid_balances(sub_accounts)
    over_limit = amount > LUIS_APPROVAL_LIMIT

    checks = [
        Check(
            "fee",
            f"{money(amount)} fee on {fee.date:%b} {fee.date.day}",
            "pass",
            f"Charged {_days_before(fee.date, message_day)}.",
        ),
        Check(
            "order",
            "Deposit same day" if deposit else "No deposit that day",
            "pass" if deposit else "fail",
            f"A {money(deposit.amount)} deposit posted right after the fee and would have "
            "covered the payment."
            if deposit
            else "No deposit posted after the fee that day, so the balance was short.",
        ),
        Check(
            "debt",
            "Unpaid balance" if unpaid else "No unpaid balance",
            "fail" if unpaid else "pass",
            " ".join(f"{s.name} is {money(s.available)} below zero." for s in unpaid)
            if unpaid
            else "All accounts are above zero today.",
        ),
        Check(
            "fraud",
            "Fraud not checked",
            "unknown",
            "Fraud history isn't available here. Check the core system if you have doubts.",
        ),
        Check(
            "limit",
            f"{len(counted)} of {MAX_REFUNDS_PER_YEAR} refunds used",
            "fail" if len(counted) >= MAX_REFUNDS_PER_YEAR else "pass",
            f"{len(counted)} fee refund{'s' if len(counted) > 1 else ''} in the last 12 months."
            if counted
            else "No fee refunds in the last 12 months.",
        ),
        Check(
            "amount",
            f"{'Over' if over_limit else 'Under'} your {money(LUIS_APPROVAL_LIMIT)} limit",
            "fail" if over_limit else "pass",
            f"A supervisor needs to approve refunds over {money(LUIS_APPROVAL_LIMIT)}."
            if over_limit
            else f"You can approve up to {money(LUIS_APPROVAL_LIMIT)} without a supervisor.",
        ),
    ]

    def verdict(kind: VerdictKind, headline: str, reason: str) -> Verdict:
        # A supervisor only matters when money would go back to the member.
        needs_supervisor = over_limit and kind != "decline"
        return Verdict(kind, headline, reason, needs_supervisor, checks)

    if deposit is None:
        return verdict(
            "decline",
            "Don't refund",
            "No deposit came in after the fee that day, so the balance was short "
            "when the payment posted.",
        )
    if unpaid:
        return verdict(
            "decline",
            "Don't refund",
            "The member has an unpaid balance, so they aren't in good standing.",
        )
    if len(counted) >= MAX_REFUNDS_PER_YEAR:
        return verdict(
            "exception",
            f"Refund {money(amount)}?",
            f"A deposit came the same day, but the member has used {len(counted)} of "
            f"{MAX_REFUNDS_PER_YEAR} refunds this year.",
        )
    return verdict(
        "refund",
        f"Refund {money(amount)}",
        "A deposit came the same day and would have covered the payment.",
    )
