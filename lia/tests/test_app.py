"""Lia's API without an MCP server or Claude: token, settings, Claude not configured."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, ClassVar

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from lia.app import create_app
from lia.config import Settings
from lia.server import ServerSession, Tools
from lia.store import Store, user_scope

HA = "H" * 32


class NoTurn:
    """A server's session: a turn that starts and is never driven."""

    started: ClassVar[list[tuple[Any, ...]]] = []

    async def tools(self) -> Tools:
        return Tools("", [], frozenset(), leads=True)

    async def start(self, *given: Any) -> object:
        self.started.append(given[:4])
        return object()


@asynccontextmanager
async def fake_server(
    name: str, url: str, token: str, timeout: float
) -> AsyncIterator[ServerSession]:
    yield NoTurn()  # type: ignore[misc]


def client(tmp_path: Path) -> TestClient:
    settings = Settings(
        ha_token=HA,
        servers={"planner": "http://planner/mcp"},
        server_tokens={"planner": "T" * 32},
        data_dir=tmp_path,
    )
    return TestClient(create_app(settings, server=fake_server))


def test_home_assistant_s_token_only(tmp_path: Path) -> None:
    lia = client(tmp_path)
    assert lia.get("/health").json() == {"status": "ok"}
    for headers in ({}, {"Authorization": "Bearer nope"}, {"Authorization": f"Basic {HA}"}):
        assert lia.get("/v1/llm", headers=headers).status_code == 401
        answer = lia.post("/v1/conversation", json={"text": "salut"}, headers=headers)
        assert answer.status_code == 401
        assert lia.get("/v1/history", headers=headers).status_code == 401
        assert lia.get("/v1/conversations", headers=headers).status_code == 401


def test_without_claude_the_user_is_told_and_nothing_changes(tmp_path: Path) -> None:
    lia = client(tmp_path)
    auth = {"Authorization": f"Bearer {HA}"}
    assert lia.get("/v1/llm", headers=auth).json() == {
        "enabled": False,
        "model": None,
        "default": "claude-opus-5-5",
        "models": [],
        "budget_seconds": 90.0,
    }
    assert lia.put("/v1/llm", json={"model": None}, headers=auth).status_code == 409
    reply = lia.post("/v1/conversation", json={"text": "salut"}, headers=auth).json()
    assert reply["error"] == "llm_unavailable" and not reply["changed"]
    assert "clé de l'API Claude absente" in reply["reply"]
    # A new conversation (none kept yet), its id the server's thread; or the one named.
    thread = NoTurn.started[-1][1]
    assert NoTurn.started[-1] == ("salut", thread, None, None) and thread.startswith("lia-")
    lia.post("/v1/conversation", json={"text": "x", "conversation_id": "lia-b"}, headers=auth)
    assert NoTurn.started[-1][1] == "lia-b"


@pytest.mark.parametrize(
    ("language", "told"),
    [
        (None, "Je ne peux pas traiter la demande pour l'instant : clé de l'API Claude absente. "),
        (
            "fr-FR",
            "Je ne peux pas traiter la demande pour l'instant : clé de l'API Claude absente.",
        ),
        ("en-US", "I can't handle the request right now: the Claude API key is missing. Nothing "),
        ("de", "I can't handle the request right now: the Claude API key is missing."),
    ],
)
def test_lia_s_own_words_in_assist_s_language(
    tmp_path: Path, language: str | None, told: str
) -> None:
    lia = client(tmp_path)
    auth = {"Authorization": f"Bearer {HA}"}
    body = {"text": "salut"} | ({"language": language} if language else {})
    assert lia.post("/v1/conversation", json=body, headers=auth).json()["reply"].startswith(told)


@pytest.mark.parametrize("language", ["", "x" * 36])
def test_a_language_tag_too_short_or_too_long(tmp_path: Path, language: str) -> None:
    auth = {"Authorization": f"Bearer {HA}"}
    body = {"text": "salut", "language": language}
    assert client(tmp_path).post("/v1/conversation", json=body, headers=auth).status_code == 422


def test_servers_each_with_its_token(tmp_path: Path) -> None:
    """At least one MCP server, each with its token."""
    with pytest.raises(ValidationError, match="at least one"):
        Settings(ha_token=HA, data_dir=tmp_path, servers={}, server_tokens={})
    with pytest.raises(ValidationError, match="secret lia_planner_token"):
        Settings(ha_token=HA, data_dir=tmp_path, servers={"planner": "http://planner/mcp"})


