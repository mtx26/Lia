"""Shared fixtures for Lia tests (Lia's HTTP API is always mocked)."""

from __future__ import annotations

from typing import Any
from unittest.mock import AsyncMock, Mock

import pytest
from homeassistant.components.frontend import DATA_EXTRA_MODULE_URL, UrlManager
from homeassistant.const import CONF_API_TOKEN, CONF_URL, CONF_VERIFY_SSL
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.helpers import device_registry as dr
from homeassistant.setup import async_setup_component
from homeassistant.util import slugify
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_mock_service
from pytest_homeassistant_custom_component.test_util.aiohttp import AiohttpClientMocker

from custom_components.lia.const import CONF_NOTIFY_DEVICES, DOMAIN

BASE = "http://lia:8000"
TOKEN = "super-secret-token"
LLM_STATE: dict[str, Any] = {
    "enabled": True,
    "model": "claude-opus-5-5",
    "default": "claude-opus-5-5",
    "models": ["claude-sonnet-5-5", "claude-opus-5-5"],
}


def calls(aioclient_mock: AiohttpClientMocker, method: str, path: str) -> list[tuple[Any, ...]]:
    """Return the recorded calls for a method and exact path."""
    return [
        call
        for call in aioclient_mock.mock_calls
        if call[0].lower() == method.lower() and call[1].path == path
    ]


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations: None) -> None:
    """Enable loading custom integrations in all tests."""


@pytest.fixture(autouse=True)
async def core_components(hass: HomeAssistant) -> None:
    """Set up the core component (always loaded in a real instance; conversation needs it).

    The frontend and its HTTP server are taken as loaded (the test environment has no frontend
    build): the card's registration is recorded on ``hass.http`` and the frontend's module list.
    """
    assert await async_setup_component(hass, "homeassistant", {})
    hass.config.components.update({"frontend", "http"})
    hass.http = Mock(async_register_static_paths=AsyncMock())
    hass.data[DATA_EXTRA_MODULE_URL] = UrlManager(lambda *_: None, [])


@pytest.fixture(autouse=True)
def empty_inbox(aioclient_mock: AiohttpClientMocker) -> None:
    """Lia has no question by default: the integration reviews them once started (a test that
    needs questions clears the mocks first; the first match wins)."""
    aioclient_mock.post(f"{BASE}/v1/inbox", json={"notify": []})


@pytest.fixture
def mock_config_entry() -> MockConfigEntry:
    """Return a Lia config entry."""
    return MockConfigEntry(
        domain=DOMAIN,
        title="Lia",
        unique_id=BASE,
        data={CONF_URL: BASE, CONF_API_TOKEN: TOKEN, CONF_VERIFY_SSL: True},
    )


@pytest.fixture
async def init_integration(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, mock_config_entry: MockConfigEntry
) -> MockConfigEntry:
    """Set up the integration with Lia mocked."""
    aioclient_mock.get(f"{BASE}/v1/llm", json=LLM_STATE)
    mock_config_entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(mock_config_entry.entry_id)
    await hass.async_block_till_done()
    return mock_config_entry


def add_phone(hass: HomeAssistant, name: str) -> tuple[str, list[ServiceCall]]:
    """A phone of the Companion App (a ``mobile_app`` device): its device id and the calls of
    its service ``notify.mobile_app_<name>``."""
    entry = MockConfigEntry(domain="mobile_app", title=name)
    entry.add_to_hass(hass)
    device = dr.async_get(hass).async_get_or_create(
        config_entry_id=entry.entry_id, identifiers={("mobile_app", name)}, name=name
    )
    return device.id, async_mock_service(hass, "notify", slugify(f"mobile_app_{name}"))


def choose_phones(hass: HomeAssistant, entry: MockConfigEntry, *devices: str) -> None:
    """The phones chosen in Lia's options."""
    hass.config_entries.async_update_entry(entry, options={CONF_NOTIFY_DEVICES: list(devices)})


@pytest.fixture
def phone(hass: HomeAssistant, init_integration: MockConfigEntry) -> list[ServiceCall]:
    """One phone chosen in Lia's options: the calls of its notify service."""
    device, sent = add_phone(hass, "Phone")
    choose_phones(hass, init_integration, device)
    return sent
