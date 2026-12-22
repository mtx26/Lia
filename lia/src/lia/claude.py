"""Claude, on the Claude API, as the model of the conversation (``loop.ChatModel``).

``build_client``: Anthropic's SDK with the API key (secret ``lia_anthropic_api_key``), billed to
the key's organization; ``None`` without a key (the conversation then reports that Claude is
unavailable). The instructions and tools are the server's (``server.Tools``)."""

import asyncio
import logging
import time
from dataclasses import dataclass
from typing import Any

from anthropic import (
    APIConnectionError,
    APIStatusError,
    AsyncAnthropic,
    AuthenticationError,
    EnforcedSpendLimitReachedError,
    PaymentRequiredError,
    PermissionDeniedError,
    RateLimitError,
)
from anthropic.types import ModelInfo
from anthropic.types.beta import (
    BetaContentBlock,
    BetaMessage,
    BetaMessageParam,
    BetaTextBlockParam,
    BetaToolParam,
)

from lia.config import Effort, Settings
from lia.loop import LLMUnavailableError, ModelTurn, ToolCall, dump_result
from lia.server import Tools
from lia.texts import DEFAULT, say

logger = logging.getLogger(__name__)

FALLBACK_BETA = "server-side-fallback-2026-07-01"


def build_client(settings: Settings) -> AsyncAnthropic | None:
    """The Claude API's client, or None without a key (logged: Lia then reports it)."""
    key = settings.anthropic_api_key
    if key is None or not key.get_secret_value().strip():
        logger.warning("LLM disabled: no Claude API key (secret lia_anthropic_api_key)")
        return None
    return AsyncAnthropic(api_key=key.get_secret_value().strip())


def log_usage(purpose: str, response: BetaMessage, started: float) -> None:
    """One line per model call: the model that answered, tokens (read from the cache, written to
    it, neither, output with the reasoning) and latency. Never the prompt, the answer or tool
    arguments."""
    usage = response.usage
    logger.info(
        "llm usage purpose=%s model=%s latency_ms=%d prompt=%d cached=%d written=%d output=%d",
        purpose,
        response.model,
        round((time.monotonic() - started) * 1000),
        usage.input_tokens,
        usage.cache_read_input_tokens or 0,
        usage.cache_creation_input_tokens or 0,
        usage.output_tokens,
    )


def selectable(model: ModelInfo) -> bool:
    """The model takes Lia's requests: it reasons by itself, at a chosen effort."""
    can = model.capabilities
    return can is not None and can.effort.supported and can.thinking.types.adaptive.supported


async def list_models(client: AsyncAnthropic) -> list[str]:
    """The Claude models the key may use and Lia can talk with."""
    return sorted([model.id async for model in client.models.list() if selectable(model)])


async def create(
    client: AsyncAnthropic,
    model: str,
    messages: list[BetaMessageParam],
    *,
    system: list[BetaTextBlockParam] | None = None,
    tools: list[BetaToolParam] | None = None,
    effort: Effort,
    max_tokens: int,
) -> BetaMessage:
    """One request, always of the same shape: a model accepted once is accepted for a message."""
    return await client.beta.messages.create(
        model=model,
        max_tokens=max_tokens,
        system=system or [],
        tools=tools or [],
        messages=messages,
        output_config={"effort": effort},
        # The conversation grows at its end: each call of a message reads the one before.
        cache_control={"type": "ephemeral"},
        # A harmless request wrongly declined by a safety filter is answered by another model.
        fallbacks="default",
        betas=[FALLBACK_BETA],
    )


async def probe(client: AsyncAnthropic, model: str, seconds: float, effort: Effort) -> None:
    """A minimal request to ``model``; raises when it cannot be used."""
    async with asyncio.timeout(seconds):
        ok: list[BetaMessageParam] = [{"role": "user", "content": "Réponds : ok"}]
        await create(client, model, ok, effort=effort, max_tokens=16)


def answered(content: list[BetaContentBlock]) -> list[BetaContentBlock]:
    """The answer to keep. When a model declined midway and another went on (``fallback``), the
    reasoning and the calls of the first are void: only its text stays."""
    switches = [i for i, block in enumerate(content) if block.type == "fallback"]
    last = switches[-1] if switches else 0
    return [b for i, b in enumerate(content) if i >= last or b.type in ("text", "fallback")]


