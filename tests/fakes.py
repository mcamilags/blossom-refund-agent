"""LLM fakes: a fake Strands Agent, a fake Anthropic API and canned answers. No network."""

import asyncio
import json
from collections.abc import Callable
from types import SimpleNamespace
from typing import Any

import httpx2
from agents.classifier import Classification
from agents.writer import Draft
from pydantic import BaseModel

# Canned LLM answers for Ana's case, shared by the flow and API tests.
REFUND_EN = Classification(request="fee_refund", language="en", injection=False, confident=True)
DRAFT = Draft(
    policy_quote="Members in good standing can get up to 2 fee refunds a year.",
    approve="Hi, we've refunded the $35 fee to your Everyday Checking.",
    reject="Hi, we can't refund this fee because you've used your 2 refunds this year.",
)


class FakeAgent:
    def __init__(self, answer: Any, error: Exception | None = None, delay: float = 0):
        self.answer, self.error, self.delay = answer, error, delay
        self.prompts: list[str] = []

    async def invoke_async(
        self, prompt: str, *, structured_output_model: type[BaseModel] | None = None
    ) -> Any:
        self.prompts.append(prompt)
        await asyncio.sleep(self.delay)
        if self.error:
            raise self.error
        return SimpleNamespace(
            structured_output=self.answer,
            metrics=SimpleNamespace(
                accumulated_usage={"inputTokens": 120, "outputTokens": 30, "totalTokens": 150},
                accumulated_metrics={"latencyMs": 400},
            ),
        )


def anthropic_text(text: str) -> httpx2.Response:
    """The model answers in plain text."""
    return _anthropic_stream(
        {"type": "text", "text": ""}, {"type": "text_delta", "text": text}, "end_turn"
    )


def anthropic_tool_call(name: str, arguments: BaseModel) -> httpx2.Response:
    """The model calls a tool, as it does for Strands' structured output tool."""
    return _anthropic_stream(
        {"type": "tool_use", "id": "toolu_1", "name": name, "input": {}},
        {"type": "input_json_delta", "partial_json": arguments.model_dump_json()},
        "tool_use",
    )


def _anthropic_stream(
    block: dict[str, Any], delta: dict[str, Any], stop_reason: str
) -> httpx2.Response:
    """A 200 from /v1/messages streaming one content block, as the real API sends it."""
    events: list[dict[str, Any]] = [
        {
            "type": "message_start",
            "message": {
                "id": "msg_1",
                "type": "message",
                "role": "assistant",
                "model": "claude-haiku-5-5",
                "content": [],
                "stop_reason": None,
                "stop_sequence": None,
                "usage": {"input_tokens": 50, "output_tokens": 1},
            },
        },
        {"type": "content_block_start", "index": 0, "content_block": block},
        {"type": "content_block_delta", "index": 0, "delta": delta},
        {"type": "content_block_stop", "index": 0},
        {
            "type": "message_delta",
            "delta": {"stop_reason": stop_reason, "stop_sequence": None},
            "usage": {"output_tokens": 20},
        },
        {"type": "message_stop"},
    ]
    body = "".join(f"event: {e['type']}\ndata: {json.dumps(e)}\n\n" for e in events)
    return httpx2.Response(200, headers={"content-type": "text/event-stream"}, text=body)


def anthropic_error(status: int, kind: str, message: str) -> httpx2.Response:
    """An error from the API. retry-after-ms keeps the SDK's retries instant in tests."""
    return httpx2.Response(
        status,
        headers={"retry-after-ms": "1"},
        json={"type": "error", "error": {"type": kind, "message": message}},
    )


def use_fake_api(
    agent: Any, handler: Callable[[httpx2.Request], httpx2.Response]
) -> list[dict[str, Any]]:
    """Route an AnthropicModel agent's HTTP calls to `handler`. Returns the request bodies sent."""
    sent: list[dict[str, Any]] = []

    def record(request: httpx2.Request) -> httpx2.Response:
        sent.append(json.loads(request.content))
        return handler(request)

    client = agent.model.client
    agent.model.client = client.with_options(
        http_client=httpx2.AsyncClient(transport=httpx2.MockTransport(record))
    )
    return sent
