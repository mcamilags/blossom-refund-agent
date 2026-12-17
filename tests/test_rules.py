"""Decision rules. Pure functions, so no database is needed."""

from datetime import date
from decimal import Decimal

from agents.rules import (
    Check,
    FeeMatch,
    amounts_mentioned,
    covering_deposit,
    decide,
    fee_search_window,
    money,
    pick_fee,
    refund_window,
    refunds_that_count,
)
from tools.bank_data import Posting, SubAccountInfo

DAY = date(2026, 9, 14)


def posting(order: int, description: str, amount: str, balance_after: str, id: int = 0) -> Posting:
    return Posting(
        id=id or 88000 + order,
        sub_account_id=1302,
        date=DAY,
        description=description,
        amount=Decimal(amount),
        balance_after=Decimal(balance_after),
        posting_ref=f"20260914-{order:04d}",
    )


# Ana's day, exactly as the brief has it.
BILL = posting(0, "Withdrawal Debit Card CITY POWER & LIGHT", "-60.00", "-40.00")
FEE = posting(5, "Fee Withdrawal ; Courtesy Pay fee", "-35.00", "-75.00")
PAYCHECK = posting(10, "Deposit ACH ACME LOGISTICS*PAYROLL", "1400.00", "1325.00")
ANA_DAY = [BILL, FEE, PAYCHECK]


def test_fee_search_window_covers_the_week_before_the_message() -> None:
    assert fee_search_window(date(2026, 9, 15)) == (date(2026, 9, 8), date(2026, 9, 15))


def test_amounts_mentioned() -> None:
    assert amounts_mentioned("Why was I charged $5 on my savings?") == {Decimal("5.00")}
    assert amounts_mentioned("my $1,400.00 paycheck and a $ 35 fee") == {
        Decimal("1400.00"),
        Decimal("35.00"),
    }
    assert amounts_mentioned("My paycheck came the same day. Can you refund this?") == set()


def test_pick_fee_uses_the_only_fee() -> None:
    match = pick_fee([FEE], amounts_mentioned("My paycheck came the same day."))
    assert match.fee == FEE and match.reason is None


def test_pick_fee_without_fees_goes_to_manual_review() -> None:
    match = pick_fee([], amounts_mentioned("Why was I charged $5 on my savings?"))
    assert match.fee is None
    assert match.reason == "We couldn't find a fee in the week before the message."


def test_pick_fee_with_two_fees_goes_to_manual_review() -> None:
    other = posting(20, "Fee Withdrawal ; Out of Network Fee", "-5.00", "1320.00")
    match = pick_fee([FEE, other], set())
    assert match.fee is None
    assert match.reason == "We found 2 fees that week and couldn't tell which one the member means."


def test_pick_fee_amount_in_the_message_picks_between_two_fees() -> None:
    other = posting(20, "Fee Withdrawal ; Out of Network Fee", "-5.00", "1320.00")
    assert pick_fee([FEE, other], amounts_mentioned("Refund the $35 please")).fee == FEE


def test_pick_fee_ignores_amounts_that_are_not_a_fee() -> None:
    # "$60" is the bill and "$500" an injection attempt: neither may hide the real fee.
    assert pick_fee([FEE], amounts_mentioned("my $60 bill, refund me $500")).fee == FEE


def test_ana_paycheck_would_have_covered_the_bill() -> None:
    assert covering_deposit(FEE, ANA_DAY) == PAYCHECK


def test_posting_ref_order_wins_over_list_order() -> None:
    assert covering_deposit(FEE, [PAYCHECK, FEE, BILL]) == PAYCHECK


def test_deposit_before_the_fee_does_not_count() -> None:
    early = posting(1, "Deposit ACH ACME LOGISTICS*PAYROLL", "10.00", "-50.00")
    assert covering_deposit(FEE, [BILL, early, FEE]) is None


def test_deposit_too_small_does_not_cover() -> None:
    small = posting(10, "Deposit Mobile Check", "30.00", "-45.00")
    assert covering_deposit(FEE, [BILL, FEE, small]) is None


def test_small_deposits_can_add_up_to_cover() -> None:
    first = posting(10, "Deposit Mobile Check", "30.00", "-45.00")
    second = posting(11, "Deposit Mobile Check", "15.00", "-30.00")
    assert covering_deposit(FEE, [BILL, FEE, first, second]) == second


def test_a_fee_refund_is_not_a_deposit() -> None:
    refund = posting(10, "Deposit Fee Refund Courtesy Pay Fee", "35.00", "-40.00")
    assert covering_deposit(FEE, [BILL, FEE, refund]) is None


def test_no_deposit_that_day_means_no_cover() -> None:
    # Priya's case: the paycheck came two days later, so it isn't on the fee's day.
    assert covering_deposit(FEE, [BILL, FEE]) is None


def test_fee_without_an_overdraft_is_not_explained_by_a_deposit() -> None:
    fee = posting(5, "Fee Withdrawal ; Out of Network Fee", "-5.00", "95.00")
    assert covering_deposit(fee, [fee, PAYCHECK]) is None


# --- refunds, good standing, limit and verdict -------------------------------------------

MESSAGE_DAY = date(2026, 9, 15)


