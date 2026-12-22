"""Claude as Lia's model: Anthropic's SDK against a scripted API (no network, no key)."""

import asyncio
import json
from pathlib import Path
from typing import Any

import httpx2
import pytest
from anthropic import AsyncAnthropic, DefaultAsyncHttpxClient
from fastapi.testclient import TestClient

from lia.app import create_app
from lia.claude import ClaudeChat, build_client
from lia.config import Settings
from lia.loop import LLMUnavailableError, ModelTurn
from lia.server import Tools
from lia.store import Store

HA = "H" * 32
TOOL = {"name": "get_agenda", "description": "L'agenda", "input_schema": {"type": "object"}}
TOOLS = Tools("Tu es Lia.", [TOOL], frozenset())
SHAPE: dict[str, Any] = {"effort": "medium", "max_tokens": 16_000}
THOUGHT = {"type": "thinking", "thinking": "", "signature": "sig"}
CALL = {"type": "tool_use", "id": "t1", "name": "get_agenda", "input": {"day": "demain"}}


def text(words: str) -> dict[str, Any]:
    return {"type": "text", "text": words}


def message(*content: dict[str, Any], stop: str = "end_turn") -> httpx2.Response:
    body = {
        "id": "msg_1",
        "type": "message",
        "role": "assistant",
        "model": "claude-opus-5-5",
        "content": list(content),
        "stop_reason": stop,
        "stop_sequence": None,
        "usage": {"input_tokens": 5, "output_tokens": 7, "cache_read_input_tokens": 100},
    }
    return httpx2.Response(200, json=body)


def error(status: int, kind: str, code: str | None = None) -> httpx2.Response:
    detail = {"type": kind, "message": "non"} | ({"details": {"error_code": code}} if code else {})
    return httpx2.Response(status, json={"type": "error", "error": detail})


class Api:
    """The Claude API: gives ``answers`` in order, keeps the requests."""

    def __init__(self, *answers: httpx2.Response | Exception) -> None:
        self.answers = list(answers)
        self.asked: list[dict[str, Any]] = []
        self.betas: list[str] = []
        self.client = AsyncAnthropic(
            api_key="k",
            max_retries=0,
            http_client=DefaultAsyncHttpxClient(transport=httpx2.MockTransport(self._answer)),
        )

    def _answer(self, request: httpx2.Request) -> httpx2.Response:
        if request.method == "POST":
            self.asked.append(json.loads(request.content))
            self.betas.append(request.headers.get("anthropic-beta", ""))
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer


async def step(*answers: httpx2.Response | Exception, language: str = "fr") -> ModelTurn:
    chat = ClaudeChat(Api(*answers).client, TOOLS, "claude-opus-5-5", language, **SHAPE)
    return await chat.step(chat.open([], "Salut"), 5)


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


@pytest.mark.anyio
async def test_a_message_with_a_tool() -> None:
    """The answer goes back unchanged with the result; each call reads the cache of the one
    before: same tools, instructions and earlier messages."""
    api = Api(message(THOUGHT, CALL, stop="tool_use"), message(THOUGHT, text("Un cours.")))
    chat = ClaudeChat(api.client, TOOLS, "claude-opus-5-5", effort="high", max_tokens=1234)
    history = [{"role": "user", "content": "Salut"}, {"role": "assistant", "content": " "}]
    conversation = chat.open(history, "Et demain ?")
    turn = await chat.step(conversation, 5)
    ((call,), words) = turn.calls, turn.text
    assert (call.id, call.name, call.arguments, words) == ("t1", "get_agenda", CALL["input"], "")
    chat.add_results(conversation, [(call, {"ok": True, "cours": "Chimie"})])
    assert await chat.step(conversation, 5) == ModelTurn([], "Un cours.")

    first, second = api.asked
    assert first["messages"] == [
        {"role": "user", "content": "Salut"},
        {"role": "assistant", "content": "…"},
        {"role": "user", "content": "Et demain ?"},
    ]
    assert (first["output_config"], first["max_tokens"]) == ({"effort": "high"}, 1234)
    same = ("model", "tools", "system", "output_config", "cache_control", "fallbacks")
    assert {k: first[k] for k in same} == {k: second[k] for k in same}
    assert first["tools"] == [TOOL] and first["system"][0]["text"] == "Tu es Lia."
    assert second["messages"][:3] == first["messages"]
    answer, results = second["messages"][3:]
    assert answer == {"role": "assistant", "content": [THOUGHT, CALL]}
    (result,) = results["content"]
    assert (result["tool_use_id"], result["is_error"]) == ("t1", False)
    assert json.loads(result["content"]) == {"ok": True, "cours": "Chimie"}


@pytest.mark.anyio
async def test_when_another_model_goes_on_the_calls_of_the_first_are_void() -> None:
    switch = {
        "type": "fallback",
        "from": {"model": "claude-opus-5-5"},
        "to": {"model": "claude-opus-4-8"},
        "trigger": {"type": "refusal", "category": "bio"},
    }
    api = Api(
        message(THOUGHT, text("Je regarde."), CALL, switch, {**CALL, "id": "t2"}, stop="tool_use"),
        message(text("Voilà.")),
    )
    chat = ClaudeChat(api.client, TOOLS, "claude-opus-5-5", **SHAPE)
    conversation = chat.open([], "Salut")
    turn = await chat.step(conversation, 5)
    assert [call.id for call in turn.calls] == ["t2"]
    chat.add_results(conversation, [(turn.calls[0], {"ok": False, "error": "x"})])
    await chat.step(conversation, 5)
    answer, results = api.asked[1]["messages"][1:]
    assert [block["type"] for block in answer["content"]] == ["text", "fallback", "tool_use"]
    assert results["content"][0]["is_error"] is True
    assert api.asked[0]["fallbacks"] == "default" and "server-side-fallback" in api.betas[0]


