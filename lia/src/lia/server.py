"""The MCP servers of a message, through the official ``mcp`` client.

Each server serves its instructions and tools. A server may lead the turn: it serves the
turn's own tools too (``_meta`` ``lia/protocol``: ``start_turn``, ``end_turn``,
``interrupt_turn``, never given to the model), writes the prompt and the reply, and keeps its
rules over the whole message. The turn is kept here between calls: ``lia/turn`` goes back with
each call, with ``lia/calls`` (calls in the model's answer) and ``lia/answer`` (that answer's
number in the turn, from 1); the call that ends the turn receives
``lia/reply``, the response for Home Assistant. The first server (in ``LIA_SERVERS`` order) with
these tools leads; another one is left out (its tools need its turn). The tools of the other
servers are plain calls; a result's ``_meta`` ``lia/changed`` says it changed something, and its
``lia/display`` gives blocks to show beside the text (as the leading server's reply ``display``):
``{"element", "title", "text", "data", "actions"}``, drawn by the element a service's Home
Assistant integration defines, else by ``text``. Tools marked ``lia/first`` run before the
others of an answer. A result's ``_meta`` ``lia/notify`` (as the leading server's reply
``notify``) lists notifications to send: ``{"message", "sujet", "title", "urgence", "data"}``,
delivered by Lia's Home Assistant integration to the phones of its options. The
server decides what to notify (a reminder the person confirmed, for
example); a notification lives only in the reply of the turn that caused it, so it is never sent
twice: a replayed reply is only read when the first one never reached Home Assistant.

A leading server may also hand over its questions (``inbox``, ``start_review``: turn tools too):
each is reviewed in a turn without a person (``app.py``), with only the tools it marks
``lia/review`` and those it marks ``lia/proofs``, plus a fixed list of the other servers' reads.
A tool marked ``lia/proofs`` is the review's answer, never given in a conversation. It runs only
with ``proofs`` (one at least) that each appear word for word in a result of the turn: the
server's notification quotes them, so the model cannot invent one. A person's answer by a button
needs no model: ``start_turn`` applies it and gives ``lia/reply`` at once.
"""

import logging
import unicodedata
from collections.abc import AsyncIterator, Callable, Mapping, Sequence
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from dataclasses import dataclass, field
from typing import Any, Protocol, cast

import httpx2
from mcp import Client, MCPError
from mcp.client.streamable_http import streamable_http_client
from mcp.types import CallToolResult, RequestParamsMeta

from lia.loop import Reply, ToolCall
from lia.texts import DEFAULT, say

TURN, CALLS, REPLY, CHANGED = "lia/turn", "lia/calls", "lia/reply", "lia/changed"
ANSWER = "lia/answer"
DISPLAY, NOTIFY = "lia/display", "lia/notify"
PROTOCOL, FIRST, REVIEW, PROOFS = "lia/protocol", "lia/first", "lia/review", "lia/proofs"
CONFLICT = "idempotency key already used"
logger = logging.getLogger(__name__)


class ServerUnavailableError(RuntimeError):
    """The server could not be reached or failed: it keeps nothing of the turn."""


class KeyReusedError(RuntimeError):
    """The idempotency key was already used for another message (Home Assistant: 409)."""


@dataclass(frozen=True, slots=True)
class Tools:
    """What the model receives: the server's instructions and tools, in its order."""

    instructions: str
    tools: list[dict[str, Any]]
    first: frozenset[str]
    """Tools run before the others of an answer (the user's decisions)."""
    leads: bool = False
    """The server serves the turn's own tools (``lia/protocol``)."""
    protocol: frozenset[str] = frozenset()
    """The turn's own tools, never given to the model."""
    review: frozenset[str] = frozenset()
    """Tools a review turn may use (``lia/review``)."""
    proofs: frozenset[str] = frozenset()
    """Lia's answer in a review: its ``proofs`` must be quoted from the turn's results
    (``lia/proofs``)."""

    def serves(self, name: str) -> bool:
        return name in self.protocol or any(tool["name"] == name for tool in self.tools)

    def reviewing(self, *, lead: bool, allowed: frozenset[str]) -> "Tools":
        """The tools of a review turn: the leading server's marked ones (``lia/review``, and
        ``lia/proofs``: its answer, checked), another server's named in ``allowed``."""
        return self._only((self.review | self.proofs) if lead else allowed)

    def talking(self) -> "Tools":
        """The tools of a conversation: all but the answer of a review (``lia/proofs``)."""
        return self._only(frozenset(tool["name"] for tool in self.tools) - self.proofs)

    def _only(self, keep: frozenset[str]) -> "Tools":
        tools = [tool for tool in self.tools if tool["name"] in keep]
        names = frozenset(tool["name"] for tool in tools)
        return Tools(
            self.instructions,
            tools,
            self.first & names,
            self.leads,
            self.protocol,
            self.review & names,
            self.proofs & names,
        )


