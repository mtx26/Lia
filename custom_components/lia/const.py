"""Constants for the Lia integration."""

from __future__ import annotations

import logging
from typing import Final

DOMAIN: Final = "lia"
LOGGER = logging.getLogger(__package__)

CONF_LLM_MODEL: Final = "llm_model"
"""Not stored in the entry: Lia holds the choice (GET/PUT /v1/llm)."""
EVENT_REPLY: Final = "lia_reply"
"""Fired after each reply, with ``servers`` (the MCP servers of the turn) and ``reply`` (Lia's
response): the integration of a service listens and acts on its own (refresh after a change)."""

DEFAULT_TIMEOUT_SECONDS: Final = 15
LLM_PROBE_SECONDS: Final = 40
"""Lia tests the chosen model with one short request before saving it."""
BUDGET_SECONDS: Final = 90
"""Lia's budget of a message (``budget_seconds`` of ``GET /v1/llm``) when it does not give it."""
CONVERSATION_MARGIN_SECONDS: Final = 60
"""Lia answers within this margin whatever happens (its ``HA_MARGIN_SECONDS``): a call still
running then is no longer awaited, and the person is told to check its outcome."""
CONF_LISTEN_AGAIN: Final = "listen_again"
"""A voice assistant opens the microphone again after each reply (default: on)."""

CONF_NOTIFY_DEVICES: Final = "notify_devices"
"""The phones of the Companion App (``mobile_app`` devices) that get Lia's notifications. None:
nothing is sent (``notify.notify`` would reach every phone)."""
LEVELS: Final = {"info": "passive", "important": "active", "urgent": "time-sensitive"}
"""The servers' ``urgence`` as the iOS interruption level; none or an unknown one is
``important``."""

CARD_URL: Final = "/lia_static/lia-card.js"
"""Lia's card (custom:lia-card), loaded on every dashboard page."""
CONVERSATION_PREFIX: Final = "lia-"
"""The ids of Lia's conversations, as its card makes them; Assist's dialog uses ULIDs."""

EVENT_INBOX: Final = "lia_inbox"
"""Fired by a service's integration while it has questions for Lia: Lia reviews them."""
INBOX_MARGIN_SECONDS: Final = 120
"""Lia stops starting reviews once its budget is spent, but the last one may take its own budget
and a slow server call (this margin): the notifications exist only in the response, so waiting
less loses them."""
ACTION_EVENT: Final = "mobile_app_notification_action"
ACTION_PREFIX: Final = "LIA_"
"""A button of a notification in a Lia thread: ``LIA_<nonce>_<index>_<thread>``
(``notifications.py``)."""
LLM_UNAVAILABLE: Final = "llm_unavailable"
"""``error`` of a reply when Claude could not answer: the leading server kept nothing of the
turn (a question's answer was not applied)."""

TEXTS: Final[dict[str, dict[str, str]]] = {
    "en": {
        "not_understood": "Sorry, Lia did not understand this request.",
        "auth": "The Lia token was rejected; re-authenticate the integration.",
        "error": "Lia could not answer right now. Please try again later.",
        "reply": "Reply",
    },
    "fr": {
        "not_understood": "Désolé, Lia n'a pas compris cette demande.",
        "auth": "Le jeton de Lia a été refusé ; ré-authentifiez l'intégration.",
        "error": "Lia ne peut pas répondre pour le moment. Réessayez plus tard.",
        "reply": "Répondre",
    },
}
"""What the integration says itself, spoken or in a notification (not Home Assistant's
interface, translated in ``translations/``)."""


def texts(language: str | None) -> dict[str, str]:
    """The texts in ``language`` (``fr``, ``en-US``…): its first part when there are texts in
    it, else English, as Home Assistant does."""
    first = (language or "").split("-")[0].lower()
    return TEXTS.get(first, TEXTS["en"])
