# Working on codex-witness

`src/codex_witness/cli.py` contains the CLI and the watch loop. `Server` handles App Server JSON-RPC over a local Unix socket. `Advisor` reviews activity from one source chat in a separate, ephemeral thread with tools disabled. Deliver a suggestion only while the source turn is active and the user's request still matches the review.

Run these checks from the repository root. They exercise the offline tests and the installed CLI entry point.

```sh
uv run --locked python -m unittest discover -s tests
uv run --locked codex-witness --version
```

Record user-visible changes under `Unreleased` in `CHANGELOG.md`. When preparing a new version, update `[project].version` in `pyproject.toml` and run `uv lock`. Add the release date to the changelog when that version ships.
