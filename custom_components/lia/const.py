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
CONVERSATION_TIMEOUT_SECONDS: Final = 150
"""Lia stops starting model calls after 90 s; a long last call to a server and the final answer
still fit: the user hears the real outcome."""

CONF_NOTIFY_SERVICE: Final = "notify_service"
DEFAULT_NOTIFY_SERVICE: Final = "notify.notify"
"""Lia sends in the Companion App's format; a home that applies its own rules (night, for
example) chooses its intermediary here."""
LEVELS: Final = {"info": "passive", "important": "active", "urgent": "time-sensitive"}
"""The servers' ``urgence`` as the iOS interruption level; none or an unknown one is
``important``."""

CARD_URL: Final = "/lia_static/lia-card.js"
"""Lia's card (custom:lia-card), loaded on every dashboard page."""
CONVERSATION_PREFIX: Final = "lia-"
"""The ids of Lia's conversations, as its card makes them; Assist's dialog uses ULIDs."""

EVENT_INBOX: Final = "lia_inbox"
"""Fired by a service's integration while it has questions for Lia: Lia reviews them."""
INBOX_TIMEOUT_SECONDS: Final = 300
"""Lia stops starting reviews after 90 s, but the last one may take its own 90 s and a slow
server call: the notifications exist only in this response, so waiting less loses them."""
ACTION_EVENT: Final = "mobile_app_notification_action"
ACTION_PREFIX: Final = "LIA_"
"""A button of a notification in a Lia thread: ``LIA_<nonce>_<index>_<thread>``
(``notifications.py``)."""
UNAVAILABLE: Final = "Lia ne peut pas répondre pour le moment. Réessaie dans un moment."
LLM_UNAVAILABLE: Final = "llm_unavailable"
"""``error`` of a reply when Claude could not answer: the leading server kept nothing of the
turn (a question's answer was not applied)."""