@dataclass(frozen=True, slots=True)
class Outcome:
    """A plain call's outcome (``ServerSession.call``)."""

    result: dict[str, Any]
    changed: bool = False
    display: list[dict[str, Any]] = field(default_factory=list)
    notify: list[dict[str, Any]] = field(default_factory=list)


def _text(result: CallToolResult) -> str:
    return " ".join(getattr(part, "text", "") for part in result.content).strip()


class ServerTurn:
    """A turn of the server kept by Lia (``loop.TurnPort``)."""

    def __init__(
        self, name: str, client: Client, prompt: str, turn: Any, served: frozenset[str]
    ) -> None:
        self.name, self._name, self._client = name, name, client
        self._prompt, self._turn, self._served = prompt, turn, served
        self._reply: Reply | None = None

    def prompt(self) -> str:
        return self._prompt

    def ended(self) -> bool:
        return self._reply is not None

    async def act(self, call: ToolCall, calls: int, answer: int) -> dict[str, Any]:
        if call.name not in self._served:  # never the turn's own tools
            return {"ok": False, "error": f"opération inconnue : {call.name}"}
        return await self._call(call.name, call.arguments, calls, answer)

    async def finish(self, text: str, said: list[str]) -> Reply:
        # Tempo 0.22 adds its open question to the reply unless ``said`` holds it already;
        # 0.23 ignores ``said``: stop sending it once 0.22 is gone.
        return await self._call("end_turn", {"text": text, "said": said})

    async def abort(self, reason: str) -> Reply:
        return await self._call("interrupt_turn", {"reason": reason})

    async def _call(
        self, name: str, arguments: dict[str, Any], calls: int = 1, answer: int = 1
    ) -> dict[str, Any]:
        # The server sees only its own calls: ``answer`` tells it that the model already read
        # elsewhere in the turn (Tempo refuses a decision after the first answer).
        meta = cast(RequestParamsMeta, {TURN: self._turn, CALLS: calls, ANSWER: answer})
        result = await self._client.call_tool(name, arguments, meta=meta)
        if result.is_error:  # the turn itself was refused (never an outcome of the model)
            detail = _text(result)
            raise _refused(self._name, detail)
        more = result.meta or {}
        if REPLY in more:
            self._reply = dict(more[REPLY])
            return self._reply
        self._turn = more[TURN]
        return dict(result.structured_content or {})


