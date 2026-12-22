"""Lia's card: served by the integration and loaded on every dashboard page."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any
from unittest.mock import Mock

import pytest
from homeassistant.components.frontend import DATA_EXTRA_MODULE_URL
from homeassistant.components.websocket_api.connection import ActiveConnection
from homeassistant.core import HomeAssistant
from homeassistant.loader import async_get_integration
from homeassistant.setup import async_setup_component
from pytest_homeassistant_custom_component.common import MockConfigEntry, MockUser
from pytest_homeassistant_custom_component.test_util.aiohttp import AiohttpClientMocker

import custom_components.lia as lia
from custom_components.lia.const import CARD_URL, DOMAIN

from .conftest import BASE, calls

CARD_FILE = Path(lia.__file__).parent / "frontend" / "lia-card.js"


def test_the_card_ships_with_the_integration() -> None:
    assert CARD_FILE.is_file()


async def test_the_card_is_served_and_loaded_by_the_frontend(hass: HomeAssistant) -> None:
    assert await async_setup_component(hass, DOMAIN, {})

    (paths,) = hass.http.async_register_static_paths.await_args.args  # type: ignore[union-attr]
    (static,) = paths
    assert (static.url_path, static.path) == (CARD_URL, str(CARD_FILE))
    # Its address changes with each release: the browser's copy of the old card is not used.
    version = (await async_get_integration(hass, DOMAIN)).version
    assert version and f"{CARD_URL}?v={version}" in hass.data[DATA_EXTRA_MODULE_URL].urls


async def test_the_card_reads_the_person_s_conversations(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, init_integration: MockConfigEntry
) -> None:
    listed = [{"id": "lia-a", "title": "non", "updated_at": "2026-12-08T13:00:00+00:00"}]
    aioclient_mock.get(f"{BASE}/v1/conversations", json={"conversations": listed})
    connection = Mock(user=Mock(id="ha-user"))
    lia.ws_conversations(hass, connection, {"id": 1, "type": "lia/conversations"})
    await hass.async_block_till_done()
    connection.send_result.assert_called_once_with(1, {"conversations": listed})
    (call,) = calls(aioclient_mock, "GET", "/v1/conversations")
    assert call[1].query["user_id"] == "ha-user"


async def test_the_card_reads_a_conversation(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, init_integration: MockConfigEntry
) -> None:
    said = [{"role": "user", "content": "non", "display": []}]
    history = {"conversation_id": "lia-a", "messages": said}
    aioclient_mock.get(f"{BASE}/v1/history", json=history)
    connection = Mock(user=Mock(id="ha-user"))
    lia.ws_history(hass, connection, {"id": 1, "type": "lia/history"})
    lia.ws_history(hass, connection, {"id": 2, "type": "lia/history", "conversation_id": "lia-a"})
    await hass.async_block_till_done()
    connection.send_result.assert_any_call(1, history)
    first, second = calls(aioclient_mock, "GET", "/v1/history")
    assert dict(first[1].query) == {"user_id": "ha-user"}  # the person's last one
    assert dict(second[1].query) == {"user_id": "ha-user", "conversation_id": "lia-a"}


@pytest.mark.parametrize("loaded", [True, False])
async def test_the_card_gets_a_clean_error_while_lia_is_away(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
    init_integration: MockConfigEntry,
    hass_admin_user: MockUser,
    caplog: pytest.LogCaptureFixture,
    loaded: bool,
) -> None:
    """The card asks again every few seconds: an error it can read, no traceback in the log."""
    aioclient_mock.get(f"{BASE}/v1/history", status=503)
    if not loaded:
        assert await hass.config_entries.async_unload(init_integration.entry_id)
    sent: list[dict[str, Any]] = []
    connection = ActiveConnection(
        logging.getLogger("test"), hass, sent.append, hass_admin_user, Mock()
    )
    connection.async_handle({"id": 1, "type": "lia/history"})
    await hass.async_block_till_done()
    assert [m["error"]["code"] for m in sent] == ["home_assistant_error"]
    assert "Error handling message" in caplog.text and "Traceback" not in caplog.text
