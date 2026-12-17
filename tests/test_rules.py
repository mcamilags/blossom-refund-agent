"""Decision rules. Pure functions, so no database is needed."""

from datetime import date
from decimal import Decimal

from agents.rules import amounts_mentioned, covering_deposit, fee_search_window, pick_fee
from tools.bank_data import Posting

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
