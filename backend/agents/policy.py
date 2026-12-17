"""The credit union's policy rules the writer can quote.

Rule 2 is the brief's own example, word for word. The writer must copy a rule exactly;
find_rule() checks it, so a made-up or reworded rule never reaches the member.
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class Rule:
    key: str  # what the rule is about, so code can check it fits the verdict
    quote: str
    source: str


RULES = [
    Rule(
        "courtesy_pay",
        "A Courtesy Pay fee is charged when we cover a payment your balance couldn't.",
        "Fee schedule, section 1",
    ),
    Rule(
        "refund_limit",
        "Members in good standing can get up to 2 fee refunds a year.",
        "Fee refund policy, section 2",
    ),
    Rule(
        "good_standing",
        "Good standing means no unpaid debts and no past fraud.",
        "Fee refund policy, section 3",
    ),
    Rule(
        "same_day_deposit",
        "We refund an overdraft fee when a deposit posted the same day would have covered "
        "the payment.",
        "Overdraft rules, section 4",
    ),
    Rule(
        "supervisor",
        "Staff can approve fee refunds up to $50. Larger refunds need a supervisor.",
        "Fee refund policy, section 5",
    ),
]


def find_rule(quote: str) -> Rule | None:
    """The rule this quote copies exactly (spacing aside), or None."""
    wanted = " ".join(quote.split()).strip("\"' ")
    return next((rule for rule in RULES if rule.quote == wanted), None)
