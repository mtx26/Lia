"""The budget of a message covers its whole work, from its arrival: Home Assistant waits that
budget and 60 s more, then gives up (real MCP client over HTTP, the model scripted)."""

import asyncio
import time
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient
from mcp import types
from mcp.server.lowlevel import Server

from lia.app import create_app
from lia.config import Settings
from tests.fake_tempo import FakeTempo, Plain, over_http
from tests.scripted import ScriptedChat, says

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


def test_a_server_slow_to_list_its_tools_spends_the_budget(tmp_path: Path) -> None:
    """It is left out once the budget is spent; the person hears that time ran out, in time."""
    tempo, chat = FakeTempo([]), ScriptedChat(says("Voilà."))
    with over_http(tempo) as url, over_http(SlowToList({})) as slow:
        urls = {"tempo": url, "coachbox": slow}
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
        took = time.monotonic() - started
    assert answer.status_code == 200, answer.text
    assert took < BUDGET + 1
    assert tempo.calls[-1] == ("interrupt_turn", {"reason": "je manque de temps pour finir"})
    assert chat.steps  # the model was never asked
