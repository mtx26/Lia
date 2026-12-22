"""Several MCP servers in one message (no network, no Claude): the leading server's turn, the
plain tools of the others, a server out of reach."""

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi.testclient import TestClient
from mcp import Client, MCPError, types
from mcp.server.lowlevel import Server

from lia.app import create_app
from lia.config import Settings
from lia.loop import LLMUnavailableError, ModelTurn, ToolCall
from lia.server import (
    SERVICES,
    Outcome,
    ServerSession,
    ServerTurn,
    ServerUnavailableError,
    Tools,
    identity,
    merge,
)
from tests.scripted import ScriptedChat, calls, says

HA = "H" * 32
IDENTITY = f"{identity('Lia')}\n\n{SERVICES}"


def tool(name: str) -> dict[str, Any]:
    return {"name": name, "description": name, "input_schema": {"type": "object"}}


class LeadTurn:
    name = "planner"

    def __init__(self, text: str) -> None:
        self._text = text
        self.acted: list[str] = []

    def prompt(self) -> str:
        return f"[planner] {self._text}"

    def ended(self) -> bool:
        return False

    async def act(self, call: ToolCall, calls: int, answer: int) -> dict[str, Any]:
        self.acted.append(call.name)
        return {"ok": True, "by": "planner"}

    async def finish(self, text: str, said: list[str]) -> dict[str, Any]:
        block = {"element": "planner-preview", "title": "Aperçu", "text": "avant/après"}
        return {
            "reply": f"{text} (planner)",
            "changed": True,
            "status": "completed",
            "display": [block],
        }

    async def abort(self, reason: str) -> dict[str, Any]:
        return {"reply": reason, "changed": False, "status": "interrupted"}


class Lead:
    name = "planner"

    async def tools(self) -> Tools:
        return Tools("Consigne du planificateur.", [tool("plan")], frozenset(), leads=True)

    async def start(self, text: str, *rest: Any) -> LeadTurn:
        return LeadTurn(text)


class Plain:
    name = "coach"

    def __init__(self) -> None:
        self.called: list[str] = []

    async def tools(self) -> Tools:
        return Tools("Consigne du coach.", [tool("session"), tool("plan")], frozenset())

    async def call(self, name: str, arguments: dict[str, Any]) -> Outcome:
        self.called.append(name)
        block = {"element": "coach-session", "title": "Séance", "text": "Mardi 18 h"}
        return Outcome({"ok": True, "by": "coach"}, changed=True, display=[block])


def lia(tmp_path: Path, chat: ScriptedChat, sessions: dict[str, Any], **more: Any) -> TestClient:
    @asynccontextmanager
    async def connect(name: str, url: str, token: str, timeout: float) -> AsyncIterator[Any]:
        if name not in sessions:
            raise ServerUnavailableError(f"{name} injoignable")
        yield sessions[name]

    names = [*sessions, "away"]
    settings = Settings(
        ha_token=HA,
        servers={name: f"http://{name}/mcp" for name in names},
        server_tokens={name: "T" * 32 for name in names},
        data_dir=tmp_path,
        **more,
    )
    app = create_app(settings, claude=object(), server=connect, chat=chat)
    return TestClient(app, headers={"Authorization": f"Bearer {HA}"})


def say(client: TestClient, text: str) -> dict[str, Any]:
    answer = client.post("/v1/conversation", json={"text": text})
    assert answer.status_code == 200, answer.text
    return dict(answer.json())


def test_the_leading_server_and_the_plain_tools_of_the_others(tmp_path: Path) -> None:
    coach = Plain()
    chat = ScriptedChat(calls(("session", {}), ("plan", {})), says("C'est fait."))
    reply = say(lia(tmp_path, chat, {"planner": Lead(), "coach": coach}), "Ajoute une séance")
    assert chat.tools is not None
    assert [t["name"] for t in chat.tools.tools] == ["plan", "session"]  # "plan" once: planner's
    assert chat.tools.instructions == (
        f"{IDENTITY}\n\n## planner\nConsigne du planificateur.\n\n## coach\nConsigne du coach.\n\n"
        "Services injoignables pour ce message : away. Dis-le si la demande en dépend."
    )
    assert chat.opened[-1][1] == "[planner] Ajoute une séance"
    assert [outcome["by"] for _, outcome in chat.results[0]] == ["coach", "planner"]
    assert coach.called == ["session"]
    assert reply["reply"] == "C'est fait. (planner)"  # the leading server writes the reply
    assert reply["servers"] == ["planner", "coach"]
    assert [(b["element"], b["server"]) for b in reply["display"]] == [
        ("planner-preview", "planner"),  # the leading server's first
        ("coach-session", "coach"),
    ]


