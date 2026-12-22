# Dynamic model

What happens when a person talks to Lia, when a service has a question, and how Home Assistant
asks for the reviews. The rules of each service (what a change does, what a question means) are
the service's and stay out of this model.

## Use cases

The person talks to Lia and answers the services' questions; a service's integration announces
its questions. The MCP servers, Claude and the phones are secondary actors: Lia uses them.

```mermaid
flowchart LR
    person["👤 Person"]
    admin["👤 Administrator"]
    service["«system» Service's integration"]

    subgraph lia["Lia"]
        talk(["UC1 Talk to Lia"])
        press(["UC2 Answer a question with a button"])
        review(["UC3 Review the services' questions"])
        notify(["Notify the chosen phones"])
        browse(["Open an earlier conversation in the card"])
        choose(["Choose the Claude model and the phones"])
        import(["Import an earlier history"])
    end

    mcp["«system» MCP servers"]
    claude["«system» Claude API"]
    phones["«system» Phones"]

    person --- talk
    person --- press
    person --- browse
    admin --- choose
    admin --- import
    service --- review
    notify -. "«extend» [the reply has notifications]" .-> talk
    notify -. "«extend» [the reply has notifications]" .-> press
    notify -. "«extend» [a review returns a notification]" .-> review
    talk --- mcp
    talk --- claude
    press --- mcp
    review --- mcp
    review --- claude
    choose --- claude
    notify --- phones
```

« Import an earlier history » runs in Lia's container ([import-history.md](../import-history.md)).
The administrator chooses the model and the phones in the integration's options; Lia probes a
model before keeping it.

### UC1 Talk to Lia