def test_no_server_named_ha(tmp_path: Path) -> None:
    """Its token would be read from lia_ha_token, Home Assistant's token to Lia: Lia would send
    it to that server, and a refused token bans the address at Home Assistant."""
    with pytest.raises(ValidationError, match="lia_ha_token"):
        Settings(
            ha_token=HA,
            data_dir=tmp_path,
            servers={"ha": "http://ha:8123/api/mcp/assist"},
            server_tokens={"ha": "T" * 32},
        )


def test_the_conversations_of_each_person_for_the_card(tmp_path: Path) -> None:
    lia = client(tmp_path)
    auth = {"Authorization": f"Bearer {HA}"}
    store = Store(tmp_path / "lia.sqlite3")
    block = {"element": "tempo-plan-preview"}
    store.remember(user_scope("u1"), "lia-a", "bonjour", "Bonjour !")
    store.remember(user_scope("u1"), "lia-b", "ajoute un footing", "Je confirme ?", [block])
    store.remember(user_scope("u2"), "lia-c", "salut", "Salut !")
    listed = lia.get("/v1/conversations", params={"user_id": "u1"}, headers=auth).json()
    assert [(c["id"], c["title"]) for c in listed["conversations"]] == [
        ("lia-b", "ajoute un footing"),
        ("lia-a", "bonjour"),
    ]
    last = {
        "conversation_id": "lia-b",
        "messages": [
            {"role": "user", "content": "ajoute un footing", "display": []},
            {"role": "assistant", "content": "Je confirme ?", "display": [block]},
        ],
    }
    assert lia.get("/v1/history", params={"user_id": "u1"}, headers=auth).json() == last
    one = {"user_id": "u1", "conversation_id": "lia-a"}
    assert [
        m["content"] for m in lia.get("/v1/history", params=one, headers=auth).json()["messages"]
    ] == ["bonjour", "Bonjour !"]
    theirs = {"user_id": "u1", "conversation_id": "lia-c"}  # another person's: nothing
    assert lia.get("/v1/history", params=theirs, headers=auth).json()["messages"] == []
    assert lia.get("/v1/history", params={"user_id": "u3"}, headers=auth).json() == {
        "conversation_id": None,
        "messages": [],
    }


def test_the_tools_of_a_review_are_named_by_commas(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def review_tools() -> frozenset[str]:
        servers = {"p": "http://p/mcp"}
        settings = Settings(ha_token=HA, servers=servers, server_tokens={"p": "T" * 32})
        return settings.review_tools

    assert review_tools() == frozenset()  # none by default: each home lists its own
    monkeypatch.setenv("LIA_REVIEW_TOOLS", "moodle_deadlines, moodle_grades,")
    assert review_tools() == {"moodle_deadlines", "moodle_grades"}
    monkeypatch.setenv("LIA_REVIEW_TOOLS", "")
    assert review_tools() == frozenset()


def test_the_settings_of_a_home_and_their_bounds(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def settings() -> Settings:
        servers = {"p": "http://p/mcp"}
        return Settings(ha_token=HA, servers=servers, server_tokens={"p": "T" * 32})

    default = settings()
    assert (default.assistant_name, default.system_prompt) == ("Lia", None)
    assert (default.history_messages, default.retention_days) == (40, 30)
    assert default.conversation_budget_seconds == 90.0
    assert (default.llm_effort, default.llm_max_tokens) == ("medium", 16_000)
    for name, low, refused in (
        ("LIA_HISTORY_MESSAGES", "0", "-1"),
        ("LIA_RETENTION_DAYS", "1", "0"),
        ("LIA_CONVERSATION_BUDGET_SECONDS", "5.1", "5"),
        ("LIA_LLM_MAX_TOKENS", "1", "0"),
        ("LIA_LLM_EFFORT", "max", "extreme"),
        ("LIA_ASSISTANT_NAME", "M", ""),
    ):
        monkeypatch.setenv(name, low)
        settings()
        monkeypatch.setenv(name, refused)
        with pytest.raises(ValidationError, match=name.removeprefix("LIA_").lower()):
            settings()
        monkeypatch.delenv(name)
