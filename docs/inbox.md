# Questions inbox (reference)

A service can hand its open questions to Lia. Lia reviews each one in a turn without a person.
The service then decides what happens and writes the notification. Lia sends it under the
subject `questions`, which only Lia uses.

## Endpoint

`POST /v1/inbox`, bearer token `lia_ha_token`, no body.

| Response | Meaning |
|---|---|
| `200 {"notify": [...]}` | Notifications to send, in Lia's usual `notify` format. At most one per question. Empty when no server has questions, or when none serves `inbox` (Tempo before 0.24). |
| `401` | Missing or wrong token. |
| `503` | No server could be reached. |

Each entry is `{"message", "sujet", "title", "urgence", "data"}`, written by the service. Home
Assistant sends it through `script.notifier`. The `data.tag` (for Tempo, `lia-tempo-<id>`) lets
the next notification of the same question replace it. Its buttons and what a press does are in
[notification-buttons.md](notification-buttons.md).

## Server protocol

The server that serves `inbox` and `start_review` leads each review. Both are turn tools
(`_meta` `lia/protocol`), never given to the model.

| Tool | Arguments | Result |
|---|---|---|
| `inbox` | none | `{"items": [{"id", "type", "text", "choices"}]}`: questions not yet handed over. |
| `start_review` | `{"item": <item>}` | A turn (`prompt`, `_meta` `lia/turn`), or at once a reply (`_meta` `lia/reply`). |
| `end_turn` | `{"text", "said": []}` | The reply, with its `notify`. |
| `interrupt_turn` | `{"reason"}` | The reply, with the question as it is. |

## Tools of a review turn

| Server | Tools given to the model |
|---|---|
| Leading server | Tools marked `lia/review`, and tools marked `lia/proofs` (its answer). |
| Other servers | Only the names in `LIA_REVIEW_TOOLS` (default `moodle_deadlines`). |
| Another leading server | None. |

`readOnlyHint` is never trusted. A tool outside this set is refused before any server is called.

## Proof check

A tool marked `lia/proofs` runs only if every string of its `proofs` argument appears word for
word in a successful tool result of the same turn. Otherwise Lia returns an error to the model
and does not call the server. The check also applies in conversations. The prompt, Lia's errors
and failed results never count as proof.

## Failures

| Case | What Lia does |
|---|---|
| Gemini not configured, down, refusing, or another error of the model | `interrupt_turn`: the service sends its question as it is. |
| Review budget spent (90 s, as a message) | `interrupt_turn`. |
| The service fails during the review | Nothing is sent. The question stays in its inbox. |
| Reviews take more than 90 s in one call | No new review starts. The rest waits for the next call. |

One review runs at a time. Nothing of a review is kept in Lia's conversations.

## Flow

```mermaid
sequenceDiagram
    participant HA as Home Assistant
    participant Lia
    participant Tempo
    participant Model as Gemini
    HA->>Lia: POST /v1/inbox
    Lia->>Tempo: inbox
    Tempo-->>Lia: items
    loop each item, one at a time
        Lia->>Tempo: start_review(item)
        Tempo-->>Lia: prompt, lia/turn
        loop until the model answers or the budget is spent
            Lia->>Model: prompt, review tools
            Model-->>Lia: tool calls
            Lia->>Tempo: read tools (lia/review)
            Lia->>Lia: check proofs of answer_question
            Lia->>Tempo: answer_question(choice, proofs)
        end
        alt the model finished
            Lia->>Tempo: end_turn
        else Gemini down, out of time, error
            Lia->>Tempo: interrupt_turn
        end
        Tempo-->>Lia: reply with notify (0 or 1)
    end
    Lia-->>HA: {"notify": [...]}
    HA->>HA: script.notifier, subject questions
```
