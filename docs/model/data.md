# Data model

Two places outlive a message: Lia's SQLite database, and the Home Assistant storage of the
integration. Nothing else is kept. The notifications live only in the reply that caused them,
a review keeps nothing, and the reply of an idempotency key is kept by the leading server, not
by Lia.

## Lia's database

`LIA_DATA_DIR/lia.sqlite3` (a volume on `/data`), written by `store.py`. A person is a scope
(`user:<Home Assistant user id>`, `user:` alone without a user). A conversation is the messages
of one scope with the same `conversation`: no table of its own, so a conversation is gone with
its last message.

```mermaid
classDiagram
    class message
    <<table>> message
    message : rowid INTEGER {PK, implicit}
    message : scope TEXT {not null}
    message : conversation TEXT
    message : role TEXT {not null, user or assistant}
    message : content TEXT {not null}
    message : display TEXT [0..1]
    message : created_at TEXT {not null}
    class setting
    <<table>> setting
    setting : key TEXT {PK}
    setting : value TEXT {not null}
    note for message "index message_conversation (scope, conversation, created_at)"
```

| Column or row | Meaning |
|---|---|
| `conversation` | `lia-` and hexadecimal (the card's, or a new one), or a service's thread such as `lia-tempo-<id>`. |
| `role`, `content` | A message of the person, then the reply, stored as a pair. |
| `display` | The blocks of a reply, as JSON. |
| `created_at` | ISO 8601, UTC. Messages older than `LIA_RETENTION_DAYS` are deleted. |
| `setting` `llm_model` | The only key: the Claude model chosen in Home Assistant. None: `LIA_LLM_MODEL`. |

| Who | Writes | Reads |
|---|---|---|
| `POST /v1/conversation` | A pair after each reply (not when Claude is unavailable). The purge. | The person's last conversation, and its last `LIA_HISTORY_MESSAGES` pairs for the model. |
| `GET /v1/conversations`, `GET /v1/history` | Nothing. | The person's conversations and their messages, for Lia's card. |
| `PUT /v1/llm` | `llm_model`. | |
| `python -m lia.import_history` | Imported messages, into the person's last conversation ([import-history.md](../import-history.md)). | |
| Start of Lia | The purge, and the migration of messages kept before conversations existed. | |

The message time is not unique: two messages of a pair share it, so the order inside a pair
comes from `rowid`.

## Home Assistant's storage

The integration keeps its config entry (`.storage/core.config_entries`), and in
`.storage/lia.buttons` (a `Store`, version 1) the last notification with buttons of each Lia
thread, so that a press still answers after a restart. `Note` is a notification as
`notifications.py` keeps it.

```mermaid
classDiagram
    class LiaConfigEntry
    <<ConfigEntry>> LiaConfigEntry
    LiaConfigEntry : data.url str
    LiaConfigEntry : data.api_token str
    LiaConfigEntry : data.verify_ssl bool
    LiaConfigEntry : options.notify_devices list~str~ [0..1]
    LiaConfigEntry : options.listen_again bool = true
    class Buttons
    <<Store>> Buttons
    class Note
    Note : thread str {unique}
    Note : message str
    Note : sujet str
    Note : title str [0..1]
    Note : urgence str [0..1]
    Note : data dict
    Note : elsewhere bool [0..1]
    Buttons "1" *-- "0..100" Note : notes
```

| Data | Written by | Read by |
|---|---|---|
| `data` | The config flow; the reauthentication changes `api_token`. | Setup: the client of Lia. |
| `options.notify_devices` | The options flow: the `mobile_app` devices chosen. | Each notification; no phone, no review. |
| `options.listen_again` | The options flow (default: on). | The agent: Assist opens the microphone again. |
| `Note` | A notification sent with buttons, or the service `lia.buttons`. The oldest threads past 100 are dropped. | A press: the thread's buttons. A press of a button from elsewhere uses it up. |

The Claude model is not in the options: the options flow reads and writes it at Lia
(`GET` and `PUT /v1/llm`).
