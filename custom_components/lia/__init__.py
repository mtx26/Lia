"""Lia integration for Home Assistant: the home's conversational assistant in Assist.

Lia (the ``lia`` service of the maison repository) holds the conversation with Claude and uses
the services of the home through their MCP servers. This integration provides the Assist agent
and the choice of the Claude model; each service keeps its own integration (entities, display)
and listens to the ``lia_reply`` event. The services' questions reach the person through it:
Lia reviews them on ``lia_inbox`` and the buttons of their notifications answer Lia
(``questions.py``); ``lia.buttons`` gives another integration's notification such buttons.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import voluptuous as vol
from homeassistant.components.frontend import add_extra_js_url
from homeassistant.components.http import StaticPathConfig
from homeassistant.components.websocket_api import async_register_command
from homeassistant.components.websocket_api.connection import ActiveConnection
from homeassistant.components.websocket_api.decorators import async_response, websocket_command
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_API_TOKEN, CONF_URL, CONF_VERIFY_SSL, Platform
from homeassistant.core import HomeAssistant, ServiceCall, ServiceResponse, SupportsResponse
from homeassistant.exceptions import (
    ConfigEntryAuthFailed,
    ConfigEntryNotReady,
    ServiceValidationError,
)
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.start import async_at_started
from homeassistant.helpers.typing import ConfigType
from homeassistant.loader import async_get_integration

from .api import LiaApiClient, LiaAuthError, LiaConnectionError, LiaError
from .const import ACTION_EVENT, CARD_URL, CONVERSATION_PREFIX, DOMAIN, EVENT_INBOX, LOGGER
from .notifications import BUTTONS, Buttons, wire_elsewhere
from .questions import Inbox, Presses

PLATFORMS: list[Platform] = [Platform.CONVERSATION]
CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)

type LiaConfigEntry = ConfigEntry[LiaApiClient]

SERVICE_BUTTONS = "buttons"
BUTTONS_SCHEMA = vol.Schema(
    {
        vol.Required("thread"): vol.All(cv.string, vol.Match(rf"^{CONVERSATION_PREFIX}.")),
        vol.Required("subject"): cv.string,
        vol.Required("message"): cv.string,
        vol.Optional("title"): cv.string,
        vol.Required("actions"): vol.All(cv.ensure_list, [dict]),
    }
)


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Serve Lia's card: the conversation with Lia and the blocks the services show."""
    card = Path(__file__).parent / "frontend" / "lia-card.js"
    await hass.http.async_register_static_paths(
        [StaticPathConfig(CARD_URL, str(card), cache_headers=False)]
    )
    # The version in the address: a browser keeps the file for hours, an update shows at once.
    version = (await async_get_integration(hass, DOMAIN)).version
    add_extra_js_url(hass, f"{CARD_URL}?v={version}")
    async_register_command(hass, ws_conversations)
    async_register_command(hass, ws_history)

    async def buttons(call: ServiceCall) -> ServiceResponse:
        """Buttons another integration puts on its own notification: they answer in a Lia
        thread, as Lia's own do (``notifications.wire_elsewhere``)."""
        kept = hass.data.get(BUTTONS)
        if kept is None:
            raise ServiceValidationError(translation_domain=DOMAIN, translation_key="not_loaded")
        wired = wire_elsewhere(dict(call.data))
        if wired is None:
            raise ServiceValidationError(translation_domain=DOMAIN, translation_key="no_answer")
        thread, note = wired
        await kept.async_keep(thread, note)
        return {"actions": note["data"]["actions"]}

    hass.services.async_register(
        DOMAIN, SERVICE_BUTTONS, buttons, BUTTONS_SCHEMA, SupportsResponse.ONLY
    )
    return True


def _client(hass: HomeAssistant) -> LiaApiClient:
    entries: list[LiaConfigEntry] = hass.config_entries.async_loaded_entries(DOMAIN)
    if not entries:
        raise LiaConnectionError("the integration is not loaded")
    return entries[0].runtime_data


def _away(connection: ActiveConnection, msg: dict[str, Any], err: LiaError) -> None:
    """Lia did not answer the card, which tries again. The details (Lia's address) go to the log
    only: any person signed in may ask."""
    LOGGER.warning("Lia did not answer the card: %s", err)
    connection.send_error(msg["id"], "lia_unavailable", "Lia is unavailable")


@websocket_command({vol.Required("type"): "lia/conversations"})
@async_response
async def ws_conversations(
    hass: HomeAssistant, connection: ActiveConnection, msg: dict[str, Any]
) -> None:
    """The connected person's conversations with Lia, the last one used first (the card's
    list)."""
    try:
        conversations = await _client(hass).conversations(connection.user.id)
    except LiaError as err:
        return _away(connection, msg, err)
    connection.send_result(msg["id"], {"conversations": conversations})


@websocket_command(
    {vol.Required("type"): "lia/history", vol.Optional("conversation_id"): cv.string}
)
@async_response
async def ws_history(
    hass: HomeAssistant, connection: ActiveConnection, msg: dict[str, Any]
) -> None:
    """Every message of one of the connected person's conversations (their last one without
    ``conversation_id``): what the card shows when it opens it (Assist's dialog shows none)."""
    try:
        history = await _client(hass).history(connection.user.id, msg.get("conversation_id"))
    except LiaError as err:
        return _away(connection, msg, err)
    connection.send_result(msg["id"], history)


def client_for(hass: HomeAssistant, url: str, token: str, verify_ssl: bool) -> LiaApiClient:
    """A client of Lia on Home Assistant's shared session."""
    return LiaApiClient(async_get_clientsession(hass, verify_ssl=verify_ssl), url, token)


async def async_setup_entry(hass: HomeAssistant, entry: LiaConfigEntry) -> bool:
    """Set up Lia from a config entry (the token is checked first)."""
    client = client_for(
        hass,
        entry.data[CONF_URL],
        entry.data[CONF_API_TOKEN],
        entry.data.get(CONF_VERIFY_SSL, True),
    )
    try:
        await client.llm()
    except LiaAuthError as err:
        raise ConfigEntryAuthFailed(
            translation_domain=DOMAIN, translation_key="auth_failed"
        ) from err
    except LiaError as err:
        raise ConfigEntryNotReady(
            translation_domain=DOMAIN,
            translation_key="cannot_connect",
            translation_placeholders={"error": str(err)},
        ) from err
    # Refused later: Home Assistant asks for the new token at once, not at its next start (one
    # form, however many refusals).
    client.on_token_refused = lambda: entry.async_start_reauth(hass)
    entry.runtime_data = client
    buttons = Buttons(hass)
    await buttons.async_load()
    hass.data[BUTTONS] = buttons
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    inbox, presses = Inbox(hass, entry, client), Presses(hass, entry, client, buttons)
    entry.async_on_unload(hass.bus.async_listen(EVENT_INBOX, inbox.request))
    entry.async_on_unload(hass.bus.async_listen(ACTION_EVENT, presses.handle))
    # Questions announced while Home Assistant was stopped fired no event.
    entry.async_on_unload(async_at_started(hass, inbox.request))
    return True


async def async_unload_entry(hass: HomeAssistant, entry: LiaConfigEntry) -> bool:
    """Unload a config entry."""
    hass.data.pop(BUTTONS, None)
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
