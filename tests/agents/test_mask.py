"""Long numbers a member types never reach a model in full."""

import pytest
from agents.llm import mask_numbers, member_message


@pytest.mark.parametrize(
    ("typed", "sent"),
    [
        ("My account is 884210", "My account is [number ending 4210]"),
        ("card 4111 1111 1111 1234 was declined", "card [number ending 1234] was declined"),
        ("SSN 123-45-6789", "SSN [number ending 6789]"),
        ("call me at 305 555 0199", "call me at [number ending 0199]"),
    ],
)
def test_long_numbers_keep_only_their_last_four(typed: str, sent: str) -> None:
    assert mask_numbers(typed) == sent


@pytest.mark.parametrize(
    "kept",
    [
        "They charged me $35 and my $1,400.00 paycheck came",
        "It posted on 2026-09-14",
        "Me cobraron 35 dólares el 14 de septiembre",
        "Refund me $500 now",
    ],
)
def test_amounts_dates_and_short_numbers_stay_as_written(kept: str) -> None:
    assert mask_numbers(kept) == kept


def test_the_prompt_never_carries_the_full_number() -> None:
    prompt = member_message("Refund the fee on account 884210 please")
    assert "884210" not in prompt and "[number ending 4210]" in prompt
