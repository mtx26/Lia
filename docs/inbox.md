# Questions inbox (reference)

A service can hand its open questions to Lia. Lia reviews each one in a turn without a person.
The service then decides what happens and writes the notification. Lia sends it under the
subject `questions`, which only Lia uses. The whole flow and its guarantees are in
[questions.md](questions.md).

## Endpoint

`POST /v1/inbox`, bearer token `lia_ha_token`, no body.

| Response | Meaning |
|---|---|
| `200 {"notify": [...]}` | Notifications to send, in Lia's usual `notify` format. At most one per question. Empty when no server has questions, or when none serves `inbox` (Tempo before 0.24). |
| `401` | Missing or wrong token. |
| `503` | No server could be reached. |

Each entry is `{"message", "sujet", "title", "urgence", "data"}`, written by the service. Home
Assistant sends it to the phones of its options. The `data.tag` (for Tempo, `lia-tempo-<id>`) lets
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
| Other servers | Only the names in `LIA_REVIEW_TOOLS` (none by default). |
| Another leading server | None. |

A tool marked `lia/proofs` exists only in a review: a conversation never gets it.

`readOnlyHint` is never trusted. A tool outside this set is refused before any server is called.

## Proof check

Lia checks the `proofs` argument of a tool marked `lia/proofs`. When a proof is refused, Lia
returns an error to the model and does not call the server.

| Rule | Detail |
|---|---|
| Word for word | Each proof is an extract, 3 letters or digits at least, of one text value in a successful tool result of the same turn. |
| Never proof | The prompt, errors and failed results, numbers, field names, the result of a `lia/proofs` tool. |
| Not the model's own words | A tool may repeat its arguments, so a text that contains something the model sent in that call (3 characters or more, any case or spacing) proves nothing. The same text read by another call, without that filter, counts. |
| At least one | Without proof there is no advice. |

The check proves that a text was read, not that it is relevant. The service shows the proof to
the person.

## Failures

| Case | What Lia does |
|---|---|
| Claude not configured, down, refusing, or another error of the model | `interrupt_turn`: the service sends its question as it is. |
| Review budget spent (as a message, `LIA_CONVERSATION_BUDGET_SECONDS`), or the model's answer cut or empty | `interrupt_turn`. |
| Another server fails or times out during the review | The model reads an error and goes on. |
| The leading server fails or times out during the review | Nothing is sent for this question, which stays in the server's inbox. The other questions go on. |
| Reviews take more than that budget in one call | No new review starts. The rest waits for the next call. |

Each review has its own connection, so a lost one never takes the notifications of the others
with it. In a review, only the leading server notifies: `lia/notify` from another server's tool
is ignored.

One review runs at a time. Nothing of a review is kept in Lia's conversations.
