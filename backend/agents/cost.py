"""What a run cost: tokens per step times the list price. One table for the app and the evals."""

from collections.abc import Iterable, Mapping
from decimal import Decimal
from typing import Any

# US$ per million tokens (input, output), Anthropic list prices.
# shortcut: hard-coded, read them from billing or config when prices or providers change.
PRICES = {
    "claude-haiku-5-5": (Decimal("0.10"), Decimal("0.50")),
    "claude-sonnet-5-5": (Decimal("2.00"), Decimal("10.00")),
}


def cost(model_id: str, input_tokens: int, output_tokens: int) -> Decimal | None:
    """None for a model without a price, so an unknown cost never shows as $0."""
    # Bedrock IDs carry a region and vendor prefix: us.anthropic.claude-haiku-5-5.
    price = PRICES.get(model_id.rsplit(".", 1)[-1])
    if price is None:
        return None
    return (input_tokens * price[0] + output_tokens * price[1]) / 1_000_000


def run_cost(steps: Iterable[Mapping[str, Any]]) -> Decimal | None:
    """The sum over the steps that called a model. None if any of them has no price."""
    total = Decimal(0)
    for step in steps:
        if not step.get("model_id"):
            continue  # plain Python, free
        step_cost = cost(step["model_id"], step["input_tokens"], step["output_tokens"])
        if step_cost is None:
            return None
        total += step_cost
    return total
