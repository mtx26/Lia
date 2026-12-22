# Lia

[![Marketplace | HACS: custom repository](https://img.shields.io/badge/Marketplace%20%7C%20HACS-custom%20repository-41BDF5.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=mtx26&repository=Lia&category=integration)
[![Release](https://img.shields.io/github/v/release/mtx26/Lia)](https://github.com/mtx26/Lia/releases/latest)
[![CI](https://github.com/mtx26/Lia/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/mtx26/Lia/actions/workflows/ci.yml?query=branch%3Amain)
[![Home Assistant 2026.2+](https://img.shields.io/badge/Home%20Assistant-2026.2%2B-41BDF5.svg)](https://www.home-assistant.io/)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

**Lia** is a conversational assistant for Home Assistant's Assist, powered by Claude (Claude
API). It reaches your self-hosted services, such as [Tempo](https://github.com/mtx26/Tempo)
(the planner), through their MCP servers. Lia knows none of them in advance: each service brings
its own instructions, tools and rules.

## Features

- **Assist conversation agent**: talk to Lia by text or voice, or in Lia's card.
- **Any MCP service**: add a server to `LIA_SERVERS`; no code change in Lia.
- **Questions on the phone**: a service's questions arrive as one notification with buttons;
  one press answers.
- **Conversations and memory** kept in Lia's own database.

## Repository layout

| Path | Content |
|---|---|
| [`lia/`](lia) | The Lia server: Python project, tests, Docker image. |
| [`custom_components/lia/`](custom_components/lia) | The Home Assistant integration: Assist agent, card, notifications. |
| [`homeassistant/`](homeassistant) | Test project of the integration. |

The repository holds no secret and no personal value.

## Requirements

- Home Assistant 2026.2 or newer.
- A Docker host for the Lia server.
- A [Claude API](https://platform.claude.com/settings/keys) key.

## Install

[![Open your Home Assistant instance and open this repository in HACS.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=mtx26&repository=Lia&category=integration)
[![Open your Home Assistant instance and start setting up Lia.](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=lia)

1. Run the server image `ghcr.io/mtx26/lia:<version>` (port 8000, a volume on `/data`).
   Pin a released version, never `latest`.
2. Install the integration with HACS (first button). Its versions are this repository's
   `vX.Y.Z` releases.

## Configure

1. Give the server its MCP servers and secrets ([settings](docs/configuration.md)).
2. Add the integration in Home Assistant (second button). Give Lia's URL and the token
   `lia_ha_token`.
3. Choose « Lia » as the conversation agent of the Assist pipeline.

## Use

- Talk to Lia in Assist, by voice, or in Lia's card (`type: custom:lia-card`).
- A service's questions reach the phone as one notification with buttons. One press answers
  ([how questions work](docs/questions.md)).
- The integration's options choose the phones that get Lia's notifications (none: nothing is
  sent) and the Claude model.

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
| [Software model](docs/model/README.md) | Model |

## Support

Report bugs and ask questions in [GitHub issues](https://github.com/mtx26/Lia/issues).

## License

[MIT](LICENSE)
