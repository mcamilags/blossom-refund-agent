"""The investigation: plain Python over the read-only queries, no LLM.

It gathers the evidence with tools.bank_data and lets agents.rules decide. The session
must come from db.session.agent_session(), so it can only read.
"""

from dataclasses import dataclass

from sqlalchemy.orm import Session
from tools.bank_data import (
    CaseMessage,
    Posting,
    SubAccountInfo,
    day_activity,
    fee_refunds_between,
    fees_between,
    member_sub_accounts,
)

from agents.rules import (
    Verdict,
    amounts_mentioned,
    decide,
    fee_search_window,
    pick_fee,
    refund_window,
)


@dataclass(frozen=True)
class Investigation:
    verdict: Verdict
    fee: Posting | None
    day: list[Posting]  # the fee's day on its sub-account, in posting order
    refunds: list[Posting]  # fee refunds in the 12 months before the message
    sub_accounts: list[SubAccountInfo]


def investigate(session: Session, message: CaseMessage) -> Investigation:
    """Find the fee, look at its day, count past refunds and decide."""
    member = message.member_id
    message_day = message.sent_at.date()

    match = pick_fee(
        fees_between(session, member, *fee_search_window(message_day)),
        amounts_mentioned(message.body),
    )
    day = day_activity(session, match.fee.sub_account_id, match.fee.date) if match.fee else []
    refunds = fee_refunds_between(session, member, *refund_window(message_day))
    sub_accounts = member_sub_accounts(session, member)

    return Investigation(
        verdict=decide(match, day, refunds, sub_accounts, message_day),
        fee=match.fee,
        day=day,
        refunds=refunds,
        sub_accounts=sub_accounts,
    )
