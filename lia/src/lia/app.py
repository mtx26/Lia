"""Lia's API for Home Assistant (bearer token ``lia_ha_token``).

- ``POST /v1/conversation``: one message (text or voice through Assist). The MCP server that
  leads the turn runs it and keeps its rules; Lia holds the conversation with Claude (the
  person's conversations, model). An ``Idempotency-Key`` is relayed to the server, which keeps
  the reply with its effects: same key, same reply; another message, 409. When Claude is
  unavailable the reply says so and nothing was changed, unless a plain call did (then the reply
  says so too, with its servers and notifications); when the server is unreachable, 503. Lia
  answers before Home Assistant gives up (the budget and its margin): a call still running then
  is no longer awaited, and the person is told to check. What Lia says itself is in the
  message's ``language`` (``texts``).
  The reply is the server's, with ``servers``: the servers of the turn (Home Assistant tells
  their integrations).
- ``GET`` / ``PUT /v1/llm``: the Claude model in use and the models the API key may use
  (listed at most once an hour); a choice is probed with a minimal request first. Also the
  budget of a message, from which Home Assistant sets how long it waits.
- ``GET /v1/conversations?user_id=``: the person's conversations, the last one used first (Lia's
  card lists them); ``GET /v1/history?user_id=&conversation_id=``: every message of one (the
  person's last one without ``conversation_id``), the card shows them when it opens it.
- ``POST /v1/inbox``: the servers' questions (``inbox``), each reviewed in a turn without a
  person (``start_review``), one at a time, with the loop and budget of a message. The reply is
  ``{"notify": [...]}``: what the servers ask to send, at most one notification per question. A
  server without ``inbox`` (Tempo before 0.24) gives none. Nothing of a review is kept here.

A person has several conversations, like a chatbot (the user's request of 08/12). Lia's card
names each (``lia-`` and hexadecimal); a message without one (Assist's dialog, voice) continues
the person's last conversation. The conversation is the thread at the server too: a request
waiting for an answer is answered in the conversation where it was asked (the user's choice of
08/12).
"""

import asyncio
import hmac
import logging
import time
from collections import defaultdict
from collections.abc import Callable, Mapping
from contextlib import AbstractAsyncContextManager, AsyncExitStack
from functools import partial
from typing import Annotated, Any

import httpx2
from fastapi import Depends, FastAPI, Header, HTTPException, Query, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from mcp import MCPError
from pydantic import BaseModel, ConfigDict, Field

from lia import __version__
from lia.claude import ClaudeChat, build_client, list_models, probe
from lia.config import Settings
from lia.loop import (
    HA_MARGIN_SECONDS,
    REPLY_SECONDS,
    ChatModel,
    LLMUnavailableError,
    Reply,
    ToolLoopAssistant,
)
from lia.server import (
    KeyReusedError,
    Message,
    OneCallServer,
    PlainServer,
    ServerSession,
    ServerTurn,
    ServerUnavailableError,
    Tools,
    connect,
    identity,
    merge,
    shown,
)
from lia.store import Store, new_conversation, user_scope
from lia.texts import DEFAULT, language, say

logger = logging.getLogger(__name__)
LIST_TTL_SECONDS = 3600
PROBE_SECONDS = 20.0
NAME_LENGTH = 100
"""Longest conversation and user identifiers."""
LANGUAGE_LENGTH = 35
"""Longest language tag (BCP 47's)."""

Connect = Callable[[str, str, str, float], AbstractAsyncContextManager[ServerSession]]


class ConversationIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: str = Field(min_length=1)
    # The conversation (Lia's card); without one, the person's last conversation.
    conversation_id: str | None = Field(default=None, min_length=1, max_length=NAME_LENGTH)
    # The Home Assistant user; without one, the server's default user.
    user_id: str | None = Field(default=None, min_length=1, max_length=NAME_LENGTH)
    # Assist's language (``fr``, ``en-US``): the one of what Lia says itself (``texts``).
    language: str | None = Field(default=None, min_length=1, max_length=LANGUAGE_LENGTH)


