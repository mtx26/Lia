# Lia — instructions for agents

- Lia carries the conversation and knows no service in advance: each MCP server of
  `LIA_SERVERS` brings its own instructions, tools and rules
  ([docs/servers.md](docs/servers.md)). Never copy a service's business rules into Lia
  (planning belongs to the planner, cameras to the camera service): Lia goes through the
  service's MCP tools, and a rule changes in the service's repository.
- Lia is meant to be used and adapted by others. A choice specific to one home (delay,
  threshold, address) is a setting with a default value, documented in
  [docs/configuration.md](docs/configuration.md), never hard-coded. No setting for a
  hypothetical need.
- Two projects: the server in `lia/`, the Home Assistant integration in
  `custom_components/lia/` with its tests in `homeassistant/`. Their checks and their two
  release tags: [docs/development.md](docs/development.md).
- The integration follows Home Assistant's own practices: the
  [Integration Quality Scale rules](https://developers.home-assistant.io/docs/core/integration-quality-scale/rules)
  and the integration file structure.
- Docs are in English. The integration's French and English strings (`translations/`) stay in
  sync. No secret and no personal value in the repository.
