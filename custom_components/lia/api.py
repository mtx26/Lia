"""Thin asynchronous client for Lia's HTTP API (the conversation and the Claude model)."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any, cast
from urllib.parse import urlencode
from uuid import uuid4

import aiohttp
from homeassistant.exceptions import HomeAssistantError
from yarl import URL

from .const import (
    BUDGET_SECONDS,
    CONVERSATION_MARGIN_SECONDS,
    DEFAULT_TIMEOUT_SECONDS,
    INBOX_MARGIN_SECONDS,
    LLM_PROBE_SECONDS,
)


class LiaError(HomeAssistantError):
    """Base error raised by the Lia API client."""


class LiaConnectionError(LiaError):
    """Lia could not be reached or answered with a server error."""


class LiaAuthError(LiaError):
    """The token was rejected (HTTP 401/403)."""


class LiaApiError(LiaError):
    """Any other unexpected client-side error answered by Lia."""

    def __init__(self, status: int, message: str) -> None:
        """Store the HTTP status alongside the message."""
        super().__init__(f"HTTP {status}: {message}")
        self.status = status


def normalize_url(url: str) -> str:
    """Return a canonical base URL (lower-case scheme/host, no trailing slash)."""
    parsed = URL(url.strip())
    if not parsed.scheme or not parsed.host or parsed.scheme not in ("http", "https"):
        raise ValueError("invalid url")
    path = parsed.path.rstrip("/")
    port = f":{parsed.explicit_port}" if parsed.explicit_port is not None else ""
    return f"{parsed.scheme.lower()}://{parsed.host.lower()}{port}{path}"


class LiaApiClient:
    """Client for Lia. All /v1 routes use a bearer token."""

    def __init__(self, session: aiohttp.ClientSession, base_url: str, token: str) -> None:
        """Initialize the client with an existing aiohttp session."""
        self._session = session
        self._base_url = normalize_url(base_url)
        self._token = token
        self.budget_seconds: float = BUDGET_SECONDS
        """Lia's budget of a message, read with the model: how long to wait for Lia."""
        self.on_token_refused: Callable[[], None] | None = None
        """Called on every refusal, whoever asked (a message, the questions, the card)."""

    async def llm(self) -> dict[str, Any]:
        """GET /v1/llm: LLM enabled, model in use, default and selectable models, budget."""
        return self._read(await self._request("GET", "/v1/llm"))

    async def set_llm_model(self, model: str | None) -> dict[str, Any]:
        """PUT /v1/llm: Lia probes the model before saving it (422 if inaccessible)."""
        put = await self._request(
            "PUT", "/v1/llm", json={"model": model}, seconds=LLM_PROBE_SECONDS
        )
        return self._read(put)

    def _read(self, state: Any) -> dict[str, Any]:
        budget = state.get("budget_seconds") if isinstance(state, dict) else None
        if isinstance(budget, int | float) and budget > 0:
            self.budget_seconds = budget
        return cast(dict[str, Any], state)

    async def conversations(self, user_id: str) -> list[dict[str, Any]]:
        """GET /v1/conversations: the person's conversations, the last one used first."""
        path = f"/v1/conversations?{urlencode({'user_id': user_id})}"
        return cast(list[dict[str, Any]], (await self._request("GET", path))["conversations"])

    async def history(self, user_id: str, conversation_id: str | None) -> dict[str, Any]:
        """GET /v1/history: every message of the conversation (the person's last one without
        ``conversation_id``), oldest first, with the conversation's id."""
        query = {"user_id": user_id} | (
            {"conversation_id": conversation_id} if conversation_id else {}
        )
        return cast(dict[str, Any], await self._request("GET", f"/v1/history?{urlencode(query)}"))

    async def conversation(
        self,
        text: str,
        conversation_id: str | None,
        *,
        user_id: str | None = None,
        language: str | None = None,
    ) -> dict[str, Any]:
        """POST /v1/conversation: natural-language request, real outcome in ``reply``; what Lia
        says itself in ``language``. Sent again once with the same key when the connection drops
        (the server keeps the reply)."""
        payload: dict[str, Any] = {"text": text}
        if conversation_id:
            payload["conversation_id"] = conversation_id[:100]
        if user_id:
            payload["user_id"] = user_id
        if language:
            payload["language"] = language
        key = uuid4().hex
        for last_attempt in (False, True):
            try:
                return cast(
                    dict[str, Any],
                    await self._request(
                        "POST",
                        "/v1/conversation",
                        json=payload,
                        seconds=self.budget_seconds + CONVERSATION_MARGIN_SECONDS,
                        idempotency_key=key,
                    ),
                )
            except LiaConnectionError as err:
                if last_attempt or not isinstance(err.__cause__, aiohttp.ServerDisconnectedError):
                    raise
        raise AssertionError("conversation retry did not complete")

    async def inbox(self) -> Any:
        """POST /v1/inbox: Lia reviews the servers' questions and returns the notifications to
        send. Never retried: once Lia answers, it has handed the questions over."""
        # The last review starts before the budget is spent and has its own.
        seconds = 2 * self.budget_seconds + INBOX_MARGIN_SECONDS
        result = await self._request("POST", "/v1/inbox", seconds=seconds)
        return result.get("notify") if isinstance(result, dict) else None

    async def _request(
        self,
        method: str,
        path: str,
        *,
        json: Any = None,
        seconds: float = DEFAULT_TIMEOUT_SECONDS,
        idempotency_key: str | None = None,
    ) -> Any:
        headers = {"Accept": "application/json", "Authorization": f"Bearer {self._token}"}
        if idempotency_key is not None:
            headers["Idempotency-Key"] = idempotency_key
        try:
            async with self._session.request(
                method,
                f"{self._base_url}{path}",
                json=json,
                headers=headers,
                timeout=aiohttp.ClientTimeout(total=seconds),
            ) as resp:
                if resp.status in (401, 403):
                    if self.on_token_refused is not None:
                        self.on_token_refused()
                    raise LiaAuthError("authentication rejected")
                if resp.status >= 500:
                    raise LiaConnectionError(f"server error {resp.status}")
                if resp.status >= 400:
                    raise LiaApiError(resp.status, await _detail(resp))
                return await resp.json(content_type=None)
        except TimeoutError as err:
            raise LiaConnectionError("timeout") from err
        except aiohttp.ClientError as err:
            raise LiaConnectionError(str(err) or type(err).__name__) from err
        except ValueError as err:
            raise LiaConnectionError(f"invalid JSON from Lia: {err}") from err


async def _detail(resp: aiohttp.ClientResponse) -> str:
    """Extract a short error detail from a FastAPI-style error body."""
    try:
        data = await resp.json(content_type=None)
    except (aiohttp.ClientError, ValueError):
        return getattr(resp, "reason", None) or "error"
    if isinstance(data, dict) and "detail" in data:
        return str(data["detail"])[:300]
    return getattr(resp, "reason", None) or "error"
