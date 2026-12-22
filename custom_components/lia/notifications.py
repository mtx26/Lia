"""Lia's notifications, sent to the phones chosen, and the buttons of a Lia thread.

The servers write each notification as ``{"message", "sujet", "title", "urgence", "data"}``
(``docs/api.md``). Each phone chosen in the options (a ``mobile_app`` device) gets it from its
service ``notify.mobile_app_<name>``, in the Companion App's format: ``title``, ``message`` and
``data``, where ``group`` and ``tag`` default to the subject (a notification replaces the
previous one of its subject) and ``push.interruption-level`` comes from the message's urgency
(``LEVELS``). No phone chosen: nothing is sent. Lia applies no rule of a home (quiet nights, for
example): a phone that relays to others may.

A notification whose ``data.tag`` names a Lia thread (``lia-…``, such as ``lia-tempo-<id>``)
may carry buttons in ``data.actions``: ``{"title": …}`` for a fixed answer, or ``{"title": …,
"behavior": "textInput"}`` for a free one (« Répondre »). The server that writes the
notification knows nothing of Home Assistant: this module gives each button its action
``LIA_<nonce>_<index>_<thread>`` and keeps the notification. A press then says the title, or the
text typed, to Lia in that thread (``questions.py``), never the notification's own text: that
text may quote imported content (an agenda, an e-mail) that must not speak in the person's name.

The nonce is new for each notification: an older one still on a phone (offline, or a second
phone) has other buttons, or the same ones about something else; pressing it says nothing.

Another integration may send a notification of its own (its own tag) whose buttons answer in a
Lia thread: the service ``lia.buttons`` wires them the same way and keeps them
(``wire_elsewhere``), and the integration puts the actions returned in its notification.
"""

from __future__ import annotations

import secrets
from typing import Any

import voluptuous as vol
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import Context, HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.storage import Store
from homeassistant.util import slugify
from homeassistant.util.hass_dict import HassKey

from .const import (
    ACTION_PREFIX,
    CONF_NOTIFY_DEVICES,
    CONVERSATION_PREFIX,
    DOMAIN,
    EVENT_REPLY,
    LEVELS,
    LOGGER,
)

BUTTONS: HassKey[Buttons] = HassKey(f"{DOMAIN}_buttons")
KEPT_THREADS = 100
"""Old threads are forgotten: their notification was replaced or dismissed long ago."""


def parse_action(action: str) -> str | None:
    """The thread of a button's action (``wire``); None for any other action."""
    if not action.startswith(ACTION_PREFIX):
        return None
    _, _, rest = action.removeprefix(ACTION_PREFIX).partition("_")
    _, _, thread = rest.partition("_")
    return thread if thread.startswith(CONVERSATION_PREFIX) else None


def _answers(action: Any) -> bool:
    """Whether a button answers Lia: titled, without an action of its own (``URI``, for
    example)."""
    return (
        isinstance(action, dict)
        and isinstance(action.get("title"), str)
        and bool(action["title"].strip())
        and str(action.get("action") or ACTION_PREFIX).startswith(ACTION_PREFIX)
    )


def wire(data: dict[str, Any]) -> tuple[str, dict[str, Any]] | None:
    """The thread of a notification and its data, each button that answers given its action (the
    others left as they are). None outside a Lia thread."""
    tag = data.get("tag")
    if not isinstance(tag, str) or not tag.startswith(CONVERSATION_PREFIX):
        return None
    actions = data.get("actions")
    if not isinstance(actions, list):
        return tag, data
    nonce = secrets.token_hex(4)
    wired = [
        action | {"action": f"{ACTION_PREFIX}{nonce}_{index}_{tag}"} if _answers(action) else action
        for index, action in enumerate(actions)
    ]
    return tag, data | {"actions": wired}


def said(note: dict[str, Any] | None, pressed: str, reply_text: Any) -> str | None:
    """What a press says to Lia: the button's title, or the text typed for a free answer. None
    for a button that is not on the thread's last notification, or nothing typed."""
    for action in note["data"]["actions"] if note is not None else []:
        if _answers(action) and action["action"] == pressed:
            if action.get("behavior") == "textInput":
                return str(reply_text or "").strip() or None
            return str(action["title"])
    return None


