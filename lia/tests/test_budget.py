"""The budget of a message covers its whole work, from its arrival: Home Assistant waits that
budget and 60 s more, then gives up (real MCP client over HTTP, the model scripted)."""

import ast
import asyncio
import time
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from mcp import types
from mcp.server.lowlevel import Server

from lia import app as lia_app
from lia.app import create_app
from lia.config import Settings
from lia.loop import HA_MARGIN_SECONDS
from tests.fake_tempo import FakeTempo, Plain, over_http
from tests.scripted import ScriptedChat, calls, says

HA = "H" * 32
BUDGET = 5.5
"""Just above the shortest allowed (``MIN_CALL_SECONDS``)."""


class SlowToList(Plain):
    """Accepts the connection, lists its tools only once the budget is spent."""

    def server(self) -> Server[Any]:
        async def list_tools(_: Any, __: Any) -> types.ListToolsResult:
            await asyncio.sleep(BUDGET + 2)
            return types.ListToolsResult(tools=[])

        return Server("slow", on_list_tools=list_tools)


class SlowToCall(Plain):
    """Its tool answers only after Home Assistant has given up."""

    def server(self) -> Server[Any]:
        async def list_tools(_: Any, __: Any) -> types.ListToolsResult:
            tool = types.Tool(name="check_mail", inputSchema={"type": "object"})
            return types.ListToolsResult(tools=[tool])

        async def call_tool(_: Any, __: Any) -> types.CallToolResult:
            await asyncio.sleep(BUDGET + MARGIN + 2)
            return types.CallToolResult(content=[])

        return Server("slow", on_list_tools=list_tools, on_call_tool=call_tool)


def say(tmp_path: Path, chat: ScriptedChat, urls: dict[str, str]) -> tuple[Any, float]:
    """The response to one message, and how long it took."""
    settings = Settings(
        ha_token=HA,
        servers=urls,
        server_tokens={name: "T" * 32 for name in urls},
        data_dir=tmp_path,
        conversation_budget_seconds=BUDGET,
        call_timeout_seconds=60,
    )
    client = TestClient(
        create_app(settings, claude=object(), chat=chat),
        headers={"Authorization": f"Bearer {HA}"},
    )
    started = time.monotonic()
    answer = client.post("/v1/conversation", json={"text": "Ma séance ?"})
    return answer, time.monotonic() - started


def test_a_server_slow_to_list_its_tools_spends_the_budget(tmp_path: Path) -> None:
    """It is left out once the budget is spent; the person hears that time ran out, in time."""
    tempo, chat = FakeTempo([]), ScriptedChat(says("Voilà."))
    with over_http(tempo) as url, over_http(SlowToList({})) as slow:
        answer, took = say(tmp_path, chat, {"tempo": url, "coachbox": slow})
    assert answer.status_code == 200, answer.text
    assert took < BUDGET + 1
    assert tempo.calls[-1] == ("interrupt_turn", {"reason": "je manque de temps pour finir"})
    assert chat.steps  # the model was never asked


MARGIN = 3.0
"""Home Assistant's margin in these tests (60 s in production)."""


def test_a_call_still_running_when_home_assistant_gives_up(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Lia stops waiting just before Home Assistant gives up: the person hears that the last
    action may or may not be done. The leading server's turn is left unfinished."""
    monkeypatch.setattr(lia_app, "HA_MARGIN_SECONDS", MARGIN)
    monkeypatch.setattr(lia_app, "REPLY_SECONDS", 1.0)
    tempo, chat = FakeTempo([]), ScriptedChat(calls(("check_mail", {})), says("Fait."))
    with over_http(tempo) as url, over_http(SlowToCall({})) as slow:
        answer, took = say(tmp_path, chat, {"tempo": url, "coachbox": slow})
    assert answer.status_code == 200, answer.text
    assert took < BUDGET + MARGIN
    reply = answer.json()
    assert reply["reply"] == (
        "Je manque de temps : je ne sais pas si la dernière action a abouti, vérifiez."
    )
    assert (reply["status"], reply["error"]) == ("interrupted", "out_of_time")
    assert reply["servers"] == ["tempo", "coachbox"]
    assert [name for name, _ in tempo.calls] == ["start_turn"]


def test_lia_knows_how_long_home_assistant_waits() -> None:
    const = Path(__file__).resolve().parents[2] / "custom_components" / "lia" / "const.py"
    for node in ast.walk(ast.parse(const.read_text())):
        if isinstance(node, ast.AnnAssign) and getattr(node.target, "id", "") == (
            "CONVERSATION_MARGIN_SECONDS"
        ):
            assert ast.literal_eval(node.value) == HA_MARGIN_SECONDS  # type: ignore[arg-type]
            return
    pytest.fail("CONVERSATION_MARGIN_SECONDS not found")
