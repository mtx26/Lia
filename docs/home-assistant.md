# Home Assistant integration and card (reference)

The integration `lia` adds the conversation agent « Lia » to Assist, serves Lia's card and
delivers Lia's notifications. HACS installs it from this repository's `vX.Y.Z` releases.

## Setup and options

| Step | Detail |
|---|---|
| Configuration | Lia's URL and token (`lia_ha_token`). Checked with `GET /v1/llm`. |
| Token refused later | Home Assistant asks for it again. |
| Options | The Claude model (`PUT /v1/llm`). |

No button, service or form changes a service's data. The conversation is the only way.

## Agent

| Behaviour | Detail |
|---|---|
| Each message | `POST /v1/conversation` with an idempotency key. One retry on a dropped connection, same key. Waits up to 150 s. |
| Conversation | The card's id (`lia-…`). Assist's dialog sends none, so Lia continues the person's last conversation. |
| Listening again | After each reply (not after an error), a voice assistant opens the microphone again, without the wake word: Assist alone would do it only after a « ? ». |
| After each reply | Fires `lia_reply` with `servers` (the servers of the turn) and `reply` (Lia's response). Each service's integration acts on its own, such as Tempo's, which refreshes its entities. |
| Notifications of the reply | Sent through `script.notifier`, once each. |

## Notifications

Every notification goes through `script.notifier`, the home's single gateway. The gateway
applies the night silence, the iOS interruption level and the grouping by `sujet`. It never
removes duplicates.

| Case | What happens |
|---|---|
| Entry without `message` or `sujet` | Skipped and logged. |
| Gateway missing or failing | Logged. The reply is still spoken. |
| `data.tag` is a Lia thread (`lia-…`) | Its buttons become `LIA_` actions ([notification-buttons.md](notification-buttons.md)). |

## Events

| Event | Direction | Meaning |
|---|---|---|
| `lia_reply` | fired | After each reply, with `servers` and `reply`. |
| `lia_inbox` | listened | A service has questions: the integration calls `POST /v1/inbox`. Also once Home Assistant has started. |
| `mobile_app_notification_action` | listened | A press on a `LIA_` button: said to Lia in the thread. |

Details of the questions: [questions.md](questions.md).

## Card

Lia's card is `custom:lia-card`. The integration serves it on every dashboard
(`/lia_static/lia-card.js`): no resource to declare.

| Option | Default | Meaning |
|---|---|---|
| `title` | `Lia` | Title of the card. |
| `agent_id` | `conversation.lia_assistant` | Conversation agent to talk to. |

| Behaviour | Detail |
|---|---|
| Conversations | A list (websocket `lia/conversations`) and a « Nouvelle » button. |
| Messages | Every message of the open conversation with its blocks (websocket `lia/history`). Assist's dialog shows none. |
| Which conversation opens | The one in the page address (`?conversation=<id>`, the link of a notification), else the last one used. |
| A message being answered | Stays shown, with its answer when it comes, when the card is recreated on the same page. |
| Blocks | Drawn by the element their service's integration defines (`element`, such as Tempo's `tempo-plan-preview`), else as title and text. |
| Block actions | Buttons that say their words (`say`) in the conversation. Only those of the last reply are enabled. |
| Alone in a *Panel* view | Takes the screen's height. Messages scroll inside, the field stays at the bottom. |
