# Architectural model

## Components

The repository holds two programs: the Home Assistant integration (`custom_components/lia`) and
the Lia server (`lia/src/lia`). They meet only at Lia's HTTP API, so each can be released on
its own. An arrow is a dependency: the module uses the one it points to. `const` and `texts`,
used by nearly every module of their side, are left out.

```mermaid
flowchart LR
    subgraph integration["custom_components/lia (Home Assistant integration)"]
        card["frontend/lia-card.js"]
        init["#95;#95;init#95;#95;"]
        conversation["conversation"]
        questions["questions"]
        notifications["notifications"]
        config_flow["config_flow"]
        api["api"]
    end
    subgraph server["lia/src/lia (Lia server)"]
        main["#95;#95;main#95;#95;"]
        app["app"]
        loop["loop"]
        mcp["server"]
        claude["claude"]
        store["store"]
        config["config"]
        import_history["import_history"]
    end

    card -. "WebSocket lia/conversations, lia/history" .-> init
    card -. "conversation/process" .-> conversation
    init -.-> questions
    init -.-> notifications
    conversation -.-> notifications
    questions -.-> notifications
    init -.-> api
    conversation -.-> api
    questions -.-> api
    config_flow -.-> api
    api -. "HTTP /v1/*" .-> app
    main -.-> app
    app -.-> loop
    app -.-> mcp
    app -.-> claude
    app -.-> store
    app -.-> config
    claude -.-> mcp
    claude -.-> loop
    mcp -.-> loop
    config -.-> store
    import_history -.-> store
    import_history -.-> config
```

| Module | Role |
|---|---|
| `conversation` | The Assist agent: one message to Lia, the reply spoken. |
| `questions` | Asks Lia to review the services' questions; says a button pressed to Lia. |
| `notifications` | Sends the notifications of a reply to the phones chosen; keeps the buttons of each thread. |
| `api` | Client of Lia's HTTP API. |
| `app` | The HTTP API: one message, the reviews, the history, the model. |
| `loop` | The conversation loop: budget, order of the calls, end of the turn. Knows no server and no model. |
| `server` | Client of the MCP servers: their tools, the leading server's turn, plain calls. |
| `claude` | Claude as the model of the loop. |
| `store` | Lia's SQLite database ([data.md](data.md)). |

`loop` depends on nothing but `texts`: the server and the model plug into it through two
interfaces ([structure.md](structure.md#the-model-and-the-loop)).

## Deployment

Lia runs as one container next to Home Assistant. Each service keeps its own MCP server; Lia
holds no service's rule. The secrets come from Docker secrets, never from the image.

```mermaid
flowchart TB
    phones["Phones: Companion App"]
    subgraph ha["Home Assistant"]
        assist["Assist: dialog, voice, Lia's card"]
        integration["Lia integration"]
        services["Services' integrations"]
        hamcp["Model Context Protocol Server: /api/mcp/assist"]
    end
    subgraph host["Docker host"]
        secrets["Docker secrets lia_*"]
        subgraph container["Container lia"]
            lia["ghcr.io/mtx26/lia:X.Y.Z: python -m lia, port 8000"]
        end
        volume[("Volume /data: lia.sqlite3")]
        mcps["Services' MCP servers, such as Tempo /mcp"]
    end
    claudeapi["Claude API"]

    integration -- "notify.mobile_app_*" --> phones
    phones -- "mobile_app_notification_action" --> integration
    assist --> integration
    integration -- "event lia_reply" --> services
    services -- "event lia_inbox" --> integration
    integration -- "HTTP, Bearer lia_ha_token" --> lia
    secrets -.-> lia
    lia --- volume
    lia -- "MCP over HTTP, Bearer lia_#lt;name#gt;_token" --> mcps
    lia -- "MCP, optional" --> hamcp
    lia -- "HTTPS, lia_anthropic_api_key" --> claudeapi
```

| Node | What runs there | Setting |
|---|---|---|
| Home Assistant | The integration, installed with HACS (`vX.Y.Z` releases). | URL of Lia and `lia_ha_token` ([home-assistant.md](../home-assistant.md)). |
| Docker host | One replica of Lia: the lock of a person's messages is in memory. | `LIA_*` and secrets ([configuration.md](../configuration.md)). |
| Services' MCP servers | Any server in `LIA_SERVERS`; the first that serves the turn tools leads. | [servers.md](../servers.md) |
| Home Assistant's MCP server | The devices exposed to Assist, as one more server. | [configuration.md](../configuration.md#home-assistants-devices) |
