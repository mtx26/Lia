# Home Assistant integration and card (reference)

The integration `lia` adds the conversation agent « Lia » to Assist, serves Lia's card and
delivers Lia's notifications. HACS installs it from this repository's `vX.Y.Z` releases.

## Setup and options

| Step | Detail |
|---|---|
| Configuration | Lia's URL and token (`lia_ha_token`). Checked with `GET /v1/llm`. |
| Token refused later | Home Assistant asks for it again, at the first call refused. |
| Options | The phones to notify ([below](#notifications)), the Claude model (`PUT /v1/llm`) and listening again (`listen_again`, [below](#agent)). |

No button, service or form changes a service's data. The conversation is the only way.

## Agent

| Behaviour | Detail |
|---|---|
| Each message | `POST /v1/conversation` with an idempotency key and Assist's language. One retry on a dropped connection, same key. Waits Lia's budget (`budget_seconds` of `GET /v1/llm`, read at start and with the options) plus 60 s: 150 s by default. Lia answers 5 s before. |
| Conversation | The card's id (`lia-…`). Assist's dialog sends none, so Lia continues the person's last conversation. |
| Listening again | After each reply (not after an error), a voice assistant opens the microphone again, without the wake word: Assist alone would do it only after a « ? ». Option `listen_again`, on by default; off, Assist decides. |
| After each reply | Fires `lia_reply` with `servers` (the servers of the turn) and `reply` (Lia's response). Each service's integration acts on its own, such as Tempo's, which refreshes its entities. |
| Notifications of the reply | Sent to the phones chosen, once each. |

## Notifications

The options choose one or more phones of the Companion App (`notify_devices`: `mobile_app`
devices). Each gets every notification from its service `notify.mobile_app_<name>`. With no
phone, nothing is sent, not even to `notify.notify`, which reaches every phone: each notification
is logged, and the questions are not reviewed, so they wait in their servers.

Lia applies no rule of a home, such as quiet nights. A home that has some can register a relay
as a phone of the Companion App, which applies them and forwards: it is chosen like a phone.

Each entry the servers write (`{"message", "sujet", "title", "urgence", "data"}`,
[api.md](api.md)) is sent in the Companion App's format:

| Sent | Value |
|---|---|
| `title`, `message` | The entry's. |
| `data` | The entry's `data` (`url`, `actions`…), with the three keys below. |
| `data.group` | The entry's `data.group`, else `sujet`. |
| `data.tag` | The entry's `data.tag`, else `sujet`: a notification replaces the previous one of its subject. |
| `data.push.interruption-level` | From `urgence`, replacing any level in `data.push`. |

A server clears a notification with the Companion App's own message: `message`
`clear_notification` and the notification's `data.tag`.

| `urgence` | `interruption-level` | On an iPhone |
|---|---|---|
| `info` | `passive` | No sound, no lit screen. |
| `important`, missing or unknown | `active` | The usual sound. |
| `urgent` | `time-sensitive` | Sound, also through a Focus that allows it. |

| Case | What happens |
|---|---|
| Entry without `message` or `sujet` | Skipped and logged. |
| A phone's service missing, failing or refusing the format | Logged. The other phones still get it. The reply is still spoken. |
| `data.tag` is a Lia thread (`lia-…`) | Its buttons become `LIA_` actions ([notification-buttons.md](notification-buttons.md)). |

Nothing removes duplicates: each subject must have one sender.

## Events

| Event | Direction | Meaning |
|---|---|---|
| `lia_reply` | fired | After each reply, with `servers` and `reply`. |
| `lia_inbox` | listened | A service has questions: the integration calls `POST /v1/inbox`. Also once Home Assistant has started. |
| `mobile_app_notification_action` | listened | A press on a `LIA_` button: said to Lia in the thread. |

## Service action

`lia.buttons` gives the buttons of another integration's notification the actions that answer in
a Lia thread, and returns them. It changes no data: a press is said to Lia like any other
([notification-buttons.md](notification-buttons.md#buttons-on-another-integrations-notification)).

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
| Conversations | A list (websocket `lia/conversations`) and a button for a new one. |
| Words | In the person's language: French or English ([configuration.md](configuration.md#language)). |
| Messages | Every message of the open conversation with its blocks (websocket `lia/history`). Assist's dialog shows none. |
| Which conversation opens | The one in the page address (`?conversation=<id>`, the link of a notification), else the last one used. |
| Lia away when the card opens | The card says so and tries again every 10 s. |
| A message being answered | Stays shown, with its answer when it comes, when the card is recreated on the same page. |
| Blocks | Drawn by the element their service's integration defines (`element`, such as Tempo's `tempo-plan-preview`), else as title and text. |
| Block actions | Buttons that say their words (`say`) in the conversation. Only those of the last reply are enabled. |
| Alone in a *Panel* view | Takes the screen's height. Messages scroll inside, the field stays at the bottom. |
