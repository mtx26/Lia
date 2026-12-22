# Software model of Lia

Lia is a conversational assistant for Home Assistant's Assist, powered by Claude, that uses the
home's services through their MCP servers. This model is for whoever changes Lia, or writes a
service or an integration that works with it: it shows the parts, how they talk, and what they
keep. It leaves out what each service decides: that belongs to the service.

| Model | 4+1 view | Diagrams |
|---|---|---|
| Architectural | Development, physical | [Components](architecture.md#components), [deployment](architecture.md#deployment) |
| Structural | Logical | [model and loop](structure.md#the-model-and-the-loop), [turn over the MCP servers](structure.md#the-turn-over-the-mcp-servers), [Home Assistant integration](structure.md#home-assistant-integration) |
| Dynamic | Process, scenarios (+1) | [Use cases](behaviour.md#use-cases), [a message](behaviour.md#a-message), [the services' questions](behaviour.md#the-services-questions), [reviews requested](behaviour.md#reviews-requested-in-home-assistant) |
| Data | (persistent data) | [Lia's database](data.md#lias-database), [Home Assistant's storage](data.md#home-assistants-storage) |

The views follow Philippe Kruchten's 4+1 model:

- Architectural model: development view (modules and their dependencies) and physical view
  (containers, Home Assistant, external systems).
- Structural model: logical view (the main classes of the code).
- Dynamic model: process view (sequences, states) and scenarios (use cases and their
  specifications).
- Data model: what outlives a message (tables, Home Assistant's storage).

The names in the diagrams are those of the code: a class, a tool, an event or a table drawn
here exists under that name.
