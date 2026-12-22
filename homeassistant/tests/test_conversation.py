"""Conversation agent tests (Lia mocked)."""

from __future__ import annotations

from typing import Any

import pytest
import voluptuous as vol
from aiohttp import ServerDisconnectedError
from homeassistant.components import conversation
from homeassistant.core import Context, HomeAssistant, ServiceCall
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import intent
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_capture_events,
    async_mock_service,
)
from pytest_homeassistant_custom_component.test_util.aiohttp import AiohttpClientMocker

from custom_components.lia.const import CONF_LISTEN_AGAIN, texts

from .conftest import BASE, LLM_STATE, add_phone, calls, choose_phones

AGENT = "conversation.lia_assistant"


async def _converse(hass: HomeAssistant, text: str, language: str = "fr") -> intent.IntentResponse:
    result = await conversation.async_converse(
        hass, text, None, Context(), language=language, agent_id=AGENT
    )
    assert result.conversation_id
    return result.response


async def test_agent_registered(hass: HomeAssistant, init_integration: MockConfigEntry) -> None:
    """The agent exists and supports French and English."""
    assert hass.states.get(AGENT) is not None
    agent = conversation.async_get_agent(hass, AGENT)
    assert agent is not None
    assert agent.supported_languages == ["fr", "en"]


async def test_the_reply_is_spoken_and_its_servers_told(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, init_integration: MockConfigEntry
) -> None:
    """Lia's reply is spoken; ``lia_reply`` names the servers of the turn with the reply, for
    their integrations (this agent knows none of them)."""
    events = async_capture_events(hass, "lia_reply")
    answer = {"reply": "Tâche ajoutée.", "changed": True, "servers": ["planner"]}
    aioclient_mock.post(f"{BASE}/v1/conversation", json=answer)
    response = await _converse(hass, "message")
    assert response.response_type is intent.IntentResponseType.ACTION_DONE
    assert response.speech["plain"]["speech"] == "Tâche ajoutée."
    sent = calls(aioclient_mock, "POST", "/v1/conversation")[-1]
    # Assist's dialog (a ULID): no conversation, Lia continues the person's last one. Assist's
    # language: Lia says its own words in it.
    assert sent[2] == {"text": "message", "language": "fr"}
    assert sent[3]["Idempotency-Key"]
    assert [e.data for e in events] == [{"servers": ["planner"], "reply": answer}]


async def test_the_blocks_come_with_the_reply_for_lia_s_card(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, init_integration: MockConfigEntry
) -> None:
    """The blocks the services show travel in the reply itself (what ``conversation/process``
    sends, ``ConversationResult.as_dict``): Lia's card draws them under their answer."""
    block = {"element": "planner-preview", "title": "Aperçu", "text": "avant/après"}
    answer = {"reply": "D'accord ?", "servers": ["planner"], "display": [block]}
    aioclient_mock.post(f"{BASE}/v1/conversation", json=answer)
    result = await conversation.async_converse(
        hass, "message", None, Context(), language="fr", agent_id=AGENT
    )
    speech = result.as_dict()["response"]["speech"]["plain"]
    assert speech == {"speech": "D'accord ?", "extra_data": {"display": [block]}}


async def test_a_reply_without_server_fires_nothing(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, init_integration: MockConfigEntry
) -> None:
    """Claude unavailable: no server took part, no event."""
    events = async_capture_events(hass, "lia_reply")
    aioclient_mock.post(
        f"{BASE}/v1/conversation", json={"reply": "Indisponible.", "changed": False}
    )
    await _converse(hass, "message")
    assert events == []


