"""The servers' questions in Home Assistant.

* ``Inbox``: on ``lia_inbox`` (fired by a service's integration while it has questions) and
  once Home Assistant has started, Lia reviews the questions (``POST /v1/inbox``) and the
  notifications it returns are sent to the phones chosen. With no phone, no review: a question
  is handed over only once, so it waits in its server.
* ``Presses``: a button of a notification in a Lia thread (``notifications.py``) is said to
  Lia in that thread, in the name of the person who pressed it. Lia's reply replaces the
  notification (same tag): the one the server writes for the thread, else Lia's spoken reply.
  When Lia cannot answer, the question comes back with its buttons: the service hands it over
  only once, so nothing else would ask it again. For buttons on another integration's
  notification (``lia.buttons``), that integration shows the outcome on ``lia_reply``: Lia sends
  nothing, unless no service took part in the reply (no ``lia_reply``).
"""

from __future__ import annotations

from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import Context, Event, HomeAssistant, callback

from .api import LiaApiClient, LiaError
from .const import LLM_UNAVAILABLE, LOGGER, texts
from .notifications import Buttons, deliver, notify, parse_action, phones, said


def answers(result: dict[str, Any], language: str) -> list[dict[str, str]]:
    """The buttons of Lia's reply: the words its blocks say (« oui », « non » under a change to
    confirm, as on Lia's card), then « Répondre » in ``language``, a free answer: the thread
    stays open. Not their labels: « Accepter » may be a choice of the thread's question, which
    the service would apply instead of the change."""
    words = [
        str(action["say"])
        for block in result.get("display") or []
        for action in block.get("actions") or []
        if action.get("say")
    ]
    reply = {"title": texts(language)["reply"], "behavior": "textInput"}
    return [*({"title": word} for word in dict.fromkeys(words)), reply]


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
        if not phones(self._hass, self._entry):
            LOGGER.info("Questions not reviewed: no phone chosen in Lia's options")
            return
        try:
            notes = await self._client.inbox()
        except LiaError as err:  # the questions stay in the servers' inboxes
            LOGGER.warning("Lia could not review the questions: %s", err)
            return
        await notify(self._hass, self._entry, notes, Context())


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
        pressed = str(event.data.get("action") or "")
        thread = parse_action(pressed)
        if thread is None or thread in self._answering:
            return
        note = self._buttons.get(thread)
        text = said(note, pressed, event.data.get("reply_text"))
        if note is None or text is None:
            LOGGER.info("Button ignored: replaced notification, or nothing typed (%s)", thread)
            return
        self._answering.add(thread)
        self._entry.async_create_background_task(
            self._hass,
            self._answer(thread, note, text, event.context.user_id),
            f"lia_press_{thread}",
        )

    async def _answer(self, thread: str, note: dict[str, Any], text: str, user: str | None) -> None:
        context = Context(user_id=user)
        # Home Assistant's language: a press has no Assist language.
        language = self._hass.config.language
        unavailable = texts(language)["error"]
        again = note | {"title": unavailable, "urgence": "info"}
        try:
            try:
                result = await self._client.conversation(
                    text, thread, user_id=user, language=language
                )
            except LiaError as err:
                LOGGER.warning("Lia did not answer a button: %s", err)
                await notify(self._hass, self._entry, [again], context)
                return
            if thread in await deliver(self._hass, self._entry, result, context):
                return
            if result.get("error") == LLM_UNAVAILABLE:
                await notify(self._hass, self._entry, [again], context)
                return
            if note.get("elsewhere") and result.get("servers"):
                # lia_reply carried the reply: its integration updates its own notification.
                await self._buttons.async_forget(thread)
                return
            reply = {  # the person sees what their press did, once
                "title": "Lia",
                "message": str(result.get("reply") or "").strip() or unavailable,
                "sujet": note["sujet"],
                "urgence": "info",
                "data": {"tag": thread, "actions": answers(result, language)},
            }
            await notify(self._hass, self._entry, [reply], context)
        finally:
            self._answering.discard(thread)
