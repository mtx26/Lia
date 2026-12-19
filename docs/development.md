# Develop, test and release (how-to)

## Check the server

From `lia/`:

```sh
uv run ruff format --check .
uv run ruff check .
uv run mypy src tests
uv run pytest
```

`tests/test_inbox.py` runs Lia against a fake Tempo (`tests/fake_tempo.py`): real MCP servers in
memory, reached through Lia's real MCP client.

`tests/test_with_tempo.py` runs Lia against a real Tempo: its package, PostgreSQL and its MCP
server over HTTP, with a scripted model. It needs `LIA_TEST_DATABASE_URL`, a PostgreSQL URL
where a database can be created. Without it, these tests are skipped. The CI provides one.

## Check the integration

From `homeassistant/` (Linux):

```sh
uv run ruff format --check . ../custom_components/lia
uv run ruff check . ../custom_components/lia
uv run mypy
uv run pytest
```

## CI

[`.github/workflows/ci.yml`](../.github/workflows/ci.yml) runs on each push to `main`, each pull
request and on demand:

| Job | What it checks or publishes |
|---|---|
| `lia` | The server's checks and tests (with PostgreSQL), and that the image builds. |
| `integration` | The integration's checks and tests. |
| `hassfest`, `hacs` | Home Assistant and HACS validation. |
| `lia-image` | On a tag `lia-vX.Y.Z`: pushes `ghcr.io/mtx26/lia:X.Y.Z`. |
| `release` | On a tag `vX.Y.Z` equal to the manifest's version: creates the GitHub release HACS offers. |

## Release

When the server and the integration ship together, they get the same version.

1. Set the version in `lia/pyproject.toml`, `custom_components/lia/manifest.json` and
   `homeassistant/pyproject.toml`. Run `uv lock` in `lia/` and in `homeassistant/`.
2. Merge into `main`.
3. Tag the server image and the integration:

   ```sh
   git tag lia-vX.Y.Z && git tag vX.Y.Z && git push origin lia-vX.Y.Z vX.Y.Z
   ```

4. Check that the CI pushed the image and created the release `vX.Y.Z`.