class ServerSession:
    """One connection to the server, for one message."""

    def __init__(self, name: str, client: Client) -> None:
        self.name, self._name, self._client = name, name, client
        self._writes: frozenset[str] = frozenset()
        """Tools the server marks as not read-only (``readOnlyHint: false``), as Home Assistant
        does without knowing ``lia/changed``: a call that succeeds on one changed something."""

    async def tools(self) -> Tools:
        listed = (await self._client.list_tools()).tools
        served = [tool for tool in listed if not (tool.meta or {}).get(PROTOCOL)]
        self._writes = frozenset(
            t.name for t in served if t.annotations and t.annotations.read_only_hint is False
        )

        def marked(mark: str) -> frozenset[str]:
            return frozenset(t.name for t in served if (t.meta or {}).get(mark))

        return Tools(
            leads=len(served) < len(listed),
            instructions=self._client.instructions or "",
            tools=[
                {"name": t.name, "description": t.description or "", "input_schema": t.input_schema}
                for t in served
            ],
            first=marked(FIRST),
            protocol=frozenset(t.name for t in listed if (t.meta or {}).get(PROTOCOL)),
            review=marked(REVIEW),
            proofs=marked(PROOFS),
        )

    async def call(self, name: str, arguments: dict[str, Any]) -> Outcome:
        """A plain call (a server that does not lead the turn): the outcome the model reads,
        whether it changed something (the server says so, or the tool is marked as writing), and
        its blocks to show."""
        try:
            result = await self._client.call_tool(name, arguments)
        except MCPError as exc:
            return Outcome({"ok": False, "error": f"{self._name} : {exc}"})
        if result.is_error:
            return Outcome({"ok": False, "error": _text(result) or f"erreur de {self._name}"})
        meta = result.meta or {}
        return Outcome(
            dict(result.structured_content or {"ok": True, "text": _text(result)}),
            changed=bool(meta.get(CHANGED)) or name in self._writes,
            display=list(meta.get(DISPLAY) or []),
            notify=list(meta.get(NOTIFY) or []),
        )

    async def start(
        self, text: str, conversation_id: str, user_id: str | None, key: str | None, tools: Tools
    ) -> ServerTurn | Reply:
        """The turn of the message, or the server's reply at once: a button it applied, or the
        reply it already gave for ``key``."""
        arguments: dict[str, Any] = {"text": text, "conversation_id": conversation_id}
        if user_id is not None:  # else the server's own default user
            arguments["user_id"] = user_id
        if key is not None:
            arguments["idempotency_key"] = key
        return await self._open("start_turn", arguments, tools)

    async def inbox(self) -> list[dict[str, Any]]:
        """The server's questions not yet handed over (``inbox``)."""
        result = await self._client.call_tool("inbox", {})
        if result.is_error:
            raise _refused(self._name, _text(result))
        items = (result.structured_content or {}).get("items") or []
        return [dict(item) for item in items if isinstance(item, dict)]

    async def review(self, item: dict[str, Any], tools: Tools) -> ServerTurn | Reply:
        """The review turn of ``item``, without a person, or the server's reply at once (the
        question is no longer open, for example)."""
        return await self._open("start_review", {"item": item}, tools)

    async def _open(self, name: str, arguments: dict[str, Any], tools: Tools) -> ServerTurn | Reply:
        result = await self._client.call_tool(name, arguments)
        if result.is_error:
            raise _refused(self._name, _text(result))
        more = result.meta or {}
        if REPLY in more:
            return dict(more[REPLY])
        prompt = str((result.structured_content or {}).get("prompt", ""))
        served = frozenset(tool["name"] for tool in tools.tools)
        return ServerTurn(self._name, self._client, prompt, more[TURN], served)


class PlainServer(Protocol):
    """What runs the plain tools of a server that does not lead the turn."""

    name: str

    async def call(self, name: str, arguments: dict[str, Any]) -> Outcome: ...


class OneCallServer:
    """A plain server connected for each call alone (a review's). A connection that drops or
    times out cancels everything run inside it: here only the call, which the model reads as
    an error, never the review."""

    def __init__(
        self, name: str, connection: Callable[[], AbstractAsyncContextManager[ServerSession]]
    ) -> None:
        self.name, self._connection = name, connection

    async def call(self, name: str, arguments: dict[str, Any]) -> Outcome:
        try:
            async with self._connection() as session:
                return await session.call(name, arguments)
        except ServerUnavailableError as exc:
            return Outcome({"ok": False, "error": str(exc)})


def _refused(name: str, detail: str) -> RuntimeError:
    if CONFLICT in detail:
        return KeyReusedError(detail)
    return ServerUnavailableError(detail or f"erreur de {name}")


@asynccontextmanager
async def connect(name: str, url: str, token: str, timeout: float) -> AsyncIterator[ServerSession]:
    """A session with the MCP server ``name`` at ``url`` (its MCP endpoint), with its token."""
    http = httpx2.AsyncClient(headers={"Authorization": f"Bearer {token}"}, timeout=timeout)
    try:
        async with Client(streamable_http_client(url, http_client=http)) as client:
            yield ServerSession(name, client)
    except BaseExceptionGroup as group:  # the client's task group wraps what the body raised
        raise _single(name, group) from None
    except (httpx2.HTTPError, OSError) as exc:
        raise ServerUnavailableError(f"{name} injoignable ({type(exc).__name__})") from exc


def _single(name: str, error: BaseException) -> BaseException:
    """The one error inside nested groups (``error`` itself when there are several)."""
    while isinstance(error, BaseExceptionGroup) and len(error.exceptions) == 1:
        error = error.exceptions[0]
    if isinstance(error, httpx2.HTTPError | OSError | MCPError):
        return ServerUnavailableError(f"{name} injoignable ({type(error).__name__})")
    return error


