"""The servers' questions in Home Assistant.

* ``Inbox``: on ``lia_inbox`` (fired by a service's integration while it has questions) and
  once Home Assistant has started, Lia reviews the questions (``POST /v1/inbox``) and the
  notifications it returns are sent through the gateway.
* ``Presses``: a button of a notification in a Lia thread (``notifications.py``) is said to
  Lia in that thread, in the name of the person who pressed it. Lia's reply replaces the
  notification (same tag): the one the server writes for the thread, else Lia's spoken reply.
"""

from __future__ import annotations

from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import Context, Event, HomeAssistant, callback

from .api import LiaApiClient, LiaError
from .const import LOGGER, UNAVAILABLE
from .notifications import Buttons, deliver, notify, parse_action, said

REPLY_BUTTON = {"title": "Répondre", "behavior": "textInput"}
"""Lia's reply keeps the thread open: the person can answer it from the phone."""


class Inbox:
    """Asks Lia to review the questions, one call at a time."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry[Any], client: LiaApiClient) -> None:
        """Initialize the inbox."""
        self._hass = hass
        self._entry = entry
        self._client = client
        self._running = False
        self._again = False

    @callback
    def request(self, *_: Any) -> None:
        """Review the questions now, or once more after the call running. Lia reads the inbox
        at the start of a call: a question announced during it waits for the next one. Two
        calls at once would review the same questions twice (two notifications)."""
        if self._running:
            self._again = True
            return
        self._running = True
        self._entry.async_create_background_task(self._hass, self._run(), "lia_inbox")

    async def _run(self) -> None:
        try:
            again = True
            while again:
                self._again = False
                await self._review()
                again = self._again
        finally:
            self._running = False

    async def _review(self) -> None:
        try:
            notes = await self._client.inbox()
        except LiaError as err:  # the questions stay in the servers' inboxes
            LOGGER.warning("Lia could not review the questions: %s", err)
            return
        await notify(self._hass, notes, Context())


class Presses:
    """Says the buttons pressed to Lia (``mobile_app_notification_action``)."""

    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry[Any],
        client: LiaApiClient,
        buttons: Buttons,
    ) -> None:
        """Initialize the handler."""
        self._hass = hass
        self._entry = entry
        self._client = client
        self._buttons = buttons
        self._answering: set[str] = set()
        """Threads with a press being answered: a second tap would answer twice."""

    @callback
    def handle(self, event: Event) -> None:
        """A button of a notification in a Lia thread; any other action is not ours."""
        parsed = parse_action(str(event.data.get("action") or ""))
        if parsed is None:
            return
        index, thread = parsed
        kept = self._buttons.get(thread)
        text = said(kept, index, event.data.get("reply_text"))
        if kept is None or text is None or thread in self._answering:
            return
        self._answering.add(thread)
        self._entry.async_create_background_task(
            self._hass,
            self._answer(thread, kept["sujet"], text, event.context.user_id),
            f"lia_press_{thread}",
        )

    async def _answer(self, thread: str, sujet: str, text: str, user: str | None) -> None:
        context = Context(user_id=user)
        try:
            try:
                result = await self._client.conversation(text, thread, user_id=user)
            except LiaError as err:
                LOGGER.warning("Lia did not answer a button: %s", err)
                reply, notified = UNAVAILABLE, set()
            else:
                notified = await deliver(self._hass, result, context)
                reply = str(result.get("reply") or "").strip() or UNAVAILABLE
            if thread not in notified:  # the person sees what their press did, once
                note = {
                    "title": "Lia",
                    "message": reply,
                    "sujet": sujet,
                    "urgence": "info",
                    "data": {"tag": thread, "actions": [REPLY_BUTTON]},
                }
                await notify(self._hass, [note], context)
        finally:
            self._answering.discard(thread)
