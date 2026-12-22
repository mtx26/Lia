# Protocol for MCP servers (reference)

Lia connects to every server of `LIA_SERVERS` for each message. It gives the model the
servers' instructions and tools. A service needs nothing else to work with Lia.

## Instructions and tools

| Rule | Detail |
|---|---|
| Instructions | Each server's MCP instructions. With several servers, one section per server. |
| Tool names | A name already served by an earlier server is left out. |
| Unreachable server | Skipped and named to the model. All unreachable, or the one that owns the thread (`lia-<name>-…`): `503`. |
| Connection | One server after another, each within `LIA_CALL_TIMEOUT_SECONDS` and the message's budget. A server whose tools are not listed once the budget is spent is left out, as an unreachable one. |

## Leading server

A server that serves the turn tools (marked `lia/protocol`) leads the turn. The first one in
`LIA_SERVERS` order leads. Another one is left out of that message.

| Tool | Called by Lia | Result |
|---|---|---|
| `start_turn` | `{"text", "conversation_id", "user_id"?, "idempotency_key"?}` | A turn: `prompt`, `_meta` `lia/turn`. Or a reply at once: `_meta` `lia/reply`. |
| `end_turn` | `{"text", "said"}` | The reply (`_meta` `lia/reply`). |
| `interrupt_turn` | `{"reason"}` | The reply (`_meta` `lia/reply`). `reason` is in the person's language ([configuration.md](configuration.md#language)), French in a review. |

`start_turn` replies at once, without the model, in two cases. The message is exactly a choice of
the thread's question (a notification button), or the `idempotency_key` already has its reply.

`conversation_id` is also the thread at the server. A request waiting for an answer is answered
in the conversation where it was asked.

`said` lists the earlier messages given to the model. Tempo 0.22 needs it to avoid repeating its
open question. Tempo 0.23 ignores it.

Every model call to a leading server's tool carries `_meta` `lia/turn` (the turn),
`lia/calls` (the number of calls in the model's answer) and `lia/answer` (that answer's number in
the turn, from 1). The leading server sees only its own calls: `lia/answer` tells it that the
model has already read other servers' results, so Tempo can refuse a decision that does not come
first (mtx26/Tempo#44). The result that ends the turn carries `lia/reply`.

Without a leading server, Lia writes the reply: the model's text.

## Marks

Marks are `_meta` keys. On a tool they describe it. On a result they report on the call.

| Mark | On | Meaning |
|---|---|---|
| `lia/protocol` | tool | A turn tool. Never given to the model. |
| `lia/first` | tool | Runs before the other calls of the same answer. For the person's decisions. |
| `lia/review` | tool | Given to the model in a review turn ([inbox.md](inbox.md)). |
| `lia/proofs` | tool | The answer of a review, given to the model only there. Its `proofs` argument is checked before the call ([inbox.md](inbox.md#proof-check)). |
| `lia/turn` | result | The turn state, sent back with each call. |
| `lia/reply` | result | The turn's reply. The turn has ended. |
| `lia/changed` | result | A plain call changed something. |
| `lia/display` | result | Blocks to show beside the text ([api.md](api.md)). |
| `lia/notify` | result | Notifications to send ([api.md](api.md)). |

The tools of non-leading servers are plain calls. They carry no user. A plain call changed
something when its result says so (`lia/changed`), or when it succeeds on a tool its server
marks `readOnlyHint: false`, as Home Assistant does.

## Loop

| Rule | Value |
|---|---|
| Budget | `LIA_CONVERSATION_BUDGET_SECONDS` of wall clock (90 s by default), from the message's arrival: the connection to the servers counts. No new model call once spent, and a model call still running then stops: the turn is interrupted. |
| Answer cut or empty | The turn is interrupted. |
| Home Assistant's limit | It waits the budget plus 60 s. 5 s before, Lia stops waiting for any call and leaves the leading server's turn unfinished. The reply says that the last action's outcome is unknown ([api.md](api.md#post-v1conversation)). |
| Messages at once | One per person. |

## Known limits with several servers

Failures are rare, so these are not handled:

- A network failure of any server during a message ends the whole message (`503`).
- When Claude fails and no plain call of the message changed anything, the notifications of
  these calls (`lia/notify`) are lost: the reply only says that nothing changed
  ([api.md](api.md#when-claude-is-unavailable)).
