# HTTP API (reference)

The Lia server listens on port 8000. Every endpoint except `/health` needs the header
`Authorization: Bearer <lia_ha_token>`. A missing or wrong token gives `401`.

| Endpoint | Purpose |
|---|---|
| `POST /v1/conversation` | One message from a person. |
| `POST /v1/inbox` | Review the servers' questions ([inbox.md](inbox.md)). |
| `GET /v1/conversations?user_id=` | The person's conversations. |
| `GET /v1/history?user_id=&conversation_id=` | Every message of one conversation. |
| `GET /v1/llm`, `PUT /v1/llm` | The Claude model in use. |
| `GET /health` | `{"status": "ok"}`, no token. |

## POST /v1/conversation

Body, no other field allowed:

| Field | Required | Meaning |
|---|---|---|
| `text` | yes | The person's words. |
| `conversation_id` | no | The conversation, up to 100 characters. Without it: the person's last conversation (never a question's thread), or a new one. |
| `user_id` | no | The Home Assistant user. Without it: one shared set of conversations and the server's default user. |
| `language` | no | Assist's language, such as `fr` or `en-US`, up to 35 characters. What Lia says itself is in it ([configuration.md](configuration.md#language)). |

Header `Idempotency-Key` (optional) goes to the leading server, which keeps the reply with its
effects. The same key gives the same reply. The same key with another message gives `409`.

The reply is the leading server's, or Lia's when no server leads. Lia adds:

| Field | Meaning |
|---|---|
| `reply` | The text to speak. |
| `changed` | `true` when a server changed something. |
| `status` | `completed` or `interrupted`. |
| `servers` | The servers of the turn, the leading one first. Home Assistant tells their integrations. |
| `display` | Blocks to show beside the text: `{"element", "title", "text", "data", "actions", "server"}`. |
| `notify` | Notifications to send: `{"message", "sujet", "title", "urgence", "data"}`. `urgence` is `info`, `important` or `urgent`. Home Assistant sends them in the Companion App's format ([home-assistant.md](home-assistant.md#notifications)). |

A notification exists only in the reply of the turn that caused it, never in the history. So
it is sent once.

| Case | Response |
|---|---|
| Claude unavailable | `200`, `status: interrupted`, `error: llm_unavailable` ([below](#when-claude-is-unavailable)). |
| Home Assistant about to give up (5 s before the budget plus 60 s) | `200`, `status: interrupted`, `error: out_of_time`. The reply says that the last action's outcome is unknown. The leading server's turn is left unfinished, nothing is kept in the history. `servers`, `display` and `notify`: those of the turn so far. |
| Idempotency key reused for another message | `409`. |
| No server reachable | `503`. |

### When Claude is unavailable

The reply says that the request cannot be handled for now, and why. Lia does not end the
leading server's turn and keeps nothing of the message in the history. The rest depends on the
plain calls made before the failure:

| Plain calls | Reply |
|---|---|
| None changed anything | `changed: false`. The reply says that nothing changed. No `servers`, `display` or `notify`. |
| One changed something | `changed: true`. The reply says that part of the request is done. `servers`: the leading server if any, then the servers called. `display` and `notify`: those of the plain calls. |

## GET /v1/conversations

`{"conversations": [{"id", "title", "updated_at"}]}`, the last one used first. The title is the
conversation's first message.

## GET /v1/history

`{"conversation_id", "messages": [{"role", "content", "display"}]}`, oldest first. Without
`conversation_id`: the person's last conversation (none yet: `null` and no message).

## GET and PUT /v1/llm

`GET` returns `{"enabled", "model", "default", "models", "budget_seconds"}`. The project's models
are listed at most once an hour. `budget_seconds` is `LIA_CONVERSATION_BUDGET_SECONDS`: Home
Assistant sets how long it waits from it.

`PUT` takes `{"model": "<name>"}`, or `{"model": null}` for the default. Lia first probes the
model with one short request.

| Case | Response |
|---|---|
| No Claude API key | `409`. |
| Model unknown or not reachable | `422`. |