class ModelChoice(BaseModel):
    model_config = ConfigDict(extra="forbid")
    model: str | None = Field(pattern=r"^[a-z0-9][a-z0-9.-]{2,60}$")


def plain_tools[S: PlainServer](
    servers: Mapping[str, tuple[S, Tools]], leads: list[str]
) -> dict[str, S]:
    """Who runs each tool of the servers that do not lead: as ``merge``, the first that serves
    it."""
    owner: dict[str, tuple[str, S]] = {}
    for name, (server, tools) in servers.items():
        for tool in tools.tools:
            owner.setdefault(tool["name"], (name, server))
    return {tool: server for tool, (name, server) in owner.items() if name not in leads}


def _answer(reply: Reply) -> tuple[str, list[Any] | None]:
    """What the history keeps of a reply: its text and its blocks."""
    return str(reply["reply"]), reply.get("display")


def unavailable(reason: str, lang: str, *, changed: bool = False) -> Reply:
    """Claude could not answer, the user is told so in ``lang``: nothing was changed, unless a
    plain call did before (the leading server keeps nothing of an unfinished turn)."""
    done = say(lang, "partly_done" if changed else "nothing_changed")
    return {
        "reply": say(lang, "unavailable", reason=reason, done=done),
        "used_llm": False,
        "operations": [],
        "changed": changed,
        "status": "interrupted",
        "error": "llm_unavailable",
    }


def late(lang: str) -> Reply:
    """Home Assistant is about to give up while a call may still run: its server may still apply
    it, so the person is told to check (the leading server keeps nothing of an unfinished
    turn)."""
    return {
        "reply": say(lang, "too_late"),
        "used_llm": False,
        "operations": [],
        "changed": False,
        "status": "interrupted",
        "error": "out_of_time",
    }


