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

The sequence of a message, from Assist to the servers and back, is in the dynamic model:
[behaviour.md](model/behaviour.md#a-message).

## What the model remembers

| Rule | Value |
|---|---|
| Given back to the model | The last `LIA_HISTORY_MESSAGES` messages of the conversation (40 by default), each with its answer. |
| Kept | `LIA_RETENTION_DAYS` (30 days by default). Older messages are deleted at start and with each message. |
| Questions reviewed without a person | Never stored. |
| Notifications | Never stored. They exist only in the reply that caused them. |

The model chosen in Home Assistant is stored too. It is logged, not audited.

To bring an earlier history in, see [import-history.md](import-history.md).
