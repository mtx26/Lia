# maison

[![Open your Home Assistant instance and open this repository in HACS.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=mtx26&repository=maison&category=integration)
[![Open your Home Assistant instance and start setting up Lia.](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=lia)

**Lia** is the home's conversational assistant. It talks with Claude (Claude API) for Home
Assistant's Assist. It uses the home's services, such as [Tempo](https://github.com/mtx26/Tempo)
(the planner), through their MCP servers. Lia knows none of them: each service brings its own
instructions, tools and rules.

This repository holds:

| Path | Content |
|---|---|
| [`lia/`](lia) | The Lia server: Python project, tests, Docker image. |
| [`custom_components/lia/`](custom_components/lia) | The Home Assistant integration: Assist agent, card, notifications. |
| [`homeassistant/`](homeassistant) | Test project of the integration. |

It holds no secret and no personal value. The home's deployment lives elsewhere.

## Install

1. Run the server image `ghcr.io/mtx26/lia:<version>` (port 8000, a volume on `/data`).
   Pin a released version, never `latest`.
2. Install the integration with HACS (first button above). Its versions are this repository's
   `vX.Y.Z` releases.

## Configure

1. Give the server its MCP servers and secrets ([settings](docs/configuration.md)).
2. Add the integration in Home Assistant (second button above). Give Lia's URL and the token
   `lia_ha_token`.
3. Choose « Lia » as the conversation agent of the Assist pipeline.

## Use

- Talk to Lia in Assist, by voice, or in Lia's card (`type: custom:lia-card`).
- A service's questions reach the phone as one notification with buttons. One press answers
  ([how questions work](docs/questions.md)).
- The integration's options choose the notify service that receives Lia's notifications
  (`notify.notify` by default) and the Claude model.

## Documentation

| Topic | Type |
|---|---|
| [How Lia handles the services' questions](docs/questions.md) | Explanation |
| [Why a question is not asked in Assist](docs/questions-in-assist.md) | Explanation |
| [Conversations and memory](docs/conversations.md) | Explanation |
| [Settings](docs/configuration.md) | Reference |
| [HTTP API](docs/api.md) | Reference |
| [Protocol for MCP servers](docs/servers.md) | Reference |
| [Questions inbox](docs/inbox.md) | Reference |
| [Home Assistant integration and card](docs/home-assistant.md) | Reference |
| [Notification buttons](docs/notification-buttons.md) | Reference |
| [Import an earlier history](docs/import-history.md) | How-to |
| [Develop, test and release](docs/development.md) | How-to |