def said(role: str, text: str) -> BetaMessageParam:
    content = text.strip() or "…"  # the API refuses a blank text
    if role == "assistant":
        return {"role": "assistant", "content": content}
    return {"role": "user", "content": content}


@dataclass(slots=True)
class ClaudeConversation:
    messages: list[BetaMessageParam]
    model: str


class ClaudeChat:
    """The model of one message: the server's instructions and tools, the model chosen."""

    def __init__(
        self,
        client: AsyncAnthropic,
        tools: Tools,
        model: str,
        language: str = DEFAULT,
        *,
        effort: Effort,
        max_tokens: int,
    ) -> None:
        self._client = client
        self._model = model
        self._language = language
        """Of the reasons the person hears (``texts.language``)."""
        self._effort = effort
        self._max_tokens = max_tokens
        # In the server's order: every message starts with the same tools and instructions,
        # which the cache serves.
        self._tools: list[BetaToolParam] = [
            {
                "name": tool["name"],
                "description": tool["description"],
                "input_schema": tool["input_schema"],
            }
            for tool in tools.tools
        ]
        self._system: list[BetaTextBlockParam] = [
            {
                "type": "text",
                "text": tools.instructions,
                "cache_control": {"type": "ephemeral"},
            }
        ]

    def open(self, history: list[dict[str, str]], text: str) -> ClaudeConversation:
        messages = [said(old["role"], old["content"]) for old in history]
        return ClaudeConversation([*messages, said("user", text)], self._model)

    async def step(self, conversation: ClaudeConversation, seconds: float) -> ModelTurn:
        started = time.monotonic()
        try:
            async with asyncio.timeout(seconds):  # the SDK's own retries included
                response = await create(
                    self._client,
                    conversation.model,
                    conversation.messages,
                    system=self._system,
                    tools=self._tools,
                    effort=self._effort,
                    max_tokens=self._max_tokens,
                )
        except (AuthenticationError, PermissionDeniedError) as exc:
            raise LLMUnavailableError(say(self._language, "denied")) from exc
        except (PaymentRequiredError, EnforcedSpendLimitReachedError) as exc:
            raise LLMUnavailableError(say(self._language, "no_credit")) from exc
        except RateLimitError as exc:
            raise LLMUnavailableError(say(self._language, "rate_limited")) from exc
        except APIStatusError as exc:
            # Its message names the cause (a credit too low, for example), never the request.
            logger.warning("llm error %s %s: %s", exc.status_code, exc.request_id, exc.message)
            raise LLMUnavailableError(
                say(self._language, "llm_error", status=exc.status_code)
            ) from exc
        except APIConnectionError as exc:  # the SDK's own time limit included
            raise LLMUnavailableError(say(self._language, "unreachable")) from exc
        # ``seconds`` spent: TimeoutError goes up, the loop's budget is spent (not an outage).
        log_usage("conversation", response, started)
        if response.stop_reason == "refusal":
            return ModelTurn([], refused=True)
        if response.stop_reason in ("max_tokens", "model_context_window_exceeded"):
            return ModelTurn([], truncated=True)
        content = answered(response.content)
        # Unchanged: the reasoning goes back with the results of the calls.
        conversation.messages.append({"role": "assistant", "content": content})
        calls = [
            ToolCall(block.id, block.name, dict(block.input))
            for block in content
            if block.type == "tool_use"
        ]
        text = "\n".join(block.text for block in content if block.type == "text").strip()
        return ModelTurn(calls, text)

    def add_results(
        self, conversation: ClaudeConversation, results: list[tuple[ToolCall, dict[str, Any]]]
    ) -> None:
        conversation.messages.append(
            {
                "role": "user",
                "content": [
                    {
                        "type": "tool_result",
                        "tool_use_id": call.id,
                        "content": dump_result(outcome),
                        "is_error": outcome.get("ok") is False,
                    }
                    for call, outcome in results
                ],
            }
        )
