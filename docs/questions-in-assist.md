# Why a question is not asked in Assist (explanation)

A service may have an open question while the person talks to Lia. The wish was a second,
separate message after Lia's reply. Home Assistant's Assist cannot show one, so the question
goes by notification instead ([notification-buttons.md](notification-buttons.md)).

## What Assist shows (Home Assistant 2026.12.2)

| Way | What happens |
|---|---|
| Several assistant messages in one turn | The Assist dialog shows one bubble per turn. Streamed messages are joined into it with a blank line. Voice reads them as one text. |
| The turn's result | One speech: `async_get_result_from_chat_log` reads only the last assistant message. Lia's agent does not stream, so the dialog shows only this text. |
| A message after the turn | Impossible. The dialog only shows the events of the run it started. |

So a "separate message" is at best a second paragraph of the same reply.

## Why the notification is better anyway

- An answer must be given in the question's thread (`lia-tempo-<id>`). Tempo applies
  `answer_question` only there. An answer in the person's usual conversation would not apply.
- The notification carries the service's buttons. One press answers.
- Every open question already reaches Lia's inbox and is sent once, by Lia alone. Asking it in
  the conversation as well would ask it twice.

Lia's card could show a second message, but Assist's dialog and voice could not. Both paths
stay the same: no change to the conversation agent.