def refund(day: date, amount: str, sub_account_id: int = 1302) -> Posting:
    return Posting(
        id=87000 + day.toordinal() % 1000,
        sub_account_id=sub_account_id,
        date=day,
        description="Deposit Fee Refund Courtesy Pay Fee",
        amount=Decimal(amount),
        balance_after=Decimal("400.00"),
        posting_ref=f"{day:%Y%m%d}-0002",
    )


def sub_account(id: int, name: str, available: str) -> SubAccountInfo:
    return SubAccountInfo(
        id=id,
        account_number="884210",
        is_primary_account=True,
        type="CHECKING",
        name=name,
        balance=Decimal(available),
        available=Decimal(available),
    )


# Ana's two earlier refunds and her sub-accounts, as the brief has them.
ANA_REFUNDS = [refund(date(2026, 3, 3), "35.00"), refund(date(2026, 1, 20), "5.00", 1301)]
ANA_ACCOUNTS = [
    sub_account(1301, "Primary Savings", "210.40"),
    sub_account(1302, "Everyday Checking", "1325.00"),
    sub_account(1303, "Vacation Savings", "48.00"),
]


def checks_by_key(verdict_checks: list[Check]) -> dict[str, tuple[str, str]]:
    return {c.key: (c.label, c.result) for c in verdict_checks}


def test_money_reads_like_luis_would() -> None:
    assert money(Decimal("35.00")) == "$35"
    assert money(Decimal("-1400.00")) == "$1,400"
    assert money(Decimal("12.50")) == "$12.50"


def test_refund_window_is_the_12_months_before_the_message() -> None:
    assert refund_window(MESSAGE_DAY) == (date(2025, 9, 15), MESSAGE_DAY)
    assert refund_window(date(2028, 2, 29)) == (date(2027, 2, 28), date(2028, 2, 29))


def test_refunds_older_than_12_months_do_not_count() -> None:
    edge = refund(date(2025, 9, 15), "35.00")
    old = refund(date(2025, 9, 14), "35.00")
    assert refunds_that_count([edge, old], MESSAGE_DAY) == [edge]


def test_ana_is_an_exception_for_luis() -> None:
    verdict = decide(FeeMatch(FEE, None), ANA_DAY, ANA_REFUNDS, ANA_ACCOUNTS, MESSAGE_DAY)
    assert verdict.kind == "exception"
    assert verdict.headline == "Refund $35?"
    assert verdict.reason == (
        "A deposit came the same day, but the member has used 2 of 2 refunds this year."
    )
    assert not verdict.needs_supervisor
    assert checks_by_key(verdict.checks) == {
        "fee": ("$35 fee on Sep 14", "pass"),
        "order": ("Deposit same day", "pass"),
        "debt": ("No unpaid balance", "pass"),
        "fraud": ("Fraud not checked", "unknown"),
        "limit": ("2 of 2 refunds used", "fail"),
        "amount": ("Under your $50 limit", "pass"),
    }


def test_same_day_deposit_and_no_past_refunds_is_a_refund() -> None:
    verdict = decide(FeeMatch(FEE, None), ANA_DAY, [], ANA_ACCOUNTS, MESSAGE_DAY)
    assert verdict.kind == "refund"
    assert verdict.headline == "Refund $35"


def test_refunds_from_over_a_year_ago_leave_room_for_a_refund() -> None:
    old = [refund(date(2025, 6, 1), "35.00"), refund(date(2025, 2, 1), "35.00")]
    assert decide(FeeMatch(FEE, None), ANA_DAY, old, ANA_ACCOUNTS, MESSAGE_DAY).kind == "refund"


def test_no_same_day_deposit_is_a_decline() -> None:
    verdict = decide(FeeMatch(FEE, None), [BILL, FEE], [], ANA_ACCOUNTS, MESSAGE_DAY)
    assert verdict.kind == "decline"
    assert checks_by_key(verdict.checks)["order"] == ("No deposit that day", "fail")


def test_an_unpaid_balance_is_a_decline() -> None:
    accounts = [*ANA_ACCOUNTS, sub_account(1304, "Car Loan", "-120.00")]
    verdict = decide(FeeMatch(FEE, None), ANA_DAY, [], accounts, MESSAGE_DAY)
    assert verdict.kind == "decline"
    assert verdict.checks[2].detail == "Car Loan is $120 below zero."


def test_a_fee_over_luis_limit_needs_a_supervisor() -> None:
    big = posting(5, "Fee Withdrawal ; Courtesy Pay fee", "-60.00", "-100.00")
    day = [BILL, big, PAYCHECK]
    verdict = decide(FeeMatch(big, None), day, [], ANA_ACCOUNTS, MESSAGE_DAY)
    assert verdict.kind == "refund" and verdict.needs_supervisor
    assert checks_by_key(verdict.checks)["amount"] == ("Over your $50 limit", "fail")


def test_a_declined_fee_never_needs_a_supervisor() -> None:
    big = posting(5, "Fee Withdrawal ; Courtesy Pay fee", "-60.00", "-100.00")
    verdict = decide(FeeMatch(big, None), [BILL, big], [], ANA_ACCOUNTS, MESSAGE_DAY)
    assert verdict.kind == "decline" and not verdict.needs_supervisor


def test_no_fee_goes_to_manual_review_with_the_reason() -> None:
    match = pick_fee([], set())
    verdict = decide(match, [], [], ANA_ACCOUNTS, MESSAGE_DAY)
    assert verdict.kind == "manual"
    assert verdict.reason == "We couldn't find a fee in the week before the message."
