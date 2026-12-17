"""Refund decision rules: plain Python, no database and no LLM.

Everything here touches money, so it is deterministic and tested. The inputs are the
frozen records from tools.bank_data; the reasons are written for Luis, in plain words.
"""

import re
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal

from tools.bank_data import Posting

# The fee is searched from this many calendar days before the message up to its day.
FEE_SEARCH_DAYS = 7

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
