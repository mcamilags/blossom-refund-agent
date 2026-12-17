"""What a run cost, from its steps' tokens."""

from decimal import Decimal
from typing import Any

from agents.cost import cost, run_cost


def test_a_step_costs_its_tokens_at_the_list_price() -> None:
    assert cost("claude-sonnet-5-5", 1_000_000, 100_000) == Decimal("3.00")


def test_bedrock_ids_get_the_same_price() -> None:
    assert cost("us.anthropic.claude-haiku-5-5", 1_000_000, 0) == Decimal("0.10")


def test_a_run_adds_up_its_model_steps_and_python_is_free() -> None:
    steps: list[dict[str, Any]] = [
        {
            "label": "Reading",
            "model_id": "claude-haiku-5-5",
            "input_tokens": 900,
            "output_tokens": 100,
        },
        {"label": "Checking", "model_id": None, "input_tokens": 0, "output_tokens": 0},
        {
            "label": "Writing",
            "model_id": "claude-sonnet-5-5",
            "input_tokens": 2000,
            "output_tokens": 400,
        },
    ]
    # 900 x 0.10 + 100 x 0.50 + 2000 x 2 + 400 x 10, per million tokens
    assert run_cost(steps) == Decimal("0.00814")


def test_an_unknown_price_is_none_never_zero() -> None:
    steps = [{"model_id": "some-new-model", "input_tokens": 10, "output_tokens": 10}]
    assert run_cost(steps) is None
