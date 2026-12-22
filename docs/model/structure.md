# Structural model

## The turn

How the loop runs a message without knowing Claude or the MCP servers: it talks to a
`ChatModel` and a `TurnPort`. The same loop runs a review, where `OneCallServer` makes each
plain call in its own connection.

```mermaid
classDiagram
    %% sync: classes
    class ToolLoopAssistant {
        +reply(turn, history)
    }
    class ChatModel {
        <<interface>>
        +step(conversation, seconds)
    }
    class TurnPort {
        <<interface>>
        +act(call, calls, answer)
        +finish(text, said)
        +abort(reason)
    }
    class Message {
        +servers
        +changed
    }
    class ServerTurn
    class PlainServer {
        <<interface>>
        +call(name, arguments)
    }
    class ServerSession {
        +tools()
        +start(text, conversation_id, user_id, key, tools)
        +review(item, tools)
    }
    class OneCallServer

    ToolLoopAssistant --> "1" ChatModel
    ToolLoopAssistant ..> TurnPort : reply()
    ClaudeChat ..|> ChatModel
    Message ..|> TurnPort
    ServerTurn ..|> TurnPort
    Message --> "0..1" ServerTurn : lead
    Message --> "*" PlainServer : plain tools
    ServerSession ..|> PlainServer
    OneCallServer ..|> PlainServer
    ServerSession ..> ServerTurn : «create»
```

`ServerTurn` is the leading server's turn; Lia sends its state back with each call. The
integration's classes are thin wrappers around Home Assistant's: see the module table in
[architecture.md](architecture.md#modules).
