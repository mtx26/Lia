# Settings (reference)

The Lia server reads environment variables `LIA_*` and Docker secrets in `/run/secrets`. It
refuses to start when a required value is missing.

## Variables

| Variable | Default | Meaning |
|---|---|---|
| `LIA_SERVERS` | required | The MCP servers, in order, as JSON: `{"tempo": "http://api:8000/mcp"}`. A name is a lowercase identifier. The first server that serves the turn tools leads a turn ([servers.md](servers.md)). |
| `LIA_CALL_TIMEOUT_SECONDS` | `120` | Longest single call to a server. A call may compute for a while, such as a re-plan. |
| `LIA_REVIEW_TOOLS` | `moodle_deadlines` | Tools of the non-leading servers that a review may use, separated by commas. Empty: none. List only reads that import no untrusted text. Never coachbox's `check_mail`. |
| `LIA_LLM_MODEL` | `gemini-3.5-flash` | Gemini model used until one is chosen in Home Assistant. |
| `LIA_VERTEX_PROJECT_ID` | none | Vertex AI project. Without it, Gemini is off and Lia says so. |
| `LIA_VERTEX_REGION` | `global` | Vertex AI region. |
| `LIA_VERTEX_CREDENTIALS_FILE` | `/run/secrets/lia_gcp_credentials` | Service-account key file. |
| `LIA_DATA_DIR` | `/data` | Directory of Lia's SQLite database. Mount a volume there. |

## Secrets

| Secret | Meaning |
|---|---|
| `lia_ha_token` | Bearer token Home Assistant sends. The integration asks for it. |
| `lia_<name>_token` | Lia's token at the server `<name>` of `LIA_SERVERS`. One per server. |
| `lia_gcp_credentials` | Vertex AI service-account key (JSON). Never in the image. |

## Example

```yaml
environment:
  LIA_SERVERS: '{"tempo": "http://api:8000/mcp", "moodlebox": "http://moodlebox:8000/mcp"}'
  LIA_VERTEX_PROJECT_ID: my-project
secrets:
  - lia_ha_token
  - lia_tempo_token
  - lia_moodlebox_token
  - lia_gcp_credentials
```

`LIA_REVIEW_TOOLS` keeps its default here: reviews may call `moodle_deadlines` from moodlebox.

Run one replica only. Lia allows one message at a time per person with a lock in memory.
