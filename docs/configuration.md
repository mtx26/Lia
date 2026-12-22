# Settings (reference)

The Lia server reads environment variables `LIA_*` and Docker secrets in `/run/secrets`. It
refuses to start when a required value is missing or out of bounds. The Home Assistant
integration has its own options: the phones to notify, the Claude model and listening again
after each reply ([home-assistant.md](home-assistant.md#setup-and-options)).

## Variables

| Variable | Default | Meaning |
|---|---|---|
| `LIA_SERVERS` | required | The MCP servers, in order, as JSON: `{"tempo": "http://api:8000/mcp"}`. A name is a lowercase identifier, never `ha` (`lia_ha_token` is Home Assistant's token to Lia). The first server that serves the turn tools leads a turn ([servers.md](servers.md)). |
| `LIA_CALL_TIMEOUT_SECONDS` | `120` | Longest single call to a server. A call may compute for a while, such as a re-plan. |
| `LIA_REVIEW_TOOLS` | empty | Tools of the non-leading servers that a review may use, separated by commas. Empty: none. List only reads that import no untrusted text. Never coachbox's `check_mail`. |
| `LIA_CONVERSATION_BUDGET_SECONDS` | `90` | Wall-clock budget of a message, from its arrival, and of a review: no new model call once spent, and a model call still running then stops. Also the time after which one `POST /v1/inbox` starts no new review. Above 5. Home Assistant reads it from `GET /v1/llm` and waits this budget plus 60 s for a message (Lia answers 5 s before), twice it plus 120 s for the reviews. |
| `LIA_ASSISTANT_NAME` | `Lia` | Name the assistant gives itself, in the default prompt. |
| `LIA_SYSTEM_PROMPT` | the default prompt | Who the assistant is and how it speaks, replacing `Tu es <name>, l'assistant de la maison. Ne te présente pas à chaque réponse.` How it works with the services is always added after it (including: between midnight and the morning, it asks which day « demain » means), then their instructions. |
| `LIA_SYSTEM_PROMPT_FILE` | none | `LIA_SYSTEM_PROMPT` read from this file, such as a Docker config. Not with `LIA_SYSTEM_PROMPT`. |
| `LIA_HISTORY_MESSAGES` | `40` | Last messages of the conversation, each with its answer, given back to the model. `0`: none. |
| `LIA_RETENTION_DAYS` | `30` | Messages older than this are deleted. At least 1. |
| `LIA_LLM_MODEL` | `claude-opus-5-5` | Claude model used until one is chosen in Home Assistant. |
| `LIA_LLM_EFFORT` | `medium` | Claude's effort: `low`, `medium`, `high`, `xhigh` or `max`. More reasons better, costs more and takes longer. |
| `LIA_LLM_MAX_TOKENS` | `16000` | Room for the reasoning and the answer of one model call. A call that reaches it interrupts the turn. |
| `LIA_DATA_DIR` | `/data` | Directory of Lia's SQLite database. Mount a volume there. |

## Secrets

| Secret | Meaning |
|---|---|
| `lia_ha_token` | Bearer token Home Assistant sends. The integration asks for it. |
| `lia_<name>_token` | Lia's token at the server `<name>` of `LIA_SERVERS`. One per server. |
| `lia_anthropic_api_key` | Key of the [Claude API](https://platform.claude.com/settings/keys). Without it, Lia answers that Claude is unavailable. |

## Example

```yaml
environment:
  LIA_SERVERS: '{"tempo": "http://api:8000/mcp", "moodlebox": "http://moodlebox:8000/mcp"}'
  LIA_REVIEW_TOOLS: moodle_deadlines
secrets:
  - lia_ha_token
  - lia_tempo_token
  - lia_moodlebox_token
  - lia_anthropic_api_key
```

Reviews may call `moodle_deadlines` from moodlebox: a read of the person's deadlines.

Run one replica only. Lia allows one message at a time per person with a lock in memory.

## Language

No setting. What Lia says itself is in French or English:

| Text | Language |
|---|---|
| The server's reply when Claude is unavailable or a turn cannot finish | The message's `language`, Assist's ([api.md](api.md#post-v1conversation)). |
| The agent's errors | Assist's language. |
| Lia's own words in a notification: its « Reply » button, its title when Lia cannot answer | Home Assistant's language (Settings → System → General). |
| Lia's card | The person's language (their profile). |

The first part of the language counts (`fr` of `fr-BE`). Another language gets English, as Home
Assistant does. A message without `language`, from an integration that does not send it yet,
gets French, as before.

The prompt (`LIA_SYSTEM_PROMPT`) and the services' replies are not translated. A home in another
language writes its own prompt.

## Home Assistant's devices

Home Assistant serves MCP itself (integration *Model Context Protocol Server*). Its Assist API
controls the entities exposed to Assist: turn on or off, set a light, press a button, run an
exposed script. Its tools never change Home Assistant's configuration: those belong to its
« Home Assistant » API, for administrators only.

| Setting | Value |
|---|---|
| Server | `"homeassistant": "http://<home assistant>:8123/api/mcp/assist"`. This path serves the write tools even when the integration's « Read only » option is on: that option applies to `/api/mcp` only. |
| Token | `lia_homeassistant_token`: a long-lived token of a Home Assistant user of its own, not an administrator. Check it before deploying: with a login attempts threshold, Home Assistant bans an address after a few refused tokens. |
| What Lia may command | The entities exposed to Assist (Settings → Voice assistants → Expose). Expose no camera, person or administration entity, and no lock, cover, alarm panel, valve or siren: a text the model reads (an agenda entry, an e-mail) could ask for them. Turn off « Expose new entities ». |

Keep these tools out of `LIA_REVIEW_TOOLS`: a review has no person who asked for them.
