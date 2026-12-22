# Data model

## Lia's database

`LIA_DATA_DIR/lia.sqlite3`, written by `store.py`. A person is a `scope` (`user:` and the Home
Assistant user id); a conversation is the messages of a scope with the same `conversation`.

```mermaid
classDiagram
    %% sync: sqlite
    class message
    <<table>> message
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
```

| Data | Written | Read |
|---|---|---|
| `message` | A pair (person, reply) after each reply; imported history. Deleted after `LIA_RETENTION_DAYS`. | The last messages for the model; the card's conversations. |
| `setting` `llm_model` | The model chosen in Home Assistant (`PUT /v1/llm`). | Each message. |

## Home Assistant's storage

| Data | Where | Content |
|---|---|---|
| Config entry | `.storage/core.config_entries` | `data`: `url`, `api_token`, `verify_ssl`. `options`: `notify_devices`, `listen_again`. |
| Kept buttons | `.storage/lia.buttons` | The last notification with buttons of each Lia thread, at most 100, so that a press still answers after a restart. |

Nothing else is kept: a notification lives only in the reply that caused it, and a review keeps
nothing.
