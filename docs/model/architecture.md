# Architectural model

## Modules

Two programs, which meet only at Lia's HTTP API ([api.md](../api.md)):

| Program | Module | Role |
|---|---|---|
| Home Assistant integration (`custom_components/lia`) | `conversation` | The Assist agent: one message to Lia, the reply spoken. |
| | `questions` | Asks Lia to review the services' questions; says a button pressed to Lia. |
| | `notifications` | Sends a reply's notifications to the phones chosen; keeps the buttons of each thread. |
| | `api` | Client of Lia's HTTP API. |
| Lia server (`lia/src/lia`) | `app` | The HTTP API. |
| | `loop` | The conversation loop: budget, order of the calls, end of the turn. |
| | `server` | Client of the MCP servers. |
| | `claude` | Claude as the loop's model. |
| | `store` | Lia's SQLite database ([data.md](data.md)). |

## Deployment

Where each part runs, and what it talks to.

```mermaid
flowchart TB
    phones["Phones: Companion App"]
    subgraph ha["Home Assistant"]
        assist["Assist: dialog, voice, Lia's card"]
        integration["Lia integration"]
        services["Services' integrations"]
    end
    subgraph host["Docker host"]
        lia["Container ghcr.io/mtx26/lia:X.Y.Z, port 8000"]
        volume[("Volume /data: lia.sqlite3")]
        mcps["Services' MCP servers, such as Tempo"]
    end
    claudeapi["Claude API"]

    assist --> integration
    integration -- "notify.mobile_app_*" --> phones
    phones -- "button pressed" --> integration
    integration -- "event lia_reply" --> services
    services -- "event lia_inbox" --> integration
    integration -- "HTTP, token lia_ha_token" --> lia
    lia --- volume
    lia -- "MCP over HTTP" --> mcps
    lia -- "HTTPS" --> claudeapi
```

Run one replica: the lock of a person's messages is in memory. Settings and secrets:
[configuration.md](../configuration.md).
