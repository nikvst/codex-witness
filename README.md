# codex-witness

**Proof of concept.** Witness is intended for experimentation only. Its use in production still needs validation.

A second model watches one active Codex chat. When the agent drifts from the user's request, the witness sends it a short suggestion tagged `[codex-witness]`. If the work is on track, it stays silent in the main chat.

## Install

Requires uv, Python 3.11 or later and a running Codex App Server with a local Unix socket. Tested on macOS with Codex CLI 0.172.0.

```sh
git clone git@github.com:nikvst/codex-witness.git
cd codex-witness
uv tool install --editable .
```

Run `codex-witness --version` to check the installed version. See the [changelog](CHANGELOG.md) for user-visible changes.

## Watch a chat

Copy the thread ID from `/status` in Codex. In another terminal run:

```sh
codex-witness <thread-id>
codex-witness <thread-id> --interval 60
codex-witness <thread-id> --model gpt-6.2-sol --reasoning medium
```

Use one command per chat. When `CODEX_THREAD_ID` is set, the thread ID can be omitted. From a clone you can also run `uv run codex-witness <thread-id>`. Press Ctrl-C to stop the witness.

| Option | Default | Purpose |
| --- | --- | --- |
| `--model` | `gpt-6.1-terra` | Advisor model ID. `terra` is an alias for the default. |
| `--reasoning` | `high` | Reasoning effort for the advisor. Choose a level supported by the selected model. |
| `--interval` | `300` | Seconds between scheduled checks. Must be a positive integer. |

The witness subscribes to chat events and reviews new activity in a separate, ephemeral thread. A proposal to change a schema or API can trigger an earlier review. Each review uses the selected model. Advice is delivered only while the original turn is still active and the user's request has not changed.
