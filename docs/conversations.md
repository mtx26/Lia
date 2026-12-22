# Conversations and memory (explanation)

Lia keeps each person's conversations, like a chatbot. They live in a SQLite database in
`LIA_DATA_DIR`.

## A person and their conversations

A person is a Home Assistant user. Each person has several conversations. A conversation is
named after its first message and keeps its messages, a reply with its display blocks.

Requests without a user, such as a voice satellite, share one set of conversations. The leading
server then uses its default user.

## Which conversation a message joins

| The message comes from | It joins |
|---|---|
| Lia's card | The conversation the card names (`lia-` and hexadecimal). |
| A notification button | The question's thread, such as `lia-tempo-<id>`. |
| Assist's dialog or voice | The person's last conversation, never a question's thread. None yet: a new one. |

The conversation is also the thread at the server. A request waiting for an answer is answered
in the conversation where it was asked, not in another.

## One message, step by step

This sequence shows an ordinary message, with a server that leads the turn (Tempo). The leading
server keeps every rule of the turn, so Lia only orders the calls and chooses how the turn ends.
A button press, answered without the model, and the review of a question are drawn in
[questions.md](questions.md#the-flow).

```mermaid
sequenceDiagram
    participant Assist as Assist (dialog, voice, Lia's card)
    participant HA as Lia integration
    participant Lia as Lia server
    participant Lead as Leading MCP server (Tempo)
    participant Other as Other MCP servers
    participant Model as Claude
    participant Services as Services' integrations
    participant Phone as Phones

    Assist->>HA: text, the card's conversation_id, user, language
    HA->>Lia: POST /v1/conversation, Idempotency-Key
    Note over Lia: one message at a time per person, thread chosen as in the table above
    Lia->>Lead: list_tools
    Lead-->>Lia: model tools, turn tools (lia/protocol)
    Lia->>Other: list_tools
    Other-->>Lia: model tools
    Lia->>Lead: start_turn(text, conversation_id, user_id, idempotency_key)
    alt a choice of the thread's question, or a key already answered
        Lead-->>Lia: lia/reply at once, no model
    else any other message
        Lead-->>Lia: prompt, lia/turn
        Note over Lia: reads the thread's last LIA_HISTORY_MESSAGES messages
        loop each answer of the model
            break less than 5 s of the budget left (90 s by default)
                Lia->>Lead: interrupt_turn(reason)
                Lead-->>Lia: lia/reply
            end
            Lia->>Model: history, prompt, tools, results so far
            Model-->>Lia: tool calls, or a text
            break no tool call, or the answer cut
                alt a text, not cut
                    Lia->>Lead: end_turn(text, said)
                else cut, or no text
                    Lia->>Lead: interrupt_turn(reason)
                end
                Lead-->>Lia: lia/reply
            end
            loop each call, those marked lia/first first
                alt a tool of the leading server
                    Lia->>Lead: the call, with lia/turn, lia/calls, lia/answer
                    Lead-->>Lia: outcome and lia/turn, or lia/reply that ends the turn
                else a tool of another server
                    Lia->>Other: plain call
                    Other-->>Lia: outcome, lia/changed, lia/display, lia/notify
                end
            end
        end
    end
    Note over Lia: keeps the message, the reply's text and blocks
    Lia-->>HA: reply, servers, display, notify
    HA-)Services: event lia_reply(servers, reply)
    opt the reply has notifications
        HA->>Phone: notify.mobile_app_* of the phones chosen
    end
    HA-->>Assist: the reply to speak, blocks for the card
```

The other cases:

| Case | Where |
|---|---|
| Claude unavailable: the turn is left unfinished, the reply says so. | [api.md](api.md#when-claude-is-unavailable) |
| A server unreachable, or no server leads. | [servers.md](servers.md) |
| The connection drops: one retry with the same key, which gives the same reply. | [home-assistant.md](home-assistant.md#agent) |

## What the model remembers

| Rule | Value |
|---|---|
| Given back to the model | The last `LIA_HISTORY_MESSAGES` messages of the conversation (40 by default), each with its answer. |
| Kept | `LIA_RETENTION_DAYS` (30 days by default). Older messages are deleted at start and with each message. |
| Questions reviewed without a person | Never stored. |
| Notifications | Never stored. They exist only in the reply that caused them. |

The model chosen in Home Assistant is stored too. It is logged, not audited.

To bring an earlier history in, see [import-history.md](import-history.md).
