# Dynamic model

## Use cases

| Actor | Use case | Shown in |
|---|---|---|
| Person, by Assist, voice or Lia's card | Talk to Lia | [A message](#a-message) |
| Service's integration (`lia_inbox`) | Have its questions reviewed | [The services' questions](#the-services-questions) |
| Person, on the phone | Answer a question with a button | [The services' questions](#the-services-questions) |
| Administrator | Choose the Claude model and the phones | [home-assistant.md](../home-assistant.md#setup-and-options) |

## A message

An ordinary message, with a server that leads the turn (Tempo): the server keeps every rule, Lia
orders the calls and chooses how the turn ends.

```mermaid
sequenceDiagram
    %% sync: calls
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
    Note over Lia: the budget starts (90 s by default). One message at a time per person. Thread: the card's, else the person's last, else a new one
    Lia->>Lead: list_tools
    Lia->>Other: list_tools
    Note over Lia: a server still silent once the budget is spent is left out
    Lia->>Lead: start_turn(text, conversation_id, user_id, idempotency_key)
    alt a choice of the thread's question, or a key already answered
        Lead-->>Lia: lia/reply at once, no model
    else any other message
        Lead-->>Lia: prompt, lia/turn
        Note over Lia: reads the thread's last LIA_HISTORY_MESSAGES messages
        Note over Lia: at any point, 5 s before Home Assistant gives up (budget + 60 s): Lia stops waiting, leaves the turn unfinished and says the last action's outcome is unknown
        loop each answer of the model
            break less than 5 s of the budget left
                Lia->>Lead: interrupt_turn(reason)
                Lead-->>Lia: lia/reply
            end
            Lia->>Model: history, prompt, tools, results so far
            break the budget runs out during the call
                Lia->>Lead: interrupt_turn(reason)
                Lead-->>Lia: lia/reply
            end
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

Not drawn: Claude unavailable ([api.md](../api.md#when-claude-is-unavailable)), a server
unreachable or no leading server ([servers.md](../servers.md)), the retry after a dropped
connection ([home-assistant.md](../home-assistant.md#agent)).

## The services' questions

A review, then a press on a button of its notification. Lia advises, the service decides, and a
press is applied without Claude ([questions.md](../questions.md)).

```mermaid
sequenceDiagram
    %% sync: calls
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
