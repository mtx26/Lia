# How Lia handles the services' questions (explanation)

A service sometimes needs the person: « Is this class an exam? », « Are you going to class? »,
an unknown place, a conflict, a source's proposal. The service no longer sends these questions
to the phone itself. It hands them to Lia.

Lia asks itself each question first, without the person. Then exactly one of three things
happens:

| Outcome | What the person gets |
|---|---|
| The question is no longer relevant | Nothing. |
| The service lets Lia answer alone, and Lia has proof | A silent notification with the proof and a button to correct it. |
| Anything else | One notification: the question, Lia's advice with its proof, and buttons. |

## Who does what

| Part | Role |
|---|---|
| The service (Tempo) | Owns its questions, their choices and what Lia may answer alone. Decides. Writes every text of the notification. |
| Lia | Reviews each question with the model and read-only tools. Gives advice: a choice and proofs. Knows no question type and keeps no rule. |
| Lia's Home Assistant integration | Asks Lia to review, sends the notifications, turns a button press into a message to Lia. |
| `script.notifier` | The home's single notification gateway. Delivers. Never removes duplicates. |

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
    participant Model as Gemini

    TempoHA->>HA: event lia_inbox
    HA->>Lia: POST /v1/inbox
    Lia->>Tempo: inbox
    Tempo-->>Lia: items not yet handed over
    loop each item, one at a time
        Lia->>Tempo: start_review(item)
        Tempo-->>Lia: prompt of a review turn, no person
        Lia->>Model: prompt and read-only tools
        Model-->>Lia: read calls
        Lia->>Tempo: read tools marked lia/review
        Model-->>Lia: answer_question(choice, proofs)
        Note over Lia: each proof must appear word for word in a result of the turn
        Lia->>Tempo: answer_question
        Lia->>Tempo: end_turn, or interrupt_turn if the model cannot finish
        Tempo-->>Lia: zero or one notification, tag lia-tempo-q1
    end
    Lia-->>HA: notify list
    HA->>Phone: script.notifier, subject questions, buttons LIA_0_lia-tempo-q1
    Person->>Phone: presses « Cours normal »
    Phone->>HA: mobile_app_notification_action
    HA->>Lia: POST /v1/conversation, text Cours normal, thread lia-tempo-q1, the person
    Lia->>Tempo: turn in thread lia-tempo-q1, answer_question
    Tempo-->>Lia: reply with a notification, same tag
    Lia-->>HA: reply
    HA->>Phone: script.notifier, same tag, replaces the question
```

Home Assistant also calls `POST /v1/inbox` once it has started, because questions announced
while it was stopped fired no event.

## Guarantees

| Guarantee | How it holds |
|---|---|
| One question, one notification | Tempo hands an item over once. Lia reviews one item at a time and keeps at most one notification per item. The integration makes one inbox call at a time and never retries it. |
| One emitter per subject | Only Lia's integration sends `questions`. The gateway removes no duplicate, so none may be sent. |
| A review cannot change anything | The model gets only the leading server's tools marked `lia/review`, its answer tool (`lia/proofs`), and the other servers' tools named in `LIA_REVIEW_TOOLS`. `readOnlyHint` is never trusted. Any other call is refused before a server is reached. |
| No invented advice | The service writes all text. Lia adds only a choice and proofs. Lia refuses an answer whose proofs do not appear word for word in a successful tool result of the same turn. |
| The service decides | What applies alone (Tempo's `LIA_AUTONOMY`) lives in the service. Lia keeps no rule. |
| Imported content never speaks for the person | A press says only the button's title, or the text typed. Never the notification's text, which may quote an agenda or an e-mail. |
| Gemini down, refusing or out of time | Lia calls `interrupt_turn`. The service sends its question as it is, with its own text and buttons. |
| Lia or the service down | Nothing is sent. The questions wait in the service's inbox. The home's outage alert covers Lia. |
| Reviews leave no memory | Nothing of a review is stored in Lia's conversations. |
| One press, one notification | The reply replaces the question (same tag). A second tap during the answer is ignored. |

## Compatibility

A service that does not serve `inbox` (Tempo before 0.24) gets no review. `POST /v1/inbox`
then returns an empty list. Conversations work as before.

## Details

- Endpoint, server tools and failures: [inbox.md](inbox.md).
- Buttons and presses in Home Assistant: [notification-buttons.md](notification-buttons.md).
- Why a question is not added to Lia's spoken reply: [questions-in-assist.md](questions-in-assist.md).
