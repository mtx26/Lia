"""Conversation agent tests (Lia mocked)."""

from __future__ import annotations

from typing import Any

import pytest
import voluptuous as vol
from aiohttp import ServerDisconnectedError
from homeassistant.components import conversation
from homeassistant.core import Context, HomeAssistant
from homeassistant.helpers import intent
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_capture_events,
    async_mock_service,
)
from pytest_homeassistant_custom_component.test_util.aiohttp import AiohttpClientMocker

from custom_components.lia.const import CONF_NOTIFY_SERVICE

from .conftest import BASE, calls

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
    # Assist's dialog (a ULID): no conversation, Lia continues the person's last one.
    assert sent[2] == {"text": "message"}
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
    assert sent[2] == {"text": "message", "conversation_id": "lia-0a1b"}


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
    assert sent[2] == {"text": "message", "user_id": "u2"}


async def test_the_notifications_go_to_notify_notify_once_in_the_app_format(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, init_integration: MockConfigEntry
) -> None:
    """No service chosen: ``notify.notify``, once each, in the Companion App's format. The
    subject is the ``group`` and the ``tag`` unless the server gives them (as the home's former
    gateway did: a ``tag`` keeps replacing the previous notification of its subject); the rest of
    ``data`` goes as it is; a malformed entry is skipped."""
    sent = async_mock_service(hass, "notify", "notify")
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
    assert [call.data for call in sent] == [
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
    init_integration: MockConfigEntry,
    urgence: str | None,
    level: str,
) -> None:
    """The daytime levels of the home's former gateway; none or an unknown one is
    ``important``, its default. Night is the chosen notify service's business, never Lia's."""
    sent = async_mock_service(hass, "notify", "notify")
    note = {"message": "Pars", "sujet": "routine"} | ({"urgence": urgence} if urgence else {})
    aioclient_mock.post(f"{BASE}/v1/conversation", json={"reply": "Noté.", "notify": [note]})
    await _converse(hass, "Rappelle-moi")
    assert [call.data["data"]["push"] for call in sent] == [{"interruption-level": level}]


async def test_the_chosen_notify_service_gets_them(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, init_integration: MockConfigEntry
) -> None:
    """The integration's option, read at each sending: no reload after choosing it."""
    default = async_mock_service(hass, "notify", "notify")
    chosen = async_mock_service(hass, "notify", "intermediary")
    hass.config_entries.async_update_entry(
        init_integration, options={CONF_NOTIFY_SERVICE: "notify.intermediary"}
    )
    answer = {"reply": "Noté.", "notify": [{"message": "Pars", "sujet": "routine"}]}
    aioclient_mock.post(f"{BASE}/v1/conversation", json=answer)
    await _converse(hass, "Rappelle-moi")
    assert (len(default), len(chosen)) == (0, 1)


@pytest.mark.parametrize("refusing", [False, True], ids=["missing", "refuses the format"])
async def test_without_a_working_notify_service_the_reply_is_still_spoken(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
    init_integration: MockConfigEntry,
    refusing: bool,
) -> None:
    """No ``notify.notify``, or one that refuses ``data`` (as ``notify.send_message`` does):
    the notification is lost (logged), never the reply."""
    if refusing:
        async_mock_service(hass, "notify", "notify", schema=vol.Schema({"message": str}))
    answer = {"reply": "Rappel noté.", "notify": [{"message": "Pars", "sujet": "routine"}]}
    aioclient_mock.post(f"{BASE}/v1/conversation", json=answer)
    response = await _converse(hass, "Rappelle-moi")
    assert response.speech["plain"]["speech"] == "Rappel noté."
