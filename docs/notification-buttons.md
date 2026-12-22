# Questions and buttons in Home Assistant (reference)

The Lia integration delivers the servers' questions to the phone and turns a button press
into a message to Lia. The server side is in [inbox.md](inbox.md).

## When Lia reviews the questions

| Trigger | What the integration does |
|---|---|
| Event `lia_inbox` (fired by a service's integration while it has questions) | `POST /v1/inbox` |
| Home Assistant has started (or the entry is loaded after the start) | `POST /v1/inbox` once |

With no phone chosen, there is no call: the questions wait in the servers. One call runs at a
time. Events during a call cause exactly one more call after it. The call
waits twice Lia's budget plus 120 s (300 s by default): the notifications exist only in its
response. If Lia fails, nothing is sent
and the questions wait in the servers for the next event.

Each entry of the response is sent to the phones chosen as written, except its buttons (below).
The format sent is in [home-assistant.md](home-assistant.md#notifications).

## Buttons

A notification gets buttons when its `data.tag` names a Lia thread (`lia-…`, such as
`lia-tempo-<id>`). The server writes them in `data.actions`:

| Server writes | Meaning | Said to Lia on press |
|---|---|---|
| `{"title": "Examen"}` | A fixed answer | The title: `Examen` |
| `{"title": "Répondre", "behavior": "textInput"}` | A free answer | The text typed (nothing typed: nothing said) |
| `{"action": "URI", …}` or any other action not starting with `LIA_` | Not an answer | Nothing (left as it is) |

The integration sets each answer's `action` to `LIA_<nonce>_<index>_<thread>`, for example
`LIA_0a1b2c3d_1_lia-tempo-q1`. The nonce is new for each notification. The integration keeps the
last notification of each thread (Home Assistant storage `lia.buttons`, the last 100 threads), so
a press still works after a restart.

A button of an older notification says nothing: its nonce no longer matches. Such a notification
can stay on a phone that was offline. Its buttons may have changed since.

The notification's own text is never said to Lia. It may quote imported content, such as an
agenda title, that must not speak in the person's name.

## A press

| Step | Detail |
|---|---|
| Event | `mobile_app_notification_action` with an action `LIA_<nonce>_<index>_<thread>` |
| Message | `POST /v1/conversation` with the said text, `conversation_id` = the thread, `user_id` = the Home Assistant user who pressed, `language` = Home Assistant's |
| Answer | A choice of the question is applied by the service at once, without Claude. Any other text is an ordinary message to Lia |
| Second tap during the answer | Ignored |
| `lia_reply` | Fired as for any reply, so the service's integration refreshes |
| Reply with a notification for the thread | Sent: it replaces the question (same tag) |
| Reply without one | Lia's reply is sent instead, with the same tag and subject. Its buttons are the words its display blocks say (`actions[].say`, such as « oui » and « non »), then « Reply » (« Répondre » in French: [configuration.md](configuration.md#language)) |
| Lia or Claude fails | The notification is sent again with its text and buttons, under the title « Lia could not answer right now. Please try again later. » (in Home Assistant's language) |

Each press gives exactly one notification, which replaces the previous one of the thread.

The whole flow, from the inbox to the press, is drawn in [questions.md](questions.md).
