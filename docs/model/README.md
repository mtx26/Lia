# Software model of Lia

What Lia is made of, how a message and a question flow, and what it keeps: for whoever changes
Lia or writes a service for it. The views follow Kruchten's 4+1 model.

| Model | 4+1 view | Content |
|---|---|---|
| [Architectural](architecture.md) | Development, physical | Modules, deployment. |
| [Structural](structure.md) | Logical | The classes of a turn. |
| [Dynamic](behaviour.md) | Process, scenarios (+1) | Use cases, the sequences of a message and of the questions. |
| [Data](data.md) | Persistent data | Lia's SQLite tables, Home Assistant's storage. |

The names in the diagrams are those of the code. The test `lia/tests/test_model_sync.py` keeps
them in sync: the classes and calls drawn exist, the tables drawn are the database's, and every
diagram renders.
