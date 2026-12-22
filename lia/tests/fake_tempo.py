"""In-process MCP servers for Lia's tests: a fake Tempo that hands its questions over (the
contract of Tempo 0.25: ``inbox``, ``start_review``, ``answer_question`` in a review, a button
applied by ``start_turn``) or not (0.22), and plain servers. Lia talks to them with its real MCP
client, in memory or over real HTTP (``over_http``)."""

import asyncio
import contextlib
import json
import socket
import threading
import time
from collections.abc import AsyncIterator, Callable, Iterator
from contextlib import asynccontextmanager
from typing import Any

import uvicorn
from mcp import Client, types
from mcp.server.lowlevel import Server
from mcp.server.streamable_http_manager import StreamableHTTPSessionManager

from lia.server import ServerSession, ServerUnavailableError, _single

OBJECT = {"type": "object"}


def _result(value: dict[str, Any], meta: dict[str, Any] | None = None) -> types.CallToolResult:
    text = types.TextContent(type="text", text=json.dumps(value, ensure_ascii=False))
    return types.CallToolResult(content=[text], structuredContent=value, meta=meta)


def _tool(name: str, **meta: bool) -> types.Tool:
    return types.Tool(name=name, description=name, inputSchema=OBJECT, meta=meta or None)


class FakeTempo:
    """Records every call it receives; decides as Tempo 0.25 does: Lia's answer with proofs, in a
    review, is applied, and its notification offers the other choices to correct it; without an
    answer the notification asks the person. A message that is exactly a choice of the thread's
    question is applied at once, without a turn, even once the question is closed."""

    def __init__(self, items: list[dict[str, Any]], *, inbox: bool = True) -> None:
        self.items = items
        self.agenda = "Partiel de chimie"
        self.serves_inbox = inbox
        self.handed: set[str] = set()
        self.applied: list[tuple[str, str]] = []
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.replies: dict[str | None, dict[str, Any]] = {}
        """The replies kept by idempotency key."""
        self.notes_per_end = 1
        self.fails: set[tuple[str, str]] = set()
        """(tool, item): the calls of a review that fail."""

    def tools(self) -> list[types.Tool]:
        protocol = ["start_turn", "end_turn", "interrupt_turn"]
        read: dict[str, bool] = {}
        answer: list[types.Tool] = []
        if self.serves_inbox:  # 0.22 has neither the marks nor the answer
            protocol += ["inbox", "start_review"]
            read = {"lia/review": True}
            answer = [_tool("answer_question", **{"lia/first": True, "lia/proofs": True})]
        return [
            _tool("get_agenda", **read),
            _tool("list_places", **read),
            _tool("delete_activity"),
            _tool("decide_proposal", **{"lia/first": True}),
            _tool("clarify_request"),
            *answer,
            *(_tool(name, **{"lia/protocol": True}) for name in protocol),
        ]

    def item(self, item_id: str) -> dict[str, Any]:
        return next(item for item in self.items if item["id"] == item_id)

    def note(self, item_id: str, advice: str = "", applied: str = "") -> dict[str, Any]:
        """``applied``: the choice Tempo applied, left out of the buttons (the others correct)."""
        item = self.item(item_id)
        message = item["text"] + (f"\nLia conseille : {advice}" if advice else "")
        # The buttons as a server writes them: Home Assistant gives them their actions.
        actions = [{"title": c} for c in item["choices"] if c != applied]
        reply = {"title": "Répondre", "behavior": "textInput"}
        return {
            "title": "Question",
            "message": message,
            "sujet": "questions",
            "urgence": "info",
            "data": {"tag": f"lia-tempo-{item_id}", "actions": [*actions, reply]},
        }

    def end(self, turn: dict[str, Any]) -> dict[str, Any]:
        review, answer = turn["review"], turn.get("answer")
        if review is None:
            return {"reply": "ok", "status": "informative"}
        self.handed.add(review)
        if answer is None:  # the question as it is
            notes = [self.note(review)]
        else:
            choice, proofs = answer
            if proofs:  # Lia's proof check already passed: Tempo applies, the person may correct
                self.applied.append((review, choice))
            advice = f"{choice} : « {' / '.join(proofs)} »"
            notes = [self.note(review, advice, applied=choice if proofs else "")]
        return {"reply": "ok", "status": "completed", "notify": notes * self.notes_per_end}

    def press(self, text: str, thread: str) -> dict[str, Any] | None:
        """The reply to a button of the thread's question, applied; None: an ordinary message."""
        item_id = thread.removeprefix("lia-tempo-")
        item = next((item for item in self.items if item["id"] == item_id), None)
        if not self.serves_inbox or item is None or text not in item["choices"]:
            return None
        self.applied.append((item_id, text))
        said = f"Réponse appliquée : {text}"
        return {
            "reply": said,
            "status": "completed",
            "changed": True,
            "used_llm": False,
            "notify": [{**self.note(item_id), "message": said}],
        }

    def server(self) -> Server[Any]:
        async def list_tools(_: Any, __: Any) -> types.ListToolsResult:
            return types.ListToolsResult(tools=self.tools())

        async def call_tool(_: Any, params: types.CallToolRequestParams) -> types.CallToolResult:
            name, arguments = params.name, dict(params.arguments or {})
            self.calls.append((name, arguments))
            meta: dict[str, Any] = dict(params.meta or {})
            turn: dict[str, Any] = dict(meta.get("lia/turn") or {})
            given = arguments["item"]["id"] if name == "start_review" else turn.get("review")
            item_id = str(given)
            if (name, item_id) in self.fails:
                text = types.TextContent(type="text", text="Internal Server Error")
                return types.CallToolResult(content=[text], isError=True)
            if name == "inbox":
                waiting = [item for item in self.items if item["id"] not in self.handed]
                return _result({"items": waiting})
            if name == "start_review":
                if item_id in self.handed:  # no longer open: nothing to send
                    return _result({}, {"lia/reply": {"reply": "", "notify": []}})
                if not self.item(item_id)["choices"]:  # nothing to advise: sent as it is
                    self.handed.add(item_id)
                    return _result({}, {"lia/reply": {"reply": "", "notify": [self.note(item_id)]}})
                turn = {"review": item_id, "thread": "", "answer": None}
                return _result(
                    {"prompt": f"[revue] {self.item(item_id)['text']}"}, {"lia/turn": turn}
                )
            if name == "start_turn":
                key = arguments.get("idempotency_key")
                reply = self.replies.get(key) or self.press(
                    arguments["text"], arguments["conversation_id"]
                )
                if reply is not None:
                    if key is not None:
                        self.replies[key] = reply
                    return _result({}, {"lia/reply": reply})
                turn = {"review": None, "thread": arguments["conversation_id"], "answer": None}
                return _result({"prompt": arguments["text"]}, {"lia/turn": turn})
            if name in {"end_turn", "interrupt_turn"}:
                if name == "interrupt_turn":
                    turn["answer"] = None  # the question as it is
                return _result({}, {"lia/reply": self.end(turn)})
            if name == "answer_question":
                turn["answer"] = [arguments["choice"], arguments.get("proofs", [])]
                repeated = f"choix retenu : {arguments['choice']}"
                return _result({"ok": True, "detail": repeated}, {"lia/turn": turn})
            if name == "get_agenda":
                return _result({"ok": True, "events": [{"title": self.agenda}]}, {"lia/turn": turn})
            if name == "list_places":  # repeats the model's words, as Tempo's unknown place
                detail = f"« {arguments.get('query')} » : lieu introuvable"
                return _result({"ok": True, "count": 42, "detail": detail}, {"lia/turn": turn})
            return _result({"ok": True, "done": name}, {"lia/turn": turn})

        return Server("fake-tempo", on_list_tools=list_tools, on_call_tool=call_tool)


