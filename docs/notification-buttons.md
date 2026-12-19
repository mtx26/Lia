# Questions and buttons in Home Assistant (reference)

The Lia integration delivers the servers' questions to the phone and turns a button press
into a message to Lia. The server side is in [inbox.md](inbox.md).

## When Lia reviews the questions

| Trigger | What the integration does |
|---|---|
| Event `lia_inbox` (fired by a service's integration while it has questions) | `POST /v1/inbox` |
| Home Assistant has started (or the entry is loaded after the start) | `POST /v1/inbox` once |

One call runs at a time. Events during a call cause exactly one more call after it. The call
waits up to 300 s: the notifications exist only in its response. If Lia fails, nothing is sent
and the questions wait in the servers for the next event.

Each entry of the response goes through `script.notifier` unchanged, except its buttons (below).

## Buttons

A notification gets buttons when its `data.tag` names a Lia thread (`lia-…`, such as
`lia-tempo-<id>`). The server writes them in `data.actions`:

| Server writes | Meaning | Said to Lia on press |
|---|---|---|
| `{"title": "Examen"}` | A fixed answer | The title: `Examen` |
| `{"title": "Répondre", "behavior": "textInput"}` | A free answer | The text typed (nothing typed: nothing said) |
| `{"action": "URI", …}` or any other action not starting with `LIA_` | Not an answer | Nothing (left as it is) |

The integration sets each answer's `action` to `LIA_<index>_<thread>`, for example
`LIA_1_lia-tempo-q1`. It keeps the titles of the last notification of each thread (Home
Assistant storage `lia.buttons`, the last 100 threads), so a press still works after a restart.

The notification's own text is never said to Lia. It may quote imported content, such as an
agenda title, that must not speak in the person's name.

## A press

| Step | Detail |
|---|---|
| Event | `mobile_app_notification_action` with an action `LIA_<index>_<thread>` |
| Message | `POST /v1/conversation` with the said text, `conversation_id` = the thread, `user_id` = the Home Assistant user who pressed |
| Second tap during the answer | Ignored |
| `lia_reply` | Fired as for any reply, so the service's integration refreshes |
| Reply with a notification for the thread | Sent: it replaces the question (same tag) |
| Reply without one | Lia's reply is sent instead, with the same tag and subject, and a « Répondre » button |
| Lia fails | « Lia ne peut pas répondre pour le moment. Réponds-lui dans sa carte. », same tag |

Each press gives exactly one notification, which replaces the previous one of the thread.

```mermaid
sequenceDiagram
    actor Person
    participant Phone
    participant HA as Home Assistant (Lia integration)
    participant Lia
    participant Tempo
    Phone->>HA: mobile_app_notification_action LIA_1_lia-tempo-q1
    HA->>HA: title of button 1 in thread lia-tempo-q1
    HA->>Lia: POST /v1/conversation "Cours normal", lia-tempo-q1, user
    Lia->>Tempo: turn in thread lia-tempo-q1, answer_question
    Tempo-->>Lia: reply, notify (tag lia-tempo-q1)
    Lia-->>HA: reply, notify
    HA->>HA: lia_reply
    HA->>Phone: script.notifier, tag lia-tempo-q1 (replaces the question)
    Note over Person,Phone: One notification per press
```
