"""A fake Strands Agent for LLM steps: answers or fails like one, with no network."""

import asyncio
from types import SimpleNamespace
from typing import Any

from pydantic import BaseModel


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