async def test_a_dropped_connection_is_retried_once_with_the_same_key(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
    init_integration: MockConfigEntry,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A connection dropped before the reply is sent again once with the same idempotency key
    (Lia and the server then give back the reply kept with its effects)."""
    session = async_get_clientsession(hass)
    original = session._request
    sent: list[dict[str, Any]] = []

    async def disconnect_once(*args: Any, **kwargs: Any) -> Any:
        sent.append(kwargs)
        if len(sent) == 1:
            raise ServerDisconnectedError()
        return await original(*args, **kwargs)

    monkeypatch.setattr(session, "_request", disconnect_once)
    aioclient_mock.post(f"{BASE}/v1/conversation", json={"reply": "Confirmé", "changed": False})
    response = await _converse(hass, "oui")
    assert response.speech["plain"]["speech"] == "Confirmé"
    first, retry = sent
    assert first["headers"]["Idempotency-Key"] == retry["headers"]["Idempotency-Key"]
    assert first["json"] == retry["json"]


async def test_after_each_reply_the_voice_assistant_listens_again(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, init_integration: MockConfigEntry
) -> None:
    """Spoken to, the person can go on without the wake word, even when the reply asks nothing
    (Assist reopens the microphone only after a reply ending in « ? »)."""
    reply = {"reply": "Dis-moi quoi.", "changed": False}
    aioclient_mock.post(f"{BASE}/v1/conversation", json=reply)
    result = await conversation.async_converse(
        hass, "message", None, Context(), language="fr", agent_id=AGENT
    )
    assert result.continue_conversation


async def test_listening_again_can_be_turned_off(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, init_integration: MockConfigEntry
) -> None:
    """Off in the options: Assist decides, as for any agent (after a « ? » only)."""
    hass.config_entries.async_update_entry(init_integration, options={CONF_LISTEN_AGAIN: False})
    aioclient_mock.post(f"{BASE}/v1/conversation", json={"reply": "C'est fait.", "changed": False})
    result = await conversation.async_converse(
        hass, "message", None, Context(), language="fr", agent_id=AGENT
    )
    assert not result.continue_conversation


async def test_home_assistant_waits_as_long_as_lia_s_budget_allows(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
    mock_config_entry: MockConfigEntry,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Lia gives its budget of a message (``LIA_CONVERSATION_BUDGET_SECONDS``): a message waits
    it and 60 s, the review of the questions twice it and 120 s."""
    session = async_get_clientsession(hass)
    original = session._request
    waits: dict[str, float] = {}

    async def record(*args: Any, **kwargs: Any) -> Any:
        waits[str(args[1]).removeprefix(BASE)] = kwargs["timeout"].total
        return await original(*args, **kwargs)

    monkeypatch.setattr(session, "_request", record)
    aioclient_mock.get(f"{BASE}/v1/llm", json={**LLM_STATE, "budget_seconds": 30})
    aioclient_mock.post(f"{BASE}/v1/conversation", json={"reply": "Oui.", "changed": False})
    mock_config_entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(mock_config_entry.entry_id)
    await hass.async_block_till_done()
    await _converse(hass, "message")
    phone, _ = add_phone(hass, "A")
    choose_phones(hass, mock_config_entry, phone)
    await hass.async_block_till_done()
    hass.bus.async_fire("lia_inbox")
    await hass.async_block_till_done()
    assert (waits["/v1/conversation"], waits["/v1/inbox"]) == (90, 180)


async def test_after_an_error_the_voice_assistant_stops_listening(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, init_integration: MockConfigEntry
) -> None:
    """Lia unavailable: listening again would only fail again."""
    aioclient_mock.post(f"{BASE}/v1/conversation", status=503)
    result = await conversation.async_converse(
        hass, "message", None, Context(), language="fr", agent_id=AGENT
    )
    assert not result.continue_conversation


async def test_not_understood(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, init_integration: MockConfigEntry
) -> None:
    """An empty reply gets a clear sentence instead of silence."""
    aioclient_mock.post(f"{BASE}/v1/conversation", json={"reply": "", "changed": False})
    response = await _converse(hass, "blabla")
    assert response.speech["plain"]["speech"] == "Désolé, Lia n'a pas compris cette demande."


@pytest.mark.parametrize(
    ("status", "language", "expected"),
    [
        (401, "en", "The Lia token was rejected"),
        (500, "en", "Lia could not answer right now"),
        (500, "de", "Lia could not answer right now"),
        (503, "fr", "Lia ne peut pas répondre pour le moment"),
    ],
)
async def test_errors(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
    init_integration: MockConfigEntry,
    status: int,
    language: str,
    expected: str,
) -> None:
    """Failures produce an error response, never an invented answer."""
    aioclient_mock.post(f"{BASE}/v1/conversation", status=status)
    response = await _converse(hass, "x", language=language)
    assert response.response_type is intent.IntentResponseType.ERROR
    assert response.speech["plain"]["speech"].startswith(expected)


@pytest.mark.parametrize(
    ("language", "expected"),
    [(None, "en"), ("fr", "fr"), ("fr-BE", "fr"), ("EN-us", "en"), ("de", "en"), ("frr", "en")],
)
def test_the_integration_s_own_words_in_a_language(language: str | None, expected: str) -> None:
    """Those of its first part, else English, as Home Assistant does."""
    assert texts(language) == texts(expected)
    assert texts("fr") != texts("en")


async def test_error_details_not_spoken(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
    init_integration: MockConfigEntry,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Error details and internal URLs are logged, never spoken."""
    aioclient_mock.post(
        f"{BASE}/v1/conversation", status=422, json={"detail": f"boom at {BASE}/internal"}
    )
    response = await _converse(hass, "x", language="en")
    speech = response.speech["plain"]["speech"]
    assert response.response_type is intent.IntentResponseType.ERROR
    assert "lia:8000" not in speech and "422" not in speech and "boom" not in speech
    assert "boom" in caplog.text


async def test_the_conversation_of_lia_s_card_is_sent(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, init_integration: MockConfigEntry
) -> None:
    """Lia's card names its conversation (``lia-``): Lia answers in it."""
    aioclient_mock.post(f"{BASE}/v1/conversation", json={"reply": "Oui."})
    result = await conversation.async_converse(
        hass, "message", "lia-0a1b", Context(), language="fr", agent_id=AGENT
    )
    assert result.conversation_id == "lia-0a1b"
    sent = calls(aioclient_mock, "POST", "/v1/conversation")[-1]
    assert sent[2] == {"text": "message", "conversation_id": "lia-0a1b", "language": "fr"}


async def test_the_person_speaking_is_sent(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, init_integration: MockConfigEntry
) -> None:
    """The Home Assistant user of the message goes to Lia (``user_id``): each person continues
    their own conversation, never another's. Without one, none is sent (see above)."""
    aioclient_mock.post(f"{BASE}/v1/conversation", json={"reply": "Oui."})
    await conversation.async_converse(
        hass, "message", None, Context(user_id="u2"), language="fr", agent_id=AGENT
    )
    sent = calls(aioclient_mock, "POST", "/v1/conversation")[-1]
    assert sent[2] == {"text": "message", "user_id": "u2", "language": "fr"}


async def test_the_notifications_go_to_the_phone_once_in_the_app_format(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, phone: list[ServiceCall]
) -> None:
    """Sent once each to the chosen phone (``notify.mobile_app_<name>``), in the Companion App's
    format. The subject is the ``group`` and the ``tag`` unless the server gives them (a
    notification replaces the previous one of its subject); the rest of ``data`` goes as it is;
    a malformed entry is skipped."""
    note = {"title": "Rappel", "message": "Pars à 7 h 40", "sujet": "routine", "urgence": "info"}
    live = {
        "message": "Séance déplacée",
        "sujet": "tempo",
        "urgence": "urgent",
        "data": {
            "tag": "tempo_live",
            "group": "tempo-live",
            "url": "/lia",
            "push": {"sound": "default", "interruption-level": "critical"},
            "actions": [{"action": "URI", "title": "Voir", "uri": "/tempo"}],
        },
    }
    answer = {
        "reply": "Rappel noté.",
        "servers": ["planner"],
        "notify": [note, {"message": "sans sujet"}, {**note, "data": "x"}, live],
    }
    aioclient_mock.post(f"{BASE}/v1/conversation", json=answer)
    await _converse(hass, "Rappelle-moi de partir")
    await hass.async_block_till_done()
    routine = {"group": "routine", "tag": "routine", "push": {"interruption-level": "passive"}}
    assert [call.data for call in phone] == [
        {"title": "Rappel", "message": "Pars à 7 h 40", "data": routine},
        {"title": "Rappel", "message": "Pars à 7 h 40", "data": routine},
        {
            "message": "Séance déplacée",
            "data": live["data"]
            | {"push": {"sound": "default", "interruption-level": "time-sensitive"}},
        },
    ]


@pytest.mark.parametrize(
    ("urgence", "level"),
    [
        ("info", "passive"),
        ("important", "active"),
        ("urgent", "time-sensitive"),
        (None, "active"),
        ("fort", "active"),
    ],
)
async def test_the_urgency_becomes_the_interruption_level(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
    phone: list[ServiceCall],
    urgence: str | None,
    level: str,
) -> None:
    """The message's own importance; none or an unknown one is ``important``. No rule of a
    home (night, a cap): a phone that relays to others may apply its own."""
    note = {"message": "Pars", "sujet": "routine"} | ({"urgence": urgence} if urgence else {})
    aioclient_mock.post(f"{BASE}/v1/conversation", json={"reply": "Noté.", "notify": [note]})
    await _converse(hass, "Rappelle-moi")
    assert [call.data["data"]["push"] for call in phone] == [{"interruption-level": level}]


async def test_each_chosen_phone_gets_them(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, init_integration: MockConfigEntry
) -> None:
    """The options are read at each sending: no reload after choosing the phones."""
    (first, to_first), (second, to_second) = add_phone(hass, "A"), add_phone(hass, "B b")
    _, to_other = add_phone(hass, "Other")
    choose_phones(hass, init_integration, first, second)
    answer = {"reply": "Noté.", "notify": [{"message": "Pars", "sujet": "routine"}]}
    aioclient_mock.post(f"{BASE}/v1/conversation", json=answer)
    await _converse(hass, "Rappelle-moi")
    assert (len(to_first), len(to_second), len(to_other)) == (1, 1, 0)


@pytest.mark.parametrize("chosen", [None, "deleted"], ids=["none", "deleted"])
async def test_without_a_phone_nothing_is_sent(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
    init_integration: MockConfigEntry,
    caplog: pytest.LogCaptureFixture,
    chosen: str | None,
) -> None:
    """No fallback (``notify.notify`` reaches every phone): a line in the log, the reply
    spoken."""
    everyone = async_mock_service(hass, "notify", "notify")
    if chosen:
        choose_phones(hass, init_integration, chosen)
    answer = {"reply": "Rappel noté.", "notify": [{"message": "Pars", "sujet": "routine"}]}
    aioclient_mock.post(f"{BASE}/v1/conversation", json=answer)
    response = await _converse(hass, "Rappelle-moi")
    assert response.speech["plain"]["speech"] == "Rappel noté."
    assert everyone == [] and "no phone" in caplog.text


@pytest.mark.parametrize("refusing", [False, True], ids=["missing", "refuses the format"])
async def test_a_phone_that_fails_loses_its_notification_never_the_reply(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
    init_integration: MockConfigEntry,
    refusing: bool,
) -> None:
    """A phone without its notify service, or one that refuses ``data``: logged; the other
    phones still get it and the reply is spoken."""
    broken = dr.async_get(hass).async_get_or_create(
        config_entry_id=init_integration.entry_id, identifiers={("x", "broken")}, name="Broken"
    )
    if refusing:
        async_mock_service(hass, "notify", "mobile_app_broken", schema=vol.Schema({"message": str}))
    working, sent = add_phone(hass, "Working")
    choose_phones(hass, init_integration, broken.id, working)
    answer = {"reply": "Rappel noté.", "notify": [{"message": "Pars", "sujet": "routine"}]}
    aioclient_mock.post(f"{BASE}/v1/conversation", json=answer)
    response = await _converse(hass, "Rappelle-moi")
    assert response.speech["plain"]["speech"] == "Rappel noté."
    assert len(sent) == 1