@pytest.mark.anyio
async def test_an_answer_that_is_not_one() -> None:
    assert (await step(message(stop="refusal"))).refused
    assert (await step(message(text("Dem"), stop="max_tokens"))).truncated


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("failure", "told"),
    [
        (error(401, "authentication_error"), "accès à l'API Claude refusé (clé)"),
        (error(403, "permission_error"), "accès à l'API Claude refusé (clé)"),
        (error(402, "billing_error"), "crédit ou plafond de l'API Claude épuisé"),
        (
            error(429, "rate_limit_error", "enforced_spend_limit_reached"),
            "crédit ou plafond de l'API Claude épuisé",
        ),
        (error(429, "rate_limit_error"), "quota LLM atteint"),
        (error(400, "invalid_request_error"), "erreur LLM 400"),
        (error(529, "overloaded_error"), "erreur LLM 529"),
        (httpx2.ConnectError("x"), "LLM injoignable"),
        (TimeoutError(), "LLM injoignable"),
    ],
)
async def test_the_person_is_told_why(failure: httpx2.Response | Exception, told: str) -> None:
    with pytest.raises(LLMUnavailableError) as raised:
        await step(failure)
    assert str(raised.value) == told


@pytest.mark.anyio
async def test_the_time_given_runs_out() -> None:
    """The loop's budget is spent, not Claude out of reach: the loop tells which."""

    async def slow(request: httpx2.Request) -> httpx2.Response:
        await asyncio.sleep(1)
        return message(text("Trop tard."))

    transport = httpx2.MockTransport(slow)
    client = AsyncAnthropic(
        api_key="k", max_retries=0, http_client=DefaultAsyncHttpxClient(transport=transport)
    )
    chat = ClaudeChat(client, TOOLS, "claude-opus-5-5", **SHAPE)
    with pytest.raises(TimeoutError):
        await chat.step(chat.open([], "Salut"), 0.05)


@pytest.mark.anyio
async def test_the_person_is_told_why_in_their_language() -> None:
    with pytest.raises(LLMUnavailableError, match=r"^LLM error 529$"):
        await step(error(529, "overloaded_error"), language="en")


def settings(tmp_path: Path, **more: Any) -> Settings:
    servers = {"planner": "http://planner/mcp"}
    tokens = {"planner": "T" * 32}
    return Settings(ha_token=HA, servers=servers, server_tokens=tokens, data_dir=tmp_path, **more)


def test_the_key(tmp_path: Path) -> None:
    assert build_client(settings(tmp_path, anthropic_api_key=" \n")) is None
    client = build_client(settings(tmp_path, anthropic_api_key="sk-x\n"))
    assert client is not None and client.api_key == "sk-x"


def listed(name: str, *, able: bool) -> dict[str, Any]:
    on, off = {"supported": True}, {"supported": able}
    capabilities = {
        "effort": {**off, "low": off, "medium": off, "high": off, "max": off, "xhigh": off},
        "thinking": {"supported": True, "types": {"adaptive": off, "enabled": on}},
    }
    return {"id": name, "type": "model", "display_name": name, "capabilities": capabilities}


def test_the_model_is_chosen_among_those_lia_can_use(tmp_path: Path) -> None:
    store = Store(tmp_path / "lia.sqlite3")
    store.choose_model("gemini-3.8-flash")  # chosen when Lia used Gemini
    models = [
        listed("claude-sonnet-5-5", able=True),
        listed("claude-haiku-4-5", able=False),
        listed("claude-opus-5-5", able=True),
    ]
    page = {"data": models, "has_more": False, "first_id": "a", "last_id": "b"}
    api = Api(
        httpx2.Response(200, json=page), message(stop="max_tokens"), error(404, "not_found_error")
    )
    lia = TestClient(
        create_app(settings(tmp_path, llm_effort="low"), claude=api.client),
        headers={"Authorization": f"Bearer {HA}"},
    )
    assert lia.get("/v1/llm").json() == {
        "enabled": True,
        "model": "claude-opus-5-5",
        "default": "claude-opus-5-5",
        "models": ["claude-opus-5-5", "claude-sonnet-5-5"],
        "budget_seconds": 90.0,
    }
    unknown = lia.put("/v1/llm", json={"model": "claude-haiku-4-5"})
    assert unknown.status_code == 422 and api.asked == []
    assert lia.put("/v1/llm", json={"model": "claude-sonnet-5-5"}).json()["model"] == (
        "claude-sonnet-5-5"
    )
    assert api.asked[0]["model"] == "claude-sonnet-5-5"  # tried before it is kept
    assert api.asked[0]["output_config"] == {"effort": "low"}  # as a message will ask
    assert lia.put("/v1/llm", json={"model": None}).status_code == 422
    assert store.model() == "claude-sonnet-5-5"