def test_without_a_leading_server_lia_answers(tmp_path: Path) -> None:
    chat = ScriptedChat(calls(("session", {})), says("Séance notée."))
    reply = say(lia(tmp_path, chat, {"coach": Plain()}), "Ajoute une séance")
    assert chat.opened[-1][1] == "Ajoute une séance"
    assert reply == {
        "reply": "Séance notée.",
        "used_llm": True,
        "changed": True,  # the server said so (lia/changed)
        "status": "completed",
        "servers": ["coach"],
        "display": [
            {"element": "coach-session", "title": "Séance", "text": "Mardi 18 h", "server": "coach"}
        ],
    }


def test_no_server_reachable_is_503(tmp_path: Path) -> None:
    client = lia(tmp_path, ScriptedChat(says("jamais")), {})
    assert client.post("/v1/conversation", json={"text": "Salut"}).status_code == 503


def test_a_plain_server_s_error_is_read_by_the_model() -> None:
    import asyncio

    class Failing:
        name = "coach"

        async def call_tool(self, name: str, arguments: dict[str, Any]) -> Any:
            raise MCPError(-1, "boom")

    session = ServerSession("coach", Failing())  # type: ignore[arg-type]
    outcome = asyncio.run(session.call("session", {}))
    assert outcome.result["ok"] is False and "coach" in outcome.result["error"]
    assert not outcome.changed and outcome.display == []


def test_the_assistant_s_name_or_its_own_prompt(tmp_path: Path) -> None:
    """Another home names its assistant, or writes who it is (from a file too); how Lia works
    with the services stays."""
    prompt = tmp_path / "prompt.txt"
    prompt.write_text("You are Max, the family's assistant.\n", encoding="utf-8")
    for more, who in (
        ({"assistant_name": "Max"}, identity("Max")),
        ({"system_prompt": "Tu es Max."}, "Tu es Max."),
        ({"system_prompt_file": prompt}, "You are Max, the family's assistant."),
        ({"system_prompt": " "}, identity("Lia")),
    ):
        chat = ScriptedChat(says("Bonjour."))
        say(lia(tmp_path, chat, {"planner": Lead()}, **more), "Salut")
        assert chat.tools is not None
        assert chat.tools.instructions.startswith(f"{who}\n\n{SERVICES}\n\n")
    with pytest.raises(ValueError, match="only one"):
        lia(tmp_path, ScriptedChat(), {}, system_prompt="A", system_prompt_file=prompt)


def test_one_server_s_instructions_and_tools_are_given_as_they_are() -> None:
    """One server (Tempo alone): the model reads what it serves, after Lia's identity."""
    alone = Tools("Consigne.", [tool("plan"), tool("free")], frozenset({"free"}), leads=True)
    merged = merge({"planner": alone}, [], identity("Lia"))
    assert merged == Tools(f"{IDENTITY}\n\nConsigne.", alone.tools, alone.first)


def test_a_tool_left_out_by_a_name_collision_is_not_run_first() -> None:
    planner = Tools("P.", [tool("plan")], frozenset())
    coach = Tools("C.", [tool("plan"), tool("session")], frozenset({"plan", "session"}))
    merged = merge({"planner": planner, "coach": coach}, [], "Tu es Lia.")
    assert [t["name"] for t in merged.tools] == ["plan", "session"]
    assert merged.first == frozenset({"session"})  # "plan" is the planner's, not run first