def create_app(
    settings: Settings,
    *,
    claude: Any | None = None,
    server: Connect = connect,
    chat: Callable[[Any, Tools, str, str], ChatModel] | None = None,
) -> FastAPI:
    """Lia's app; ``claude`` (a client of its API) defaults to the one of ``settings``, ``chat``
    builds the model of a message (client, the server's tools, model name, the person's
    language), Claude's by default."""
    app = FastAPI(title="Lia", version=__version__, docs_url=None, redoc_url=None, openapi_url=None)
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    store = Store(
        settings.data_dir / "lia.sqlite3",
        history_messages=settings.history_messages,
        retention_days=settings.retention_days,
    )
    if chat is None:
        chat = partial(ClaudeChat, effort=settings.llm_effort, max_tokens=settings.llm_max_tokens)
    who = settings.system_prompt or identity(settings.assistant_name)
    budget = settings.conversation_budget_seconds
    client = claude if claude is not None else build_client(settings)
    locks: defaultdict[str, asyncio.Lock] = defaultdict(asyncio.Lock)
    reviewing = asyncio.Lock()  # one review at a time: a question is handed over once
    listed: list[tuple[float, list[str]]] = []
    bearer = HTTPBearer(auto_error=False)
    expected = settings.ha_token.get_secret_value().encode()

    def require_token(
        credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
    ) -> None:
        given = b"" if credentials is None else credentials.credentials.encode("latin-1", "replace")
        if not given or not hmac.compare_digest(given, expected):
            raise HTTPException(
                status.HTTP_401_UNAUTHORIZED,
                "invalid or missing token",
                headers={"WWW-Authenticate": "Bearer"},
            )

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.post("/v1/conversation", dependencies=[Depends(require_token)])
    async def conversation(
        body: ConversationIn, idempotency_key: Annotated[str | None, Header()] = None
    ) -> Reply:
        # Home Assistant waits from now: the budget covers the whole message.
        deadline = time.monotonic() + budget
        scope = user_scope(body.user_id)
        lang = language(body.language)
        async with locks[scope]:  # one message at a time per person
            thread = body.conversation_id or store.latest(scope) or new_conversation()
            try:
                reply = await _turn(body, idempotency_key or None, scope, thread, lang, deadline)
            except LLMUnavailableError as exc:
                logger.warning("assistant unavailable: %s", exc)
                return unavailable(str(exc), lang)
            except KeyReusedError as exc:
                raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
            except ServerUnavailableError as exc:
                logger.warning("server unavailable: %s", exc)
                raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(exc)) from exc
        return reply

    def _connection(name: str) -> AbstractAsyncContextManager[ServerSession]:
        token = settings.server_tokens[name].get_secret_value()
        return server(name, str(settings.servers[name]), token, settings.call_timeout_seconds)

    async def _connected(
        stack: AsyncExitStack, deadline: float
    ) -> tuple[dict[str, tuple[ServerSession, Tools]], list[str]]:
        """The servers reached, with their tools, in order, before ``deadline``; and those out
        of reach."""
        sessions: dict[str, tuple[ServerSession, Tools]] = {}
        unreachable: list[str] = []
        for name in settings.servers:
            try:
                # Listing changes nothing: a server still silent at the deadline is left out.
                async with asyncio.timeout_at(deadline):
                    session = await stack.enter_async_context(_connection(name))
                    sessions[name] = (session, await session.tools())
            except (ServerUnavailableError, MCPError, TimeoutError) as exc:  # tools not listed
                logger.warning("server %s unavailable: %s", name, exc)
                unreachable.append(name)
        if not sessions:
            raise ServerUnavailableError(", ".join(unreachable) + " injoignable")
        return sessions, unreachable

    async def _turn(
        body: ConversationIn, key: str | None, scope: str, thread: str, lang: str, deadline: float
    ) -> Reply:
        """The reply, always before Home Assistant gives up (the budget and its margin)."""
        message: list[Message] = []  # the turn once it exists: its servers, blocks, changes
        limit = asyncio.timeout_at(deadline + HA_MARGIN_SECONDS - REPLY_SECONDS)
        try:
            async with limit:
                return await _work(body, key, scope, thread, lang, deadline, message)
        except TimeoutError:
            if not limit.expired():
                raise
        logger.warning("out of time: Home Assistant is about to give up")
        return message[0].shown(late(lang)) if message else late(lang)

    async def _work(
        body: ConversationIn,
        key: str | None,
        scope: str,
        thread: str,
        lang: str,
        deadline: float,
        message: list[Message],
    ) -> Reply:
        async with AsyncExitStack() as stack:
            sessions, unreachable = await _connected(stack, deadline)
            for name in unreachable:
                if thread.startswith(f"lia-{name}-"):  # its question: only it can apply the answer
                    raise ServerUnavailableError(f"{name} injoignable")
            leads = [name for name, (_, tools) in sessions.items() if tools.leads]
            for name in leads[1:]:  # its tools need its own turn
                logger.warning("server %s left out: %s already leads the turn", name, leads[0])
                del sessions[name]
            sessions = {name: (session, own.talking()) for name, (session, own) in sessions.items()}
            tools = merge({name: tools for name, (_, tools) in sessions.items()}, unreachable, who)
            lead: ServerTurn | None = None
            if leads:
                session, lead_tools = sessions[leads[0]]
                started = await session.start(body.text, thread, body.user_id, key, lead_tools)
                if isinstance(started, dict):  # a button applied, or the same message again
                    reply = shown(started, [leads[0]])
                    store.remember(scope, thread, body.text, *_answer(reply), once=True)
                    return reply
                lead = started
            if client is None:
                raise LLMUnavailableError(say(lang, "no_key"))
            turn = Message(body.text, lead, plain_tools(sessions, leads), language=lang)
            message.append(turn)
            model = chat(client, tools, store.model() or settings.llm_model, lang)
            history = store.history(scope, thread)
            try:
                left = deadline - time.monotonic()  # of the message's budget
                loop = ToolLoopAssistant(
                    model, first=tools.first, budget_seconds=left, language=lang
                )
                reply = await loop.reply(turn, history)
            except LLMUnavailableError as exc:
                if not turn.changed:
                    raise
                logger.warning("assistant unavailable after a change: %s", exc)
                return turn.shown(unavailable(str(exc), lang, changed=True))
        store.remember(scope, thread, body.text, *_answer(reply))
        return reply

    @app.post("/v1/inbox", dependencies=[Depends(require_token)])
    async def inbox() -> dict[str, list[dict[str, Any]]]:
        async with reviewing:
            try:
                return {"notify": await _inbox()}
            except ServerUnavailableError as exc:
                logger.warning("inbox: %s", exc)
                raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(exc)) from exc

    async def _inbox() -> list[dict[str, Any]]:
        """Each server is read, then each review run, in a connection of its own: a connection
        that fails cancels what runs inside it, and the notifications of the questions already
        handed over must not be lost with it (the servers never serve these again)."""
        # No new review after the budget of a message: the notifications reach Home Assistant
        # only with the response, so it must end before Home Assistant gives up. The other
        # questions stay in the inbox, for the next call.
        deadline = time.monotonic() + budget
        listed: dict[str, Tools] = {}
        unreachable: list[str] = []
        waiting: list[tuple[str, dict[str, Any]]] = []
        for name in settings.servers:
            try:
                async with _connection(name) as session:
                    tools = await session.tools()
                    # None to hand over without these tools (Tempo before 0.24).
                    asks = tools.leads and tools.serves("inbox") and tools.serves("start_review")
                    items = await session.inbox() if asks else []
            except (ServerUnavailableError, MCPError) as exc:
                logger.warning("server %s unavailable: %s", name, exc)
                unreachable.append(name)
                continue
            listed[name] = tools
            waiting += [(name, item) for item in items]
        if not listed:
            raise ServerUnavailableError(", ".join(unreachable) + " injoignable")
        notes: list[dict[str, Any]] = []
        for reviewed, (name, item) in enumerate(waiting):
            if reviewed and time.monotonic() > deadline:
                logger.info("inbox: out of time, the other questions wait")
                break
            notes += await _review(name, item, listed, unreachable)
        return notes

    async def _review(
        lead: str, item: dict[str, Any], listed: dict[str, Tools], unreachable: list[str]
    ) -> list[dict[str, Any]]:
        """The notification ``lead`` asks to send for ``item`` after its review, if any. When
        the server fails, nothing: the question stays in its inbox (never sent twice)."""
        # Read-only: the leading server's marked tools, a fixed list of the others' (another
        # leading server's tools need its own turn).
        given = {
            name: tools.reviewing(lead=name == lead, allowed=settings.review_tools)
            for name, tools in listed.items()
            if name == lead or not tools.leads
        }
        tools = merge(given, unreachable, who)
        others = {
            name: (OneCallServer(name, partial(_connection, name)), own)
            for name, own in given.items()
        }
        try:
            async with _connection(lead) as session:
                started = await session.review(item, given[lead])
                if isinstance(started, dict):  # answered at once (no longer open)
                    reply = started
                else:
                    plain = plain_tools(others, [lead])
                    turn = Message("", started, plain, tools.proofs, review=True)
                    reply = await _reviewed(turn, tools)
        except Exception as exc:  # whatever it is: the notifications before it must go out
            logger.warning("review of %s item %s failed: %r", lead, item.get("id"), exc)
            return []
        notes = [note for note in reply.get("notify") or [] if isinstance(note, dict)]
        if len(notes) > 1:  # one question, one notification
            logger.warning(
                "review of %s item %s: %d notifications, the first sent",
                lead,
                item.get("id"),
                len(notes),
            )
        logger.info(
            "review of %s item %s: %s",
            lead,
            item.get("id"),
            "notified" if notes else "closed quietly",
        )
        return notes[:1]

    async def _reviewed(turn: Message, tools: Tools) -> Reply:
        """The review's reply; when the model cannot finish (Claude unavailable, out of time,
        an error), the turn is interrupted: the server sends its question as it is."""
        # No person, so no language: the reasons in Lia's default one (nobody hears them).
        if client is None:
            return await turn.abort(say(DEFAULT, "no_key"))
        model = chat(client, tools, store.model() or settings.llm_model, DEFAULT)
        try:
            loop = ToolLoopAssistant(model, first=tools.first, budget_seconds=budget)
            return await loop.reply(turn, [])
        except LLMUnavailableError as exc:
            reason = str(exc)
        except (ServerUnavailableError, KeyReusedError, MCPError, httpx2.HTTPError, OSError):
            raise  # the server failed: an interruption could notify twice
        except Exception:
            logger.exception("review failed")
            reason = "erreur de l'assistant"
        return await turn.abort(reason)

    async def models() -> list[str]:
        if client is None:
            return []
        if listed and time.monotonic() - listed[0][0] < LIST_TTL_SECONDS:
            return listed[0][1]
        try:
            found = await list_models(client)
        except Exception as exc:  # listing is a convenience: never block the setting on it
            logger.warning("LLM model listing failed: %s", type(exc).__name__)
            return []
        listed[:] = [(time.monotonic(), found)]
        return found

    async def state() -> dict[str, Any]:
        default = settings.llm_model
        if client is None:
            return {
                "enabled": False,
                "model": None,
                "default": default,
                "models": [],
                "budget_seconds": budget,
            }
        current = store.model() or default
        return {
            "enabled": True,
            "budget_seconds": budget,
            "model": current,
            "default": default,
            "models": sorted({*await models(), current, default}),
        }

    @app.get("/v1/conversations", dependencies=[Depends(require_token)])
    def conversations(
        user_id: Annotated[str, Query(min_length=1, max_length=NAME_LENGTH)],
    ) -> dict[str, Any]:
        """The person's conversations, the last one used first (id, title, last message)."""
        return {"conversations": store.conversations(user_scope(user_id))}

    @app.get("/v1/history", dependencies=[Depends(require_token)])
    def history(
        user_id: Annotated[str, Query(min_length=1, max_length=NAME_LENGTH)],
        conversation_id: Annotated[str | None, Query(min_length=1, max_length=NAME_LENGTH)] = None,
    ) -> dict[str, Any]:
        """Every message of the conversation (the person's last one without
        ``conversation_id``; none yet: null), oldest first, a reply with its blocks: what Lia's
        card shows (the Assist dialog shows no earlier message)."""
        scope = user_scope(user_id)
        thread = conversation_id or store.latest(scope)
        messages = [] if thread is None else store.messages(scope, thread)
        return {"conversation_id": thread, "messages": messages}

    @app.get("/v1/llm", dependencies=[Depends(require_token)])
    async def llm_state() -> dict[str, Any]:
        return await state()

    @app.put("/v1/llm", dependencies=[Depends(require_token)])
    async def choose_model(body: ModelChoice) -> dict[str, Any]:
        if client is None:
            raise HTTPException(status.HTTP_409_CONFLICT, "aucun LLM configuré sur le serveur")
        name = body.model or settings.llm_model
        if name != settings.llm_model and name not in await models():
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_CONTENT, f"modèle inconnu de l'API Claude : {name}"
            )
        try:
            await probe(client, name, PROBE_SECONDS, settings.llm_effort)
        except Exception as exc:
            code = getattr(exc, "status_code", None)
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                f"modèle inaccessible avec cette clé ({code or type(exc).__name__}) : {name}",
            ) from exc
        store.choose_model(body.model)
        logger.info("llm model chosen: %s", name)
        return await state()

    return app
