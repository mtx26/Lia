"""Lia's state in SQLite (one replica, a volume): the conversations of each person, like a
chatbot (several per person, each kept with its messages), and the Claude model chosen in Home
Assistant."""

import json
import secrets
import sqlite3
from collections.abc import Iterable, Iterator, Mapping
from contextlib import closing, contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

HISTORY_MESSAGES = 40
"""Default of ``LIA_HISTORY_MESSAGES``: the last messages of the conversation (each with its
answer) given back to the model, like a chatbot."""
RETENTION_DAYS = 30
"""Default of ``LIA_RETENTION_DAYS``: older messages are deleted; a conversation is gone with its
last message."""
TITLE_LENGTH = 60
"""A conversation is named after its first message, cut to this length."""

SERVICE_THREAD = "lia-*[^0-9a-f]*"
"""A thread named by a service: not only hexadecimal after ``lia-`` (``new_conversation``)."""

SCHEMA = """
CREATE TABLE IF NOT EXISTS message (
    scope TEXT NOT NULL,
    role TEXT NOT NULL,
    content TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS setting (key TEXT PRIMARY KEY, value TEXT NOT NULL);
"""
CONVERSATIONS = """
ALTER TABLE message ADD COLUMN conversation TEXT;
ALTER TABLE message ADD COLUMN display TEXT;
DROP INDEX IF EXISTS message_scope;
CREATE INDEX message_conversation ON message (scope, conversation, created_at);
"""
"""Several conversations per person (08/12): each message in one, a reply with the blocks the
services showed (``display``, JSON). The messages kept before become one conversation per
person (``Store._migrate``)."""


def user_scope(user_id: str | None) -> str:
    """The key of a person's conversations: one per Home Assistant user (``user:`` alone without
    a user: voice satellites, for example)."""
    return f"user:{user_id or ''}"


def new_conversation() -> str:
    """A new conversation's id, as Lia's card makes them (``lia-`` and hexadecimal: never an
    Assist window's id, a ULID)."""
    return f"lia-{secrets.token_hex(16)}"