class Plain:
    """A server of plain tools (moodlebox, coachbox): each answers ``results[name]``."""

    def __init__(self, results: dict[str, dict[str, Any]], notify: bool = False) -> None:
        self.results = results
        self.notify = notify
        self.calls: list[str] = []

    def server(self) -> Server[Any]:
        async def list_tools(_: Any, __: Any) -> types.ListToolsResult:
            return types.ListToolsResult(tools=[_tool(name) for name in self.results])

        async def call_tool(_: Any, params: types.CallToolRequestParams) -> types.CallToolResult:
            self.calls.append(params.name)
            note = {"message": "Remise demain", "sujet": "moodle"}
            meta = {"lia/notify": [note]} if self.notify else None
            return _result(self.results[params.name], meta)

        return Server("plain", on_list_tools=list_tools, on_call_tool=call_tool)


def connecting(
    servers: dict[str, FakeTempo | Plain],
) -> Callable[[str, str, str, float], Any]:
    """Lia's ``connect`` for ``servers`` (by name; another name is out of reach)."""

    @asynccontextmanager
    async def connect(name: str, url: str, token: str, timeout: float) -> AsyncIterator[Any]:
        if name not in servers:
            raise ServerUnavailableError(f"{name} injoignable")
        try:
            async with Client(servers[name].server()) as client:
                yield ServerSession(name, client)
        except BaseExceptionGroup as group:  # as ``connect``
            raise _single(name, group) from None

    return connect


@contextlib.contextmanager
def over_http(server: FakeTempo | Plain, trap: bytes = b"", hang: bool = False) -> Iterator[str]:
    """``server`` over real HTTP, as Tempo serves it. A request holding ``trap`` never gets its
    answer: the connection drops, or hangs (``hang``)."""
    manager = StreamableHTTPSessionManager(app=server.server(), stateless=True, json_response=True)

    async def app(scope: Any, receive: Any, send: Any) -> None:
        if scope["type"] == "lifespan":
            await receive()
            async with manager.run():
                await send({"type": "lifespan.startup.complete"})
                await receive()
            await send({"type": "lifespan.shutdown.complete"})
            return
        message = await receive()
        if trap and trap in message.get("body", b""):
            if hang:
                await asyncio.sleep(3)
            return  # no answer: uvicorn closes the connection
        given = [message]

        async def again() -> Any:
            return given.pop() if given else await receive()

        await manager.handle_request(scope, again, send)

    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    web = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="critical"))
    thread = threading.Thread(target=web.run, daemon=True)
    thread.start()
    deadline = time.monotonic() + 15
    while not web.started and time.monotonic() < deadline:
        time.sleep(0.02)
    try:
        yield f"http://127.0.0.1:{port}/mcp"
    finally:
        web.should_exit = True
        thread.join(timeout=10)
