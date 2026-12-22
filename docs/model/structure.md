# Structural model

The main classes of the Lia server and of the Home Assistant integration. Settings and plain
records (`Settings`, `Reply`, which is a `dict`) are left out; the stored data is in
[data.md](data.md). A `-` marks a private member: a leading `_` in the code.

## The model and the loop

The loop knows neither Claude nor the MCP servers: it talks to a `ChatModel` and a `TurnPort`.
So the same loop runs a person's message and a review without a person, and the tests replace
both with fakes.

```mermaid
classDiagram
    class ToolLoopAssistant {
        -first: frozenset~str~
        -budget: float
        -language: str
        +reply(turn: TurnPort, history) Reply
    }
    class ChatModel {
        <<interface>>
        +open(history, text) conversation
        +step(conversation, seconds: float) ModelTurn
        +add_results(conversation, results)
    }
    class ClaudeChat {
        -model: str
        -effort: str
        -max_tokens: int
    }
    class ClaudeConversation {
        +messages: list
        +model: str
    }
    class ModelTurn {
        +text: str
        +refused: bool
        +truncated: bool
    }
    class ToolCall {
        +id: str
        +name: str
        +arguments: dict
    }
    class TurnPort {
        <<interface>>
        +prompt() str
        +act(call: ToolCall, calls: int, answer: int) dict
        +ended() bool
        +finish(text: str, said: list) Reply
        +abort(reason: str) Reply
    }
    class Tools {
        +instructions: str
        +tools: list
        +first: frozenset~str~
        +leads: bool
    }

    ToolLoopAssistant --> "1" ChatModel : model
    ToolLoopAssistant ..> TurnPort : reply()
    ClaudeChat ..|> ChatModel
    ClaudeChat ..> ClaudeConversation : «create» open()
    ClaudeChat ..> Tools : instructions and tools
    ChatModel ..> ModelTurn : step()
    ModelTurn *-- "*" ToolCall : calls
    TurnPort ..> ToolCall : act()
```

## The turn over the MCP servers

`Message` is the turn of one message across every server: the leading server's turn, when a
server leads, and the plain tools of the others. A review uses the same class, with
`OneCallServer` so that a failed call costs only that call.

```mermaid
classDiagram
    class TurnPort {
        <<interface>>
    }
    class Message {
        +changed: bool
        +servers: list~str~
        -review: bool
        +act(call, calls, answer) dict
        +finish(text, said) Reply
        +abort(reason) Reply
        +shown(reply) Reply
    }
    class ServerTurn {
        +name: str
        -prompt: str
        -turn
        -served: frozenset~str~
    }
    class PlainServer {
        <<interface>>
        +name: str
        +call(name, arguments) Outcome
    }
    class ServerSession {
        +name: str
        +tools() Tools
        +call(name, arguments) Outcome
        +start(text, conversation_id, user_id, key, tools) ServerTurn
        +inbox() list
        +review(item, tools) ServerTurn
    }
    class OneCallServer {
        +name: str
        +call(name, arguments) Outcome
    }
    class Read {
        +texts: list~str~
        +sent: list~str~
        +proves(proof: str) bool
    }
    class Client {
        <<mcp>>
    }

    Message ..|> TurnPort
    ServerTurn ..|> TurnPort
    Message --> "0..1" ServerTurn : lead
    Message --> "*" PlainServer : plain
    Message *-- "*" Read : read
    ServerSession ..|> PlainServer
    OneCallServer ..|> PlainServer
    OneCallServer ..> ServerSession : one per call
    ServerSession ..> ServerTurn : «create» start(), review()
    ServerSession --> "1" Client
    ServerTurn --> "1" Client
```

`plain` maps each tool name to the server that runs it. `start()` and `review()` return the server's `Reply` instead of a `ServerTurn` when the server
answers at once. A `Read` is a result the model read; a review's proof must quote one
([inbox.md](../inbox.md#proof-check)).

## Home Assistant integration

One config entry holds one `LiaApiClient` (its `runtime_data`), shared by everything that talks
to Lia. `LiaConversationEntity` is a Home Assistant `ConversationEntity`; the flows are its
`ConfigFlow` and `OptionsFlow`.

```mermaid
classDiagram
    class LiaConversationEntity {
        +supported_languages
        -async_handle_message(user_input, chat_log) ConversationResult
    }
    class LiaApiClient {
        +budget_seconds: float
        +llm() dict
        +set_llm_model(model) dict
        +conversations(user_id) list
        +history(user_id, conversation_id) dict
        +conversation(text, conversation_id, user_id, language) dict
        +inbox() list
    }
    class Inbox {
        -running: bool
        -again: bool
        +request()
    }
    class Presses {
        -answering: set~str~
        +handle(event)
    }
    class Buttons {
        -notes: dict
        +async_load()
        +get(thread) dict
        +async_keep(thread, note)
        +async_forget(thread)
    }
    class LiaConfigFlow
    class LiaOptionsFlow
    class LiaError
    class LiaConnectionError
    class LiaAuthError
    class LiaApiError {
        +status: int
    }

    LiaConversationEntity --> "1" LiaApiClient
    Inbox --> "1" LiaApiClient
    Presses --> "1" LiaApiClient
    Presses --> "1" Buttons
    LiaConfigFlow ..> LiaApiClient : checks URL and token
    LiaOptionsFlow ..> LiaApiClient : models, choice
    LiaConfigFlow ..> LiaOptionsFlow : «create»
    LiaApiClient ..> LiaError : raises
    LiaError <|-- LiaConnectionError
    LiaError <|-- LiaAuthError
    LiaError <|-- LiaApiError
```

`Buttons` is saved in Home Assistant's storage, so a press still answers after a restart
([data.md](data.md#home-assistants-storage)).
