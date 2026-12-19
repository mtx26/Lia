# maison

**Lia**, the home's conversational assistant, and the Home Assistant integration that brings it
into Assist. Lia holds the conversation with Gemini (Vertex AI) and uses the services of the home
(such as [Tempo](https://github.com/mtx26/Tempo), the planner, and
[coachbox](https://github.com/mtx26/coachbox), the coach's e-mails) through their MCP servers.

This repository contains no secret and no personal value. It publishes Lia's image
(`ghcr.io/mtx26/lia`, one for each `lia-vX.Y.Z` tag) and the integration (a `vX.Y.Z` release);
the deployment of the home's services is not described here.

## Contents

- [Repository layout](#repository-layout)
- [Lia](#lia)
- [Checks](#checks)

## Repository layout

| Path | Content |
|---|---|
| [`lia/`](lia) | Lia, the conversational assistant: its Python project, tests and image. |
| [`custom_components/lia/`](custom_components/lia), [`hacs.json`](hacs.json) | Home Assistant integration (HACS) that brings Lia into Assist. |
| [`homeassistant/`](homeassistant) | Test project of that integration (pytest, Ruff, mypy). |

## Lia

Lia is the home's conversational assistant: it holds the conversation with Gemini (Vertex AI)
for Home Assistant's Assist and uses the services of the home through their MCP servers. It
knows none of them: each service brings its instructions, tools and rules through its MCP
server, and its own Home Assistant integration. Tempo is the first (its server for Lia: Tempo's
ARCHITECTURE.md §2). Lia is the home's only conversation: Tempo gives the rules, tools and
confirmations but calls no model itself ([Tempo#32](https://github.com/mtx26/Tempo/issues/32)).

- **API for Home Assistant** (port 8000, bearer token `lia_ha_token`): `POST /v1/conversation`
  (`text`, `conversation_id`, `user_id`; header `Idempotency-Key`, relayed to the server that
  leads the turn, which keeps the reply with its effects: same key, same reply; another message,
  409), `GET` / `PUT /v1/llm` (Gemini model), `GET /v1/conversations?user_id=` (the person's
  conversations, the last one used first: `id`, `title`, `updated_at`),
  `GET /v1/history?user_id=&conversation_id=` (every message of one, a reply with its `display`;
  the person's last one without `conversation_id`), `GET /health`. The reply is the server's, with
  `servers` (the servers of the turn) and `display`: blocks to show beside the text, from the
  servers (the leading server's reply `display`, a plain result's `_meta` `lia/display`), each
  `{"element", "title", "text", "data", "actions", "server"}`; Lia's card draws a block with the
  element a service's integration defines (else its `text`), and an action says its words in the
  conversation. `notify`: the notifications of the turn (the leading server's reply `notify`, a
  plain result's `_meta` `lia/notify`), each `{"message", "sujet", "title", "urgence", "data"}`
  (`urgence`: `info`, `important` or `urgent`), sent by Home Assistant (below); the servers
  decide what to notify, such as a reminder the person confirmed. A notification exists only in
  the reply of the turn that caused it (never in the history): it is sent once.
  Gemini unavailable: the reply says so, nothing is changed.
  Server unreachable: 503.
  `POST /v1/inbox`: the servers' questions, each reviewed without a person; the reply is
  `{"notify": [...]}` (see [docs/inbox.md](docs/inbox.md)).
- **A message**: Lia connects to every server of `LIA_SERVERS` and gives the model their
  instructions (one section per server when there are several) and their tools (a tool name
  already served by an earlier server is left out); a server out of reach is skipped and named to
  the model (all out of reach: 503). The first server that serves the turn's tools (marked
  `lia/protocol`) leads the turn: Lia starts it (`start_turn`), the model reads the prompt it
  writes, its tools run through the turn it keeps (`_meta` `lia/turn`), and it ends the turn with
  the model's text (`end_turn`) or an interruption (`interrupt_turn`), writing the reply; another
  server with these tools is left out. The tools of the other servers are plain calls (a result's
  `_meta` `lia/changed`: something changed). Without a leading server, Lia writes the reply (the
  model's text). Tools marked `lia/first` run first; a budget of 90 s without a new model call,
  an answer cut or empty, ends the turn. One message at a time per person (a lock in memory: one
  replica).
  `changed`: the leading server's reply says so, or a plain call did (its `_meta` `lia/changed`).
  Known limits with several servers (failures are rare: not handled, the owner's choice of 08/12):
  a failure after a plain call says nothing was changed although the plain server may have changed
  something; a network failure of any server during the message ends the whole message (503);
  servers are connected one after another, each within `LIA_CALL_TIMEOUT_SECONDS`; plain calls
  carry no user.
- **State** (SQLite in `LIA_DATA_DIR`, `/data` in the image): the conversations of each person
  (Home Assistant user), like a chatbot (the owner's requests of 08/12): several per person, each
  named after its first message and kept with its messages (a reply with its blocks). A message
  names its conversation (`conversation_id`, `lia-` and hexadecimal, made by Lia's card); without
  one (Assist's dialog, voice), it continues the person's last conversation (none yet: a new
  one). The last 40 messages of the conversation, each with its answer, are given back to the
  model; messages older than 30 days are deleted (at start and with each message), a
  conversation with its last one. The conversation is also the thread at the server: a request
  waiting for an answer is answered in the conversation where it was asked, not in another (the
  owner's choice of 08/12). Without a Home Assistant user (a voice satellite), one shared set of
  conversations, and the server's default user. Lia 0.1.3 turns the single memory of each person
  kept before into their first conversation (at start, once; a request then waiting at Tempo, in
  the former thread `lia`, is no longer answerable: ask it again). An earlier history can be
  imported once into the person's last conversation (`python -m lia.import_history <user id>`,
  JSON lines on standard input; `""` for the shared memory). The model chosen (logged, not
  audited).
- **Settings** (`LIA_*`, secrets in `/run/secrets`): `lia_ha_token`; `LIA_SERVERS`, JSON
  `{"name": "MCP endpoint URL"}`, in order, each with its token in the secret
  `lia_<name>_token`; `LIA_CALL_TIMEOUT_SECONDS` (120, one call to a server);
  `LIA_REVIEW_TOOLS` (the other servers' tools a review may use, comma-separated, default
  `moodle_deadlines`); `LIA_LLM_MODEL` (default `gemini-3.5-flash`, chosen by the model bench
  of 08/12),
  `LIA_VERTEX_PROJECT_ID`, `LIA_VERTEX_REGION`, `lia_gcp_credentials` (service-account key).
- **Checks** (from `lia/`): `uv run ruff format --check .`, `uv run ruff check .`,
  `uv run mypy src tests`, `uv run pytest`. The tests against a real Tempo
  (`tests/test_with_tempo.py`: its package, PostgreSQL, its MCP server over HTTP, the model
  scripted; the only place Tempo appears, as the first server) run with `LIA_TEST_DATABASE_URL`
  (a PostgreSQL where a database can be created); skipped otherwise.

### Home Assistant integration

The integration `lia` (HACS, this repository as a custom repository) adds a conversation agent
« Lia » to Assist. Its configuration asks Lia's URL and token (`lia_ha_token`); it checks them
with `GET /v1/llm` and asks the token again when Lia refuses it. Each message goes to
`POST /v1/conversation` with an idempotency key (one retry on a dropped connection, same key).
After each reply it fires the event `lia_reply` (`servers`: the servers of the turn; `reply`: Lia's
response): the integration of each service acts on its own, such as Tempo's, which refreshes its
entities after a change or a preview. The notifications of the reply (`notify`) are sent through
`script.notifier`, the home's single notification gateway (it applies the night silence, the
iOS interruption level and the grouping by `sujet`; it never deduplicates): once each, since a
reply is received once (the retry after a dropped connection only reads a reply the first
attempt never received). A malformed one is skipped and a missing gateway only logged: the
reply is still spoken. The options choose the Gemini model
(`PUT /v1/llm`). No button, service or form changes data: the conversation stays the only way.
The servers' questions: on the event `lia_inbox` and once Home Assistant has started, the
integration calls `POST /v1/inbox` (one call at a time) and sends the notifications. A button
of a notification in a Lia thread says its title, or the text typed, to Lia in that thread, in
the name of the person who pressed it ([docs/notification-buttons.md](docs/notification-buttons.md)).
Assist cannot show a question as a separate message, so questions go by notification
([docs/questions-in-assist.md](docs/questions-in-assist.md)).
Lia's card (`custom:lia-card`) holds the person's conversations, like a chatbot (Lia 0.1.3 or
later): a list (websocket `lia/conversations`), a « Nouvelle » button, and every message of the
open conversation with its blocks (websocket `lia/history`), since Assist's dialog shows none. It
opens the conversation named by the page's address (`?conversation=<id>`, the link of a
notification such as Tempo's for a change to confirm), else the last one used. A message still
being answered stays shown, with its answer when it comes, when the card is recreated on the
same page (a change of page). The agent sends
Lia the conversation of the card (an id `lia-…`); Assist's dialog (a new ULID each time) sends
none and continues the person's last conversation.
To use it, choose « Lia » as the conversation agent of the Assist pipeline.
Its versions are the `vX.Y.Z` releases of this repository (the CI publishes one for each
`vX.Y.Z` tag equal to the `version` of `custom_components/lia/manifest.json`): HACS shows and
offers them instead of a commit. The `lia-vX.Y.Z` tags are those of Lia's image.

The integration also serves Lia's card, loaded on every dashboard (`/lia_static/lia-card.js`, no
resource to declare): « Lia » in the card picker (*Add card*), or `type: custom:lia-card`
(options `title` and `agent_id`, by default `conversation.lia_assistant`, also in the card's
visual editor). Alone in a *Panel* view (for example a « Lia » dashboard), it takes the
screen's height: its messages scroll inside it, the last one shown, and the field stays at the
bottom. It holds the conversation with Lia's agent (`conversation/process`);
the display blocks of a reply come with it (the speech's `extra_data.display`). Each block is
drawn by the element its service's integration defines (`element`, such as Tempo's
`tempo-plan-preview`), else as its title and text; its actions are buttons that say their words
(`say`) in the conversation, only those of the last reply enabled. Tempo's integration no
longer has an agent of its own ([Tempo#32](https://github.com/mtx26/Tempo/issues/32)).
Checks (from `homeassistant/`, Linux): `uv run ruff format --check . ../custom_components/lia`,
`uv run ruff check . ../custom_components/lia`, `uv run mypy`, `uv run pytest`.

## Checks

The CI ([`.github/workflows/ci.yml`](.github/workflows/ci.yml)) runs, on each push to `main`,
pull request and manual run, the checks of Lia (`lia/`) and of its Home Assistant integration
(above), hassfest and the HACS validation; it publishes Lia's image for a `lia-vX.Y.Z` tag and the
integration's release for a `vX.Y.Z` tag.
