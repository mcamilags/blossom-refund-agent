"""One place for every LLM call: Bedrock settings, timeouts, retries and failures.

Each step builds a fresh Strands Agent with no tools, so the model can only answer: it can't
read data or move money. Any failure becomes an LLMStepError whose reason is written for Luis;
the flow then sends the case to manual review with that reason.
"""

import asyncio
import logging
from dataclasses import dataclass
from typing import Any, Protocol

from botocore.config import Config as BotocoreConfig
from db.config import get_settings
from pydantic import BaseModel
from strands import Agent
from strands.models import BedrockModel
from strands.types.exceptions import ModelThrottledException, StructuredOutputException

log = logging.getLogger(__name__)


class StructuredAgent(Protocol):
    """What a step needs from an agent: a Strands Agent, or a fake in tests."""

    async def invoke_async(
        self, prompt: str, *, structured_output_model: type[BaseModel] | None = None
    ) -> Any: ...


class LLMStepError(Exception):
    """An LLM step failed. `reason` is plain words for Luis."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


@dataclass(frozen=True)
class StepUsage:
    model_id: str
    input_tokens: int
    output_tokens: int
    latency_ms: int


def member_message(body: str) -> str:
    """The member's words as data in a tag they can't close early and write outside.

    Every <, > and & is escaped, so no tag of any spelling or case can appear inside.
    & goes first, so a literal "&lt;" the member typed stays distinguishable.
    """
    text = body.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    return f"<member_message>\n{text}\n</member_message>"


def make_agent(model_id: str, system_prompt: str, max_tokens: int) -> Agent:
    """A tool-less agent on Bedrock with timeouts and backed-off retries on every call."""
    settings = get_settings()
    model = BedrockModel(
        model_id=model_id,
        region_name=settings.aws_region,
        max_tokens=max_tokens,
        boto_client_config=BotocoreConfig(
            connect_timeout=5,
            read_timeout=settings.llm_timeout_s,
            # "standard" retries throttling and server errors with exponential backoff.
            retries={"max_attempts": settings.llm_max_attempts, "mode": "standard"},
        ),
    )
    return Agent(model=model, system_prompt=system_prompt, tools=[], callback_handler=None)


async def ask[Output: BaseModel](
    agent: StructuredAgent, model_id: str, prompt: str, output: type[Output]
) -> tuple[Output, StepUsage]:
    """Ask for a typed answer. Raises LLMStepError on a timeout, a failure or a bad shape."""
    try:
        result = await asyncio.wait_for(
            agent.invoke_async(prompt, structured_output_model=output),
            timeout=get_settings().llm_timeout_s,
        )
    except TimeoutError as error:
        raise LLMStepError("The assistant took too long to answer.") from error
    except StructuredOutputException as error:
        raise LLMStepError("The assistant's answer wasn't in the expected format.") from error
    except ModelThrottledException as error:
        raise LLMStepError("The assistant is busy right now. Try again in a minute.") from error
    except Exception as error:
        # Only the error type is logged: the message could echo the member's words.
        log.warning("LLM call failed: %s", type(error).__name__)
        raise LLMStepError("The assistant isn't available right now.") from error

    answer = result.structured_output
    if not isinstance(answer, output):
        raise LLMStepError("The assistant's answer wasn't in the expected format.")
    usage = result.metrics.accumulated_usage
    return answer, StepUsage(
        model_id=model_id,
        input_tokens=int(usage["inputTokens"]),
        output_tokens=int(usage["outputTokens"]),
        latency_ms=int(result.metrics.accumulated_metrics["latencyMs"]),
    )
