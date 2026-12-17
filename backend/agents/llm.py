"""One place for every LLM call: provider settings, timeouts, retries and failures.

Each step builds a fresh Strands Agent with no tools, so the model can only answer: it can't
read data or move money. Any failure becomes an LLMStepError whose reason is written for Luis;
the flow then sends the case to manual review with that reason.
"""

import asyncio
import logging
import re
import time
from dataclasses import dataclass
from typing import Any, Protocol

import anthropic
from botocore.config import Config as BotocoreConfig
from botocore.exceptions import ReadTimeoutError
from db.config import Settings, get_settings
from pydantic import BaseModel
from strands import Agent
from strands.models import BedrockModel, ModelCapabilities, ModelInfo
from strands.models.anthropic import AnthropicModel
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


# Six or more digits, maybe split by spaces or dashes: an account, card, SSN or phone number.
# Commas and points aren't separators, so amounts like $1,400.00 never match.
_LONG_NUMBER = re.compile(r"(?<![\d-])\d(?:[ -]?\d){5,}(?![\d-])")
_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")


def mask_numbers(text: str) -> str:
    """Hide long numbers the member typed, keeping the last 4 like the screen does."""

    def mask(match: re.Match[str]) -> str:
        found = match.group()
        if _DATE.fullmatch(found):
            return found
        digits = re.sub(r"\D", "", found)
        return f"[number ending {digits[-4:]}]"

    return _LONG_NUMBER.sub(mask, text)


def member_message(body: str) -> str:
    """The member's words as data in a tag they can't close early and write outside.

    Long numbers are masked first: no model needs a full card or account number.
    Every <, > and & is escaped, so no tag of any spelling or case can appear inside.
    & goes first, so a literal "&lt;" the member typed stays distinguishable.
    """
    text = mask_numbers(body).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    return f"<member_message>\n{text}\n</member_message>"


CONNECT_TIMEOUT_S = 3.0
# Seconds botocore may add to a wait when Bedrock sends a retry-after header.
_RETRY_AFTER_EXTRA_S = 5
# Longest wait between two Anthropic attempts, retry-after included (see _CappedWaitAnthropic).
ANTHROPIC_MAX_WAIT_S = 5.0


def backoff_budget_s(attempts: int, provider: str) -> float:
    """The longest the SDK client can wait between attempts, in total.

    Bedrock (botocore "standard"): before retry i+1 it waits rand(0, 1) * min(2**i, 20) seconds,
    plus up to 5 if Bedrock asks for it. Anthropic SDK: it waits min(0.5 * 2**i, 8) seconds minus
    jitter, or what retry-after asks; we cap every wait at ANTHROPIC_MAX_WAIT_S.
    We budget the maximum of each wait.
    """
    if provider == "bedrock":
        return sum(min(2**i, 20) + _RETRY_AFTER_EXTRA_S for i in range(attempts - 1))
    return (attempts - 1) * ANTHROPIC_MAX_WAIT_S


def read_timeout_s(total_s: float, attempts: int, provider: str) -> float:
    """Per-attempt read timeout so every attempt and wait fits in total_s.

    attempts * (connect + read) + backoff <= total. With streaming, read is the longest silence
    allowed between chunks; the total is enforced on top by asyncio.wait_for in ask().
    """
    read = (total_s - backoff_budget_s(attempts, provider)) / attempts - CONNECT_TIMEOUT_S
    if read < 5:
        raise ValueError(
            f"LLM_TIMEOUT_S={total_s} is too short for LLM_MAX_ATTEMPTS={attempts}: "
            f"each attempt would get {read:.1f}s to answer."
        )
    return read


class _CappedWaitAnthropic(anthropic.AsyncAnthropic):
    """The SDK sleeps as long as retry-after asks, even minutes: past the step's time limit.

    Capping each wait keeps every retry inside the budget. If the API is still busy after the
    last attempt, the error reaches ask() and Luis reads "busy", not "took too long".
    """

    def _calculate_retry_timeout(self, *args: Any, **kwargs: Any) -> float:
        return min(super()._calculate_retry_timeout(*args, **kwargs), ANTHROPIC_MAX_WAIT_S)


def make_agent(model_id: str, system_prompt: str, max_tokens: int) -> Agent:
    """A tool-less agent on the configured provider, with timeouts and backed-off retries."""
    settings = get_settings()
    model = (
        _bedrock_model(settings, model_id, max_tokens)
        if settings.llm_provider == "bedrock"
        else _anthropic_model(settings, model_id, max_tokens)
    )
    # retry_strategy=None: the SDK client is the only retry layer. Strands would otherwise retry
    # up to 6 more times per failed call, waiting 4 to 240 seconds.
    return Agent(
        model=model,
        system_prompt=system_prompt,
        tools=[],
        callback_handler=None,
        retry_strategy=None,
    )


def _anthropic_model(settings: Settings, model_id: str, max_tokens: int) -> AnthropicModel:
    attempts = settings.llm_max_attempts
    client = _CappedWaitAnthropic(
        api_key=settings.anthropic_api_key.get_secret_value() or None,
        timeout=anthropic.Timeout(
            read_timeout_s(settings.llm_timeout_s, attempts, "anthropic"),
            connect=CONNECT_TIMEOUT_S,
        ),
        max_retries=attempts - 1,  # the SDK counts retries; LLM_MAX_ATTEMPTS counts the first try
    )
    return AnthropicModel(
        client=client,
        model_id=model_id,
        max_tokens=max_tokens,
        # Haiku 5.5 and Sonnet 5.5 reject a forced tool_choice with a 400. Saying so up front makes
        # Strands use the API's native structured output for any model ID set in .env.
        model_info=ModelInfo(capabilities=ModelCapabilities(forced_tool_choice=False)),
    )


def _bedrock_model(settings: Settings, model_id: str, max_tokens: int) -> BedrockModel:
    attempts = settings.llm_max_attempts
    return BedrockModel(
        model_id=model_id,
        region_name=settings.aws_region,
        max_tokens=max_tokens,
        boto_client_config=BotocoreConfig(
            connect_timeout=CONNECT_TIMEOUT_S,
            read_timeout=read_timeout_s(settings.llm_timeout_s, attempts, "bedrock"),
            # "standard" retries throttling and server errors with exponential backoff.
            # total_max_attempts counts the first try; botocore's max_attempts would not.
            retries={"total_max_attempts": attempts, "mode": "standard"},
        ),
    )


async def ask[Output: BaseModel](
    agent: StructuredAgent, model_id: str, prompt: str, output: type[Output]
) -> tuple[Output, StepUsage]:
    """Ask for a typed answer. Raises LLMStepError on a timeout, a failure or a bad shape."""
    started = time.perf_counter()
    try:
        result = await asyncio.wait_for(
            agent.invoke_async(prompt, structured_output_model=output),
            timeout=get_settings().llm_timeout_s,
        )
    except (TimeoutError, anthropic.APITimeoutError, ReadTimeoutError) as error:
        # Our total limit, or the SDK giving up after its last attempt timed out.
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
        # Our clock, retries included: Strands reports latencyMs from Bedrock only.
        latency_ms=int((time.perf_counter() - started) * 1000),
    )