| Field | Content |
|---|---|
| ID | UC1 |
| Name | Talk to Lia |
| Description | The person asks Lia something by text or voice. Lia answers with the real outcome of what the services did. |
| Primary actor | Person |
| Preconditions | The integration is set up with Lia's URL and token. Lia is the agent of the Assist pipeline. `LIA_SERVERS` names at least one server. |
| Postconditions | The message and the reply are in the person's conversation. Any change was made by a service, under its own rules. |
| Main scenario | 1. The person speaks or types in Assist (dialog, voice, Lia's card).<br>2. The integration sends the message to Lia with the person, the language, the card's conversation and an idempotency key.<br>3. Lia chooses the conversation and lists the tools of every server.<br>4. The leading server starts the turn and gives the prompt.<br>5. Claude chooses tools. Lia runs them, the person's decisions first, until Claude answers with a text.<br>6. The leading server ends the turn and writes the reply.<br>7. Lia keeps the message and the reply.<br>8. The integration fires `lia_reply`, sends the reply's notifications, and Assist speaks the reply. |
| Alternate scenarios | 2a. The connection drops: the integration sends the message once more with the same key. Go to 4a.<br>3a. No server is reachable, or not the one that owns the thread: the integration says that Lia cannot answer. End.<br>4a. The key already has its reply, or the message is exactly a choice of the thread's question: the server replies at once, without Claude. Go to 7.<br>5a. The budget is spent, or Claude's answer is cut or empty: Lia interrupts the turn, and the server's reply says what is not done. Go to 7.<br>5b. Claude is unavailable: the turn is left unfinished, the reply says so, and nothing is kept. Go to 8. |
| Trigger | A message to Assist, with Lia as its agent. |

### UC2 Answer a question with a button

| Field | Content |
|---|---|
| ID | UC2 |
| Name | Answer a question with a button |
| Description | The person answers a service's question by pressing a button of its notification. |
| Primary actor | Person |
| Preconditions | A notification of a Lia thread (such as `lia-tempo-<id>`) with buttons is on a phone, and the integration keeps it. |
| Postconditions | The service applied the choice. The phone shows the outcome in place of the question. |
| Main scenario | 1. The person presses a button.<br>2. The integration finds the thread's notification and says the button's title to Lia, in that thread and in the person's name.<br>3. The leading server sees exactly a choice of the thread's question and applies it, without Claude.<br>4. Its reply carries a notification with the same tag.<br>5. The integration fires `lia_reply` and sends that notification: it replaces the question. |
| Alternate scenarios | 2a. The notification was replaced since, or a press of that thread is being answered: nothing happens. End.<br>2b. « Répondre »: the text typed is said instead. It is an ordinary message (UC1) in the thread. Go to 4.<br>3a. Lia cannot answer: the question comes back with its buttons. End.<br>4a. The reply has no notification for the thread: the integration sends Lia's reply as one, with the same tag. Buttons of another integration's notification: that integration shows the outcome on `lia_reply` instead. |
| Trigger | `mobile_app_notification_action` with an action `LIA_<nonce>_<index>_<thread>`. |

### UC3 Review the services' questions

| Field | Content |
|---|---|
| ID | UC3 |
| Name | Review the services' questions |
| Description | Lia asks itself each new question of a service first, then the service decides what the person gets. |
| Primary actor | Service's integration |
| Preconditions | At least one phone is chosen in the integration's options. The leading server serves `inbox` and `start_review`. |
| Postconditions | Each question reviewed is handed over, with at most one notification. |
| Main scenario | 1. A service's integration fires `lia_inbox`.<br>2. The integration asks Lia to review the questions, one call at a time.<br>3. Lia reads each server's inbox.<br>4. For each question, the leading server starts a review turn, without a person.<br>5. Claude reads with the review's tools and calls `answer_question` with a choice and proofs.<br>6. Lia finds each proof word for word in a result of the turn, then sends the answer.<br>7. Lia ends the turn. The server returns zero or one notification.<br>8. The integration sends the notifications to the phones chosen. |
| Alternate scenarios | 2a. No phone is chosen: nothing is reviewed, and the questions wait in their server. End.<br>4a. The question is no longer open, or has nothing to advise: the server replies at once. Go to 7.<br>4b. The budget is spent: the other questions wait for the next call. Go to 8.<br>6a. A proof is not found: the call is refused. Claude quotes again, or ends without advice. Go to 5.<br>7a. Claude cannot finish: Lia interrupts the turn, and the server sends the question as it is.<br>7b. The server fails: no notification for this question. Go to 4. |
| Trigger | `lia_inbox`, or Home Assistant has started. |

## A message

An ordinary message, with a server that leads the turn (Tempo). The leading server keeps every
rule of the turn, so Lia only orders the calls and chooses how the turn ends.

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
    Note over Lia: one message at a time per person. Thread: the card's, else the person's last, else a new one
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
| Claude unavailable: the turn is left unfinished, the reply says so. | [api.md](../api.md#when-claude-is-unavailable) |
| A server unreachable, or no server leads. | [servers.md](../servers.md) |
| The connection drops: one retry with the same key, which gives the same reply. | [home-assistant.md](../home-assistant.md#agent) |

## The services' questions

A review of the questions, then a press on a button of the notification. Lia gives advice, the
service decides; a press is applied without Claude ([questions.md](../questions.md)).

```mermaid
sequenceDiagram
    actor Person
    participant Phone
    participant TempoHA as Tempo integration
    participant HA as Lia integration
    participant Lia as Lia server
    participant Tempo as Tempo MCP server
    participant Model as Claude

    TempoHA->>HA: event lia_inbox
    HA->>Lia: POST /v1/inbox
    Lia->>Tempo: inbox
    Tempo-->>Lia: items not yet handed over
    loop each item, one at a time, until the budget is spent
        Lia->>Tempo: start_review(item)
        alt no longer open, or nothing to advise
            Tempo-->>Lia: lia/reply at once, zero or one notification
        else open, with choices
            Tempo-->>Lia: prompt of a review turn, no person
            Lia->>Model: prompt, read tools and answer_question
            Model-->>Lia: read calls
            Lia->>Tempo: read tools marked lia/review
            Model-->>Lia: answer_question(choice, proofs)
            Note over Lia: each proof must appear word for word in a result of the turn
            Lia->>Tempo: answer_question
            Lia->>Tempo: end_turn, or interrupt_turn if the model cannot finish
            Tempo-->>Lia: zero or one notification, tag lia-tempo-q1
        end
    end
    Lia-->>HA: notify list
    HA->>Phone: notify.mobile_app_*, group questions, buttons in thread lia-tempo-q1
    Person->>Phone: presses « Cours normal »
    Phone->>HA: mobile_app_notification_action
    HA->>Lia: POST /v1/conversation, text Cours normal, thread lia-tempo-q1, the person
    Lia->>Tempo: start_turn(Cours normal) in thread lia-tempo-q1
    Note over Tempo: exactly a choice of this question: applied, no model
    Tempo-->>Lia: lia/reply at once, with a notification, same tag
    Lia-->>HA: reply
    HA-)TempoHA: event lia_reply
    HA->>Phone: notify.mobile_app_*, same tag, replaces the question
```

## Reviews requested in Home Assistant

The integration's `Inbox` coalesces the requests: a second call at once would review the same
questions twice, and send two notifications. A request during a review asks for one more, since
Lia reads the inbox only when a call starts.

```mermaid
stateDiagram-v2
    [*] --> Idle
    Idle --> Reviewing : request / start the review task
    Reviewing --> AskedAgain : request / again = True
    AskedAgain --> AskedAgain : request
    AskedAgain --> Reviewing : review done / review once more
    Reviewing --> Idle : review done
    note right of Reviewing
        POST /v1/inbox, then notify the phones chosen
    end note
```

A review is done when Lia answered, failed, or no phone is chosen.