class Store:
    def __init__(
        self,
        path: Path,
        *,
        history_messages: int = HISTORY_MESSAGES,
        retention_days: int = RETENTION_DAYS,
    ) -> None:
        self._path = path
        self._history = history_messages
        self._retention = timedelta(days=retention_days)
        with self._connect() as db:
            db.executescript(SCHEMA)
            self._migrate(db)
        self.purge(datetime.now(UTC))

    @staticmethod
    def _migrate(db: sqlite3.Connection) -> None:
        """The messages of each person without conversation (kept before conversations, or
        written by an earlier Lia after a rollback) become a conversation of their own."""
        if "conversation" not in {row[1] for row in db.execute("PRAGMA table_info(message)")}:
            db.executescript(CONVERSATIONS)
        # A model chosen when Lia used another provider: back to the default.
        db.execute("DELETE FROM setting WHERE key = 'llm_model' AND value NOT LIKE 'claude-%'")
        loose = "SELECT DISTINCT scope FROM message WHERE conversation IS NULL"
        for (scope,) in db.execute(loose).fetchall():
            db.execute(
                "UPDATE message SET conversation = ? WHERE scope = ? AND conversation IS NULL",
                (new_conversation(), scope),
            )

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        """A connection, committed at the end (rolled back on an error) and closed."""
        with closing(sqlite3.connect(self._path)) as db, db:
            yield db

    def conversations(self, scope: str) -> list[dict[str, str]]:
        """The person's conversations, the last one used first: id, title (its first message)
        and time of its last message."""
        with self._connect() as db:
            rows = db.execute(
                "SELECT conversation, MAX(created_at) AS at, ("
                "  SELECT content FROM message AS first WHERE first.scope = message.scope"
                "  AND first.conversation = message.conversation AND first.role = 'user'"
                "  ORDER BY first.created_at, first.rowid LIMIT 1"
                ") FROM message WHERE scope = ? GROUP BY conversation ORDER BY at DESC",
                (scope,),
            ).fetchall()
        return [
            {"id": conversation, "title": _title(first or ""), "updated_at": at}
            for conversation, at, first in rows
        ]

    def latest(self, scope: str) -> str | None:
        """The person's conversation used last (none yet: None): what a message without a
        conversation continues. Never a service's thread (``lia-tempo-<id>``, where a button
        answers a question): what the person says next is not about it."""
        with self._connect() as db:
            row = db.execute(
                "SELECT conversation FROM message WHERE scope = ? AND conversation NOT GLOB ? "
                "ORDER BY created_at DESC, rowid DESC LIMIT 1",
                (scope, SERVICE_THREAD),
            ).fetchone()
        return None if row is None else str(row[0])

    def messages(self, scope: str, conversation: str) -> list[dict[str, Any]]:
        """Every message of the conversation, oldest first, a reply with its blocks (what Lia's
        card shows)."""
        with self._connect() as db:
            rows = db.execute(
                "SELECT role, content, display FROM message WHERE scope = ? AND conversation = ? "
                "ORDER BY created_at, rowid",
                (scope, conversation),
            ).fetchall()
        return [
            {"role": role, "content": content, "display": json.loads(display or "[]")}
            for role, content, display in rows
        ]

    def history(self, scope: str, conversation: str) -> list[dict[str, str]]:
        """The last ``history_messages`` messages of the conversation, each with its answer (the
        model's context)."""
        with self._connect() as db:
            rows = db.execute(
                "SELECT role, content FROM message WHERE scope = ? AND conversation = ? "
                "ORDER BY created_at DESC, rowid DESC LIMIT ?",
                (scope, conversation, 2 * self._history),
            ).fetchall()
        turns = [{"role": role, "content": content} for role, content in reversed(rows)]
        while turns and turns[0]["role"] != "user":
            turns.pop(0)  # the model's API requires the first message to be the user's
        return turns

    def remember(
        self,
        scope: str,
        conversation: str,
        said: str,
        answered: str,
        display: list[Any] | None = None,
        *,
        once: bool = False,
    ) -> None:
        """The user's message and the answer with its blocks; messages past their retention are
        deleted. ``once``: nothing when they already end the conversation (a message sent again)."""
        last = self.messages(scope, conversation)[-2:] if once else []
        if [message["content"] for message in last] == [said, answered]:
            return
        now = datetime.now(UTC)
        shown = json.dumps(display) if display else None
        with self._connect() as db:
            db.executemany(
                "INSERT INTO message (scope, conversation, role, content, display, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                [
                    (scope, conversation, "user", said, None, now.isoformat()),
                    (scope, conversation, "assistant", answered, shown, now.isoformat()),
                ],
            )
        self.purge(now)

    def purge(self, now: datetime) -> None:
        """Delete the messages past their retention (at start and with each message)."""
        with self._connect() as db:
            db.execute(
                "DELETE FROM message WHERE created_at < ?",
                ((now - self._retention).isoformat(),),
            )

    def import_messages(self, scope: str, rows: Iterable[Mapping[str, str]]) -> int:
        """Add messages kept elsewhere (another assistant's history, at a switch) to the person's
        last conversation (a new one without any): rows ``role``, ``content``, ``created_at``
        (ISO 8601 with its offset). Messages past the retention, or already there (same time,
        role and text), are skipped. Returns the number added."""
        oldest = datetime.now(UTC) - self._retention
        conversation = self.latest(scope) or new_conversation()
        added = 0
        with self._connect() as db:
            for row in rows:
                at = datetime.fromisoformat(row["created_at"]).astimezone(UTC)
                values = (scope, row["role"], row["content"], at.isoformat())
                known = db.execute(
                    "SELECT 1 FROM message WHERE scope = ? AND role = ? AND content = ? "
                    "AND created_at = ?",
                    values,
                ).fetchone()
                if at >= oldest and known is None:
                    db.execute(
                        "INSERT INTO message (scope, role, content, created_at, conversation) "
                        "VALUES (?, ?, ?, ?, ?)",
                        (*values, conversation),
                    )
                    added += 1
        return added

    def model(self) -> str | None:
        with self._connect() as db:
            row = db.execute("SELECT value FROM setting WHERE key = 'llm_model'").fetchone()
        return None if row is None else str(row[0])

    def choose_model(self, model: str | None) -> None:
        with self._connect() as db:
            if model is None:
                db.execute("DELETE FROM setting WHERE key = 'llm_model'")
            else:
                db.execute(
                    "INSERT INTO setting (key, value) VALUES ('llm_model', ?) "
                    "ON CONFLICT (key) DO UPDATE SET value = excluded.value",
                    (model,),
                )


def _title(first: str) -> str:
    """A conversation's title: its first message, cut to ``TITLE_LENGTH``."""
    text = " ".join(first.split())
    return text if len(text) <= TITLE_LENGTH else text[: TITLE_LENGTH - 1] + "…"
