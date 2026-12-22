# How Lia handles the services' questions (explanation)

A service sometimes needs the person: « Is this class an exam? », « Are you going to class? »,
an unknown place, a conflict, a source's proposal. The service no longer sends these questions
to the phone itself. It hands them to Lia.

Lia asks itself each question first, without the person. Then exactly one of three things
happens:

| Outcome | What the person gets |
|---|---|
| The question is no longer relevant | Nothing. |
| Lia has proof of an answer | The service applies it. One notification with the proof and the other choices, to correct it. |
| Anything else | One notification: the question, Lia's advice if it has proof, and buttons. |

The service may reply at once when there is nothing to advise, such as a question without
choices (a place, a conflict, a duration, a problem of the plan). Its notification is then sent
without a review. A button applies its choice as long as the service allows it, even once the
question is closed.

## Who does what

| Part | Role |
|---|---|
| The service (Tempo) | Owns its questions and their choices. Decides what an answer does. Writes every text of the notification. |
| Lia | Reviews each question with the model and read-only tools. Gives advice: a choice and proofs. Knows no question type and keeps no rule. |
| Lia's Home Assistant integration | Asks Lia to review, sends the notifications, turns a button press into a message to Lia. |
| The phones | Chosen in the integration's options. Without one, no question is reviewed. Nothing removes duplicates. |

The subject `questions` belongs to Lia alone. No other emitter sends it.

## The flow

```mermaid
sequenceDiagram
    actor Person
    participant Phone
    participant TempoHA as Tempo integration
    participant HA as Lia integration
    participant Lia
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
    HA->>Phone: notify.mobile_app_*, same tag, replaces the question
```

« Répondre » is different: the text typed is an ordinary conversation with Lia in the same
thread. A change is previewed and needs a « oui ».

Home Assistant also calls `POST /v1/inbox` once it has started, because questions announced
while it was stopped fired no event.

## Guarantees

| Guarantee | Why | Rules |
|---|---|---|
| One question, one notification | Nothing removes duplicates, so none may be sent. The service hands a question over once, and only Lia sends it. | [One call at a time](notification-buttons.md#when-lia-reviews-the-questions) |
| A review changes nothing | Nobody is there to agree, and the model reads imported text that may try to give it orders. | [Tools of a review turn](inbox.md#tools-of-a-review-turn) |
| No advice without evidence | The person, or the service, decides on it. Lia writes nothing else: the text is the service's. | [Proof check](inbox.md#proof-check) |
| The service decides | It alone knows what an answer does. Tempo (from 0.25) applies every proven answer, and its notification lets the person correct it. | [Server protocol](inbox.md#server-protocol) |
| A failure delays a question, or sends it without advice | Each question still needs its answer, and a question handed over is not handed over again. | [Failures](inbox.md#failures) |
| A press says only what the button shows | It is the person's decision. The service applies it without the model, so imported text cannot change it, and it works while Claude is down. | [A press](notification-buttons.md#a-press) |

## Compatibility

A service that does not serve `inbox` (Tempo before 0.24) gets no review. `POST /v1/inbox`
then returns an empty list. Conversations work as before.

## Details

- Endpoint, server tools and failures: [inbox.md](inbox.md).
- Buttons and presses in Home Assistant: [notification-buttons.md](notification-buttons.md).
- Why a question is not added to Lia's spoken reply: [questions-in-assist.md](questions-in-assist.md).