def test_a_server_whose_tools_cannot_be_listed_is_skipped(tmp_path: Path) -> None:
    class Unlisted(Plain):
        async def tools(self) -> Tools:
            raise MCPError(-1, "boom")

    chat = ScriptedChat(says("Je ne peux pas joindre le coach."))
    reply = say(lia(tmp_path, chat, {"planner": Lead(), "coach": Unlisted()}), "Ma séance ?")
    assert chat.tools is not None
    assert "Services injoignables pour ce message : coach, away." in chat.tools.instructions
    assert reply["servers"] == ["planner"]


def test_a_change_by_a_plain_server_is_in_the_reply(tmp_path: Path) -> None:
    """The leading server changed nothing, the coach did: the reply says something changed (Home
    Assistant then tells the integrations of the turn's servers)."""

    class Unchanged(LeadTurn):
        async def finish(self, text: str, said: list[str]) -> dict[str, Any]:
            return {"reply": text, "changed": False, "status": "completed"}

    class QuietLead(Lead):
        async def start(self, text: str, *rest: Any) -> LeadTurn:
            return Unchanged(text)

    chat = ScriptedChat(calls(("session", {})), says("Séance ajoutée."))
    reply = say(lia(tmp_path, chat, {"planner": QuietLead(), "coach": Plain()}), "Relis mes mails")
    assert reply["changed"] is True and reply["servers"] == ["planner", "coach"]


def test_the_notifications_of_the_turn_are_in_the_reply(tmp_path: Path) -> None:
    """The leading server's notifications first, then those of a plain call (``lia/notify``):
    Home Assistant sends them to its phones."""
    mine = {"message": "Pars à 7 h 40", "sujet": "routine", "urgence": "important"}
    theirs = {"message": "Séance mardi", "sujet": "coach"}

    class Noting(LeadTurn):
        async def finish(self, text: str, said: list[str]) -> dict[str, Any]:
            return {"reply": text, "changed": True, "status": "completed", "notify": [mine]}

    class NotingLead(Lead):
        async def start(self, text: str, *rest: Any) -> LeadTurn:
            return Noting(text)

    class NotingCoach(Plain):
        async def call(self, name: str, arguments: dict[str, Any]) -> Outcome:
            return Outcome({"ok": True}, notify=[theirs])

    chat = ScriptedChat(calls(("session", {})), says("C'est noté."))
    sessions = {"planner": NotingLead(), "coach": NotingCoach()}
    reply = say(lia(tmp_path, chat, sessions), "Rappelle-moi de partir")
    assert reply["notify"] == [mine, theirs]
    assert "notify" not in say(lia(tmp_path, ScriptedChat(says("Rien.")), {"coach": Plain()}), "?")


@pytest.mark.parametrize(
    ("step", "changed", "done"),
    [
        (calls(("session", {})), True, "Une partie de la demande a déjà été faite"),
        (calls(("plan", {})), False, "Rien n'a été modifié"),
    ],
    ids=["after-a-plain-change", "leading-server-only"],
)
def test_an_outage_tells_what_a_plain_call_already_changed(
    tmp_path: Path, step: Any, changed: bool, done: str
) -> None:
    """Claude fails after the model's first calls. The leading server keeps nothing of its
    unfinished turn, but a plain call's change is done (coachbox imported sessions into Tempo):
    the reply must not say that nothing changed, and keeps the servers and notifications of the
    turn. The error stays: Home Assistant shows a question again on it. Nothing of the message
    is kept in the history."""
    note = {"message": "Séance importée", "sujet": "coach"}
    block = {"element": "coach-session", "title": "Séance", "text": "Mardi 18 h"}

    class Importing(Plain):
        async def call(self, name: str, arguments: dict[str, Any]) -> Outcome:
            return Outcome({"ok": True}, changed=True, notify=[note], display=[block])

    chat = ScriptedChat(step, LLMUnavailableError("erreur LLM 529"))
    client = lia(tmp_path, chat, {"planner": Lead(), "coach": Importing()})
    reply = say(client, "Relis mes mails")
    assert reply["error"] == "llm_unavailable" and reply["status"] == "interrupted"
    assert reply["reply"] == (
        f"Je ne peux pas traiter la demande pour l'instant : erreur LLM 529. {done} ; "
        "réessayez dans un moment."
    )
    assert reply["changed"] is changed
    assert reply.get("servers") == (["planner", "coach"] if changed else None)
    assert reply.get("notify") == ([note] if changed else None)
    assert reply.get("display") == ([{**block, "server": "coach"}] if changed else None)
    chat.steps.append(says("Oui ?"))
    say(client, "Et alors ?")
    history, _ = chat.opened[-1]
    assert history == []