class Message:
    """The turn of one message over the servers of Lia (``loop.TurnPort``): the leading server's
    turn when there is one, and the plain tools of the others."""

    def __init__(
        self,
        text: str,
        lead: ServerTurn | None,
        plain: Mapping[str, PlainServer],
        proofs: frozenset[str] = frozenset(),
        *,
        review: bool = False,
        language: str = DEFAULT,
    ) -> None:
        self._text, self._lead, self._plain, self._proofs = text, lead, plain, proofs
        self._review = review
        """No person in the turn: only the leading server notifies."""
        self._language = language
        """Of the person (``texts.language``)."""
        self._read: list[Read] = []
        """The results a proof may quote."""
        self.changed = False
        """A plain call changed something (the leading server's changes wait for its reply)."""
        self._display: list[dict[str, Any]] = []
        self._notify: list[dict[str, Any]] = []
        self.servers: list[str] = [lead.name] if lead is not None else []
        """The servers of the turn: the leading one, then those called."""

    def prompt(self) -> str:
        return self._lead.prompt() if self._lead is not None else self._text

    def ended(self) -> bool:
        return self._lead is not None and self._lead.ended()

    async def act(self, call: ToolCall, calls: int, answer: int) -> dict[str, Any]:
        if call.name in self._proofs:
            if refused := unproven(call.arguments, self._read):
                return {"ok": False, "error": refused}  # never sent to the server
            return await self._act(call, calls, answer)  # its result repeats the answer: no proof
        outcome = await self._act(call, calls, answer)
        if outcome.get("ok") is not False and not self.ended():
            self._read.append(Read(texts(outcome), texts(call.arguments)))
        return outcome

    async def _act(self, call: ToolCall, calls: int, answer: int) -> dict[str, Any]:
        session = self._plain.get(call.name)
        if session is not None:
            if session.name not in self.servers:
                self.servers.append(session.name)
            plain = await session.call(call.name, call.arguments)
            self.changed |= plain.changed
            self._display += [{**block, "server": session.name} for block in plain.display]
            if not self._review:  # a review's only notification is the leading server's
                self._notify += plain.notify
            return plain.result
        if self._lead is not None:
            outcome = await self._lead.act(call, calls, answer)
            return self.shown(outcome) if self.ended() else outcome  # the turn's reply
        return {"ok": False, "error": f"opération inconnue : {call.name}"}

    async def finish(self, text: str, said: list[str]) -> Reply:
        if self._lead is not None:
            return self.shown(await self._lead.finish(text, said))
        reply = {"reply": text, "used_llm": True, "changed": self.changed, "status": "completed"}
        return self.shown(reply)

    async def abort(self, reason: str) -> Reply:
        if self._lead is not None:
            return self.shown(await self._lead.abort(reason))
        return self.shown(
            {
                "reply": say(self._language, "not_finished", reason=reason),
                "used_llm": True,
                "changed": self.changed,
                "status": "interrupted",
            }
        )

    def shown(self, reply: Reply) -> Reply:
        """The reply with the servers and blocks of the turn; ``changed`` also when a plain
        call changed something (the leading server knows only its own changes)."""
        changed = bool(reply.get("changed")) or self.changed
        return shown({**reply, "changed": changed}, self.servers, self._display, self._notify)


def texts(value: Any) -> list[str]:
    """The texts of a result, at any depth (not its keys)."""
    if isinstance(value, str):
        return [value]
    if isinstance(value, dict):
        return [text for item in value.values() for text in texts(item)]
    if isinstance(value, list | tuple):
        return [text for item in value for text in texts(item)]
    return []


MEANINGFUL = 3
"""Letters or digits. Anything shorter (an id, a letter, a quote mark) is found by chance in any
text: neither a proof nor the model's words given back."""


def plain(text: str) -> str:
    """The text as compared: a tool may repeat an argument in another case or spacing."""
    return " ".join(unicodedata.normalize("NFKC", text).casefold().split())


@dataclass(frozen=True, slots=True)
class Read:
    """A successful result of the turn: its texts, and those the model sent to get it."""

    texts: list[str]
    sent: list[str]

    def proves(self, proof: str) -> bool:
        """The proof is in a text of the result that owes nothing to the model: a tool may repeat
        its arguments (« X » : unknown place), so a text holding something the model sent proves
        nothing, and neither does a part of what it sent."""
        sent = [plain(text) for text in self.sent]
        if sum(map(str.isalnum, proof)) < MEANINGFUL or any(plain(proof) in text for text in sent):
            return False
        own = [text for text in sent if len(text) >= MEANINGFUL]
        return any(
            proof in text and not any(words in plain(text) for words in own) for text in self.texts
        )