def wire_elsewhere(request: dict[str, Any]) -> tuple[str, dict[str, Any]] | None:
    """The thread and the notification Lia keeps for buttons another integration puts on a
    notification of its own (``lia.buttons``: ``thread``, ``subject``, ``message``, ``title``,
    ``actions``). Marked ``elsewhere``: the integration shows the outcome of a press. The
    question and subject are kept for when Lia cannot answer: the press took the notification
    off the phone, Lia sends the question again in its thread. None without a button that
    answers."""
    wired = wire({"tag": request["thread"], "actions": request["actions"]})
    if wired is None or not any(_answers(action) for action in wired[1]["actions"]):
        return None
    thread, data = wired
    note = {"message": request["message"], "sujet": request["subject"], "data": data}
    if "title" in request:
        note["title"] = request["title"]
    return thread, note | {"elsewhere": True}


class Buttons:
    """The last notification with buttons of each Lia thread, as sent (by Lia, or by another
    integration: ``wire_elsewhere``). Saved: a press can come after a restart."""

    def __init__(self, hass: HomeAssistant) -> None:
        """Initialize the store."""
        self._store: Store[dict[str, dict[str, Any]]] = Store(hass, 1, f"{DOMAIN}.buttons")
        self._notes: dict[str, dict[str, Any]] = {}

    async def async_load(self) -> None:
        """Read the saved notifications."""
        self._notes = await self._store.async_load() or {}

    def get(self, thread: str) -> dict[str, Any] | None:
        """The last notification of a thread, if it had buttons."""
        return self._notes.get(thread)

    async def async_keep(self, thread: str, note: dict[str, Any]) -> None:
        """Keep the notification just sent in ``thread``: it replaces the one before (same
        tag), whose buttons no longer answer."""
        self._notes.pop(thread, None)
        actions = note["data"].get("actions")
        if isinstance(actions, list) and any(_answers(action) for action in actions):
            self._notes[thread] = note
            while len(self._notes) > KEPT_THREADS:
                del self._notes[next(iter(self._notes))]
        await self._store.async_save(self._notes)

    async def async_forget(self, thread: str) -> None:
        """Forget the buttons of ``thread``: a press used them up."""
        if self._notes.pop(thread, None) is not None:
            await self._store.async_save(self._notes)


def _app_format(note: dict[str, Any]) -> dict[str, Any]:
    """A notification as Lia keeps it, in the Companion App's format."""
    data = note.get("data", {})
    push = data.get("push") if isinstance(data.get("push"), dict) else {}
    level = LEVELS[note.get("urgence", "important")]  # notify() keeps only a known urgency
    sent: dict[str, Any] = {
        "message": note["message"],
        "data": data
        | {
            "group": data.get("group", note["sujet"]),
            "tag": data.get("tag", note["sujet"]),
            "push": push | {"interruption-level": level},
        },
    }
    if "title" in note:
        sent["title"] = note["title"]
    return sent


def phones(hass: HomeAssistant, entry: ConfigEntry[Any]) -> list[str]:
    """The notify services of the phones chosen, named as the Companion App names them
    (``mobile_app_<device name>``); a phone removed since is left out."""
    registry = dr.async_get(hass)
    devices = [registry.async_get(device) for device in entry.options.get(CONF_NOTIFY_DEVICES, [])]
    return [slugify(f"mobile_app_{device.name}") for device in devices if device and device.name]


async def notify(
    hass: HomeAssistant, entry: ConfigEntry[Any], notes: Any, context: Context
) -> set[str]:
    """Send Lia's notifications to each phone chosen; a malformed one is skipped (logged).
    Returns the Lia threads notified."""
    services = phones(hass, entry)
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
        if note.get("urgence") in LEVELS:
            fields["urgence"] = note["urgence"]
        wired = None
        if isinstance(note.get("data"), dict):
            wired = wire(note["data"])
            fields["data"] = note["data"] if wired is None else wired[1]
        if not services:
            LOGGER.warning("Lia notification not sent: no phone chosen in Lia's options")
            continue
        payload, sent = _app_format(fields), False
        for service in services:
            try:
                await hass.services.async_call("notify", service, payload, context=context)
                sent = True
            # The phone's service is missing, failed or refuses the format: never the reply.
            except (HomeAssistantError, vol.Invalid) as err:
                LOGGER.warning("Lia notification not delivered by notify.%s: %s", service, err)
        if sent and wired is not None:
            thread, _ = wired
            delivered.add(thread)
            if (kept := hass.data.get(BUTTONS)) is not None:
                await kept.async_keep(thread, fields)
    return delivered


async def deliver(
    hass: HomeAssistant, entry: ConfigEntry[Any], result: dict[str, Any], context: Context
) -> set[str]:
    """Tell the services' integrations about a reply (``lia_reply``), then send its
    notifications. Returns the Lia threads notified."""
    if result.get("servers"):
        hass.bus.async_fire(
            EVENT_REPLY, {"servers": list(result["servers"]), "reply": result}, context=context
        )
    return await notify(hass, entry, result.get("notify"), context)