def test_lia_s_own_words_in_the_person_s_language(tmp_path: Path) -> None:
    """Assist's language reaches the model and what Lia says itself: Claude unavailable after a
    change, a turn without a leading server that cannot finish."""
    chat = ScriptedChat(calls(("session", {})), LLMUnavailableError("LLM error 529"))
    client = lia(tmp_path, chat, {"planner": Lead(), "coach": Plain()})
    reply = client.post("/v1/conversation", json={"text": "Relis", "language": "en-GB"}).json()
    assert chat.language == "en"
    assert reply["reply"] == (
        "I can't handle the request right now: LLM error 529. Part of the request was already "
        "done; try again in a moment."
    )
    alone = {"coach": Plain()}
    truncated = ModelTurn([], truncated=True)
    reply = say(lia(tmp_path, ScriptedChat(truncated), alone), "Relis")
    assert reply["reply"] == "Je n'ai pas pu terminer : réponse du modèle tronquée."
    english = lia(tmp_path, ScriptedChat(truncated), alone)
    reply = english.post("/v1/conversation", json={"text": "Relis", "language": "en"}).json()
    assert reply["reply"] == "I couldn't finish: the model's answer was cut off."


@pytest.mark.parametrize(
    ("annotations", "error", "changed"),
    [
        (types.ToolAnnotations(read_only_hint=False), False, True),
        (types.ToolAnnotations(read_only_hint=False), True, False),
        (types.ToolAnnotations(read_only_hint=True), False, False),
        (None, False, False),
    ],
    ids=["writes", "writes-refused", "reads", "says-nothing"],
)
def test_a_call_to_a_tool_marked_as_writing_changed_something(
    annotations: types.ToolAnnotations | None, error: bool, changed: bool
) -> None:
    """Home Assistant's Assist API (intent__HassTurnOn...) knows nothing of ``lia/changed``: it
    marks each tool read-only or not. A call that succeeds on a tool marked as writing changed
    something; a refused one did not. A server that marks nothing keeps ``lia/changed`` alone."""
    import asyncio

    async def list_tools(_: Any, __: Any) -> types.ListToolsResult:
        listed = types.Tool(
            name="HassTurnOn", inputSchema={"type": "object"}, annotations=annotations
        )
        return types.ListToolsResult(tools=[listed])

    async def call_tool(_: Any, params: types.CallToolRequestParams) -> types.CallToolResult:
        text = types.TextContent(type="text", text="no match" if error else "action_done")
        return types.CallToolResult(content=[text], isError=error)

    async def run() -> Outcome:
        server = Server("ha", on_list_tools=list_tools, on_call_tool=call_tool)
        async with Client(server) as client:
            session = ServerSession("homeassistant", client)
            await session.tools()
            return await session.call("HassTurnOn", {"name": "Lampe"})

    assert asyncio.run(run()).changed is changed


def test_the_leading_server_reads_the_answer_of_each_call() -> None:
    class Client:
        def __init__(self) -> None:
            self.metas: list[dict[str, Any]] = []

        async def call_tool(self, name: str, arguments: dict[str, Any], meta: Any) -> Any:
            self.metas.append(dict(meta))
            more = {"lia/turn": {"n": len(self.metas)}}
            return SimpleNamespace(is_error=False, meta=more, structured_content={"ok": True})

    client = Client()
    turn = ServerTurn("planner", client, "p", {"n": 0}, frozenset({"list_places"}))  # type: ignore[arg-type]
    asyncio.run(turn.act(ToolCall("1", "list_places", {}), 2, 3))
    assert client.metas == [{"lia/turn": {"n": 0}, "lia/calls": 2, "lia/answer": 3}]