def unproven(arguments: dict[str, Any], read: list[Read]) -> str | None:
    """Why the call's ``proofs`` are refused, or None: at least one, each an extract, word for
    word, of a result the model read in this turn (never an error, which may echo the model)."""
    proofs = arguments.get("proofs") or []
    if not isinstance(proofs, list) or not all(isinstance(proof, str) for proof in proofs):
        return "proofs : une liste d'extraits mot pour mot des résultats d'outils de ce tour"
    if not proofs:
        return "aucune preuve : cite un extrait exact d'un résultat d'outil, ou réponds sans avis."
    for proof in proofs:
        if not any(result.proves(proof) for result in read):
            return (
                f"preuve introuvable mot pour mot dans les résultats d'outils de ce tour : "
                f"« {proof} ». Recopie un extrait exact d'un texte (ni nombre, ni nom de champ, "
                "ni tes propres arguments : relis sans ce filtre), ou réponds sans avis."
            )
    return None


def shown(
    reply: Reply,
    servers: list[str],
    more: Sequence[dict[str, Any]] = (),
    notify: Sequence[dict[str, Any]] = (),
) -> Reply:
    """The reply with the servers of the turn and every block to show, each with its server:
    the reply's own first (written by the leading server, ``servers[0]``), then ``more``; and
    the notifications of the turn, the reply's own first, then ``notify``."""
    own = [{**block, "server": servers[0]} for block in reply.get("display", [])]
    display = own + list(more)
    notes = list(reply.get("notify", [])) + list(notify)
    return {
        **reply,
        "servers": servers,
        **({"display": display} if display else {}),
        **({"notify": notes} if notes else {}),
    }


def identity(name: str) -> str:
    """Who the model is by default (``LIA_SYSTEM_PROMPT`` replaces it): the assistant, whatever
    the services (each describes itself, not the assistant)."""
    return f"Tu es {name}, l'assistant de la maison. Ne te présente pas à chaque réponse."


SERVICES = (
    "Tu aides la personne avec les services ci-dessous, par leurs outils ; leurs consignes "
    "s'appliquent à ces services. Réponds dans la langue du message de la personne, même si ces "
    "consignes et les données des services sont dans une autre langue. "
    "Une question en attente donnée entre crochets avec le message "
    "est déjà posée à la personne par le service : n'en parle que si le message y répond ou "
    "porte dessus. Entre minuit et le matin, « demain » peut désigner le jour qui commence ou "
    "le suivant : si le reste du message ne tranche pas, demande d'abord en une phrase courte "
    "duquel la personne parle, sans deviner (l'heure se lit avec les outils des services). Le "
    "reste de la journée, « demain » garde son sens habituel."
)
"""How Lia works with its services, whoever the assistant is. Services in French made the model
answer an English question in French: the message's language is said. A service asks its own
question, once: the model would ask it again at each message. Soon after midnight, a person who
has not slept yet often means the coming morning by « demain »: the model asks rather than
guesses."""


def merge(tools: dict[str, Tools], unreachable: list[str], who: str) -> Tools:
    """What the model receives: who the assistant is (``identity``) and how it works with the
    services, then from all the servers their instructions (one server: as it is), their tools
    (a name already served by an earlier server is left out), and the servers that could not be
    reached for this message."""
    parts = [f"{who}\n\n{SERVICES}"] + (
        [t.instructions for t in tools.values()]
        if len(tools) == 1
        else [f"## {name}\n{t.instructions}" for name, t in tools.items()]
    )
    if unreachable:
        parts.append(
            "Services injoignables pour ce message : "
            + ", ".join(unreachable)
            + ". Dis-le si la demande en dépend."
        )
    seen: set[str] = set()
    first: set[str] = set()
    proofs: set[str] = set()
    merged: list[dict[str, Any]] = []
    for name, server_tools in tools.items():
        for tool in server_tools.tools:
            if tool["name"] in seen:
                logger.warning(
                    "tool %s of server %s left out: name already served", tool["name"], name
                )
                continue
            seen.add(tool["name"])
            merged.append(tool)
            if tool["name"] in server_tools.first:
                first.add(tool["name"])
            if tool["name"] in server_tools.proofs:
                proofs.add(tool["name"])
    return Tools(
        instructions="\n\n".join(p for p in parts if p),
        tools=merged,
        first=frozenset(first),
        proofs=frozenset(proofs),
    )
