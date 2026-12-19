"""Lia's notifications, sent through the home's gateway, and the buttons of a Lia thread.

A notification whose ``data.tag`` names a Lia thread (``lia-…``, such as ``lia-tempo-<id>``)
may carry buttons in ``data.actions``: ``{"title": …}`` for a fixed answer, or ``{"title": …,
"behavior": "textInput"}`` for a free one (« Répondre »). The server that writes the
notification knows nothing of Home Assistant: this module gives each button its action
``LIA_<index>_<thread>`` and keeps the titles. A press then says the title, or the text typed,
to Lia in that thread (``questions.py``), never the notification's own text: that text may
quote imported content (an agenda, an e-mail) that must not speak in the person's name.
"""

from __future__ import annotations

from typing import Any, TypedDict

from homeassistant.core import Context, HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.storage import Store
from homeassistant.util.hass_dict import HassKey

from .const import (
    ACTION_PREFIX,
    CONVERSATION_PREFIX,
    DOMAIN,
    EVENT_REPLY,
    LOGGER,
    NOTIFY_SCRIPT,
    URGENCES,
)


class Button(TypedDict):
    """A button as kept: its title, and whether it takes the text typed instead."""

    title: str
    text: bool


class Thread(TypedDict):
    """The buttons last sent in a thread, and the subject of their notification."""

    sujet: str
    buttons: list[Button | None]


BUTTONS: HassKey[Buttons] = HassKey(f"{DOMAIN}_buttons")
KEPT_THREADS = 100
"""Old threads are forgotten: their notification was replaced or dismissed long ago."""


def action_id(index: int, thread: str) -> str:
    """The action of the button at ``index`` of a notification in ``thread``."""
    return f"{ACTION_PREFIX}{index}_{thread}"


def parse_action(action: str) -> tuple[int, str] | None:
    """The button index and the thread of an action of ``action_id``; None for any other."""
    index, sep, thread = action.removeprefix(ACTION_PREFIX).partition("_")
    if (
        not action.startswith(ACTION_PREFIX)
        or not sep
        or not (index.isascii() and index.isdigit())
        or not thread.startswith(CONVERSATION_PREFIX)
    ):
        return None
    return int(index), thread


def wire(data: dict[str, Any]) -> tuple[dict[str, Any], str, list[Button | None]] | None:
    """Give the buttons of a notification in a Lia thread their actions: the data to send, the
    thread and the buttons to keep. None outside a Lia thread (the data is sent as it is).

    A button with an action of its own (``URI``, for example) keeps it and answers nothing."""
    tag = data.get("tag")
    if not isinstance(tag, str) or not tag.startswith(CONVERSATION_PREFIX):
        return None
    actions = data.get("actions")
    if not isinstance(actions, list):
        return data, tag, []
    wired: list[Any] = []
    buttons: list[Button | None] = []
    for index, action in enumerate(actions):
        if (
            isinstance(action, dict)
            and isinstance(action.get("title"), str)
            and action["title"].strip()
            and str(action.get("action") or ACTION_PREFIX).startswith(ACTION_PREFIX)
        ):
            wired.append(action | {"action": action_id(index, tag)})
            buttons.append(
                Button(title=action["title"], text=action.get("behavior") == "textInput")
            )
        else:
            wired.append(action)
            buttons.append(None)
    return data | {"actions": wired}, tag, buttons


def said(thread: Thread | None, index: int, reply_text: Any) -> str | None:
    """What a press says to Lia: the button's title, or the text typed for a free answer. None
    for an unknown button or nothing typed."""
    if thread is None or not 0 <= index < len(thread["buttons"]):
        return None
    button = thread["buttons"][index]
    if button is None:
        return None
    if button["text"]:
        return str(reply_text or "").strip() or None
    return button["title"]


class Buttons:
    """The buttons last sent in each Lia thread. Saved: a press can come after a restart."""

    def __init__(self, hass: HomeAssistant) -> None:
        """Initialize the store."""
        self._store: Store[dict[str, Thread]] = Store(hass, 1, f"{DOMAIN}.buttons")
        self._threads: dict[str, Thread] = {}

    async def async_load(self) -> None:
        """Read the saved buttons."""
        self._threads = await self._store.async_load() or {}

    def get(self, thread: str) -> Thread | None:
        """The buttons of a thread, if any."""
        return self._threads.get(thread)

    async def async_keep(self, thread: str, sujet: str, buttons: list[Button | None]) -> None:
        """Keep the buttons of the notification just sent in ``thread``: it replaced the one
        before (same tag), so their buttons are gone from the phone."""
        self._threads.pop(thread, None)
        if any(buttons):
            self._threads[thread] = Thread(sujet=sujet, buttons=buttons)
            while len(self._threads) > KEPT_THREADS:
                del self._threads[next(iter(self._threads))]
        await self._store.async_save(self._threads)


async def notify(hass: HomeAssistant, notes: Any, context: Context) -> set[str]:
    """Send Lia's notifications through the gateway; a malformed one is skipped (logged).
    Returns the Lia threads notified."""
    delivered: set[str] = set()
    for note in notes if isinstance(notes, list) else []:
        if not (
            isinstance(note, dict)
            and isinstance(note.get("message"), str)
            and note["message"].strip()
            and isinstance(note.get("sujet"), str)
            and note["sujet"].strip()
        ):
            LOGGER.warning("Lia notification skipped: message and sujet required")
            continue
        fields: dict[str, Any] = {"message": note["message"], "sujet": note["sujet"]}
        if isinstance(note.get("title"), str):
            fields["title"] = note["title"]
        if note.get("urgence") in URGENCES:
            fields["urgence"] = note["urgence"]
        wired = None
        if isinstance(note.get("data"), dict):
            wired = wire(note["data"])
            fields["data"] = note["data"] if wired is None else wired[0]
        try:
            await hass.services.async_call(*NOTIFY_SCRIPT, fields, context=context)
        except HomeAssistantError as err:  # the gateway is missing or failed: never the reply
            LOGGER.warning("Lia notification not delivered: %s", err)
            continue
        if wired is not None:
            _, thread, buttons = wired
            delivered.add(thread)
            if (kept := hass.data.get(BUTTONS)) is not None:
                await kept.async_keep(thread, note["sujet"], buttons)
    return delivered


async def deliver(hass: HomeAssistant, result: dict[str, Any], context: Context) -> set[str]:
    """Tell the services' integrations about a reply (``lia_reply``), then send its
    notifications. Returns the Lia threads notified."""
    if result.get("servers"):
        hass.bus.async_fire(
            EVENT_REPLY, {"servers": list(result["servers"]), "reply": result}, context=context
        )
    return await notify(hass, result.get("notify"), context)
