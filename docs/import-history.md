# Import an earlier history (how-to)

Use this once, when a person switches to Lia from another assistant. The messages join the
person's last conversation, or a new one.

1. Write the history as JSON lines, one message per line:

   ```json
   {"role": "user", "content": "Bonjour", "created_at": "2026-12-01T08:00:00+00:00"}
   {"role": "assistant", "content": "Bonjour !", "created_at": "2026-12-01T08:00:02+00:00"}
   ```

2. Run the import in Lia's container, with the person's Home Assistant user id:

   ```sh
   python -m lia.import_history <home-assistant-user-id> < history.jsonl
   ```

   Use `""` as the id for the shared conversations (no user).

Messages older than the retention (`LIA_RETENTION_DAYS`) and messages already imported are skipped.
