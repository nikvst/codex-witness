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

The witness subscribes to chat events and reviews new activity in a separate, ephemeral thread. A proposal to change a schema or API, add a separate cache or queue, or introduce a rebuild can trigger a review before the interval expires. A question about reusing an existing mechanism can also trigger a review as soon as the agent acts. The advisor checks what a user would lose with the simpler option and whether that trade-off has already been settled. Each review uses the selected model. Advice is delivered only while the original turn is still active and the user's request has not changed.

On startup the terminal shows the active Codex `/goal`, if set, and the request from the most recent turn with user input. New user messages and goal changes appear as they arrive. The first review prints a short `Задача:` line describing the assignment. Later reviews print it again only when the assignment changes or becomes clear. This summary stays in the witness terminal and uses the existing review call.

The terminal highlights user requests in cyan, tasks and goals in green, and advice in yellow. Routine checks are dimmed. Set `NO_COLOR=1` for plain text. Redirected output is always plain text.

If a new agent message, plan or patch arrives while a suggestion is being prepared, the witness rechecks that suggestion once with the new context. If another such update arrives before the recheck finishes, the suggestion expires. File-change events include paths, patch status and up to 600 characters of diff per file, with a 2,000-character limit per event. Shortened excerpts are marked `[truncated]`.

## Check the observer

Run the offline regression tests with `uv run python -m unittest discover -s tests`. To evaluate the model's judgment, start the local Codex App Server and run:

```sh
CODEX_WITNESS_LIVE=1 uv run python -m unittest discover -s tests -k ModelScenarios
```

The live check uses Terra at high reasoning effort in fresh ephemeral threads. It replays synthetic App Server events for requested and unrequested migrations, on-time and overdue monitoring, advice that stays relevant or becomes obsolete, and a separate cache with and without an agreed accuracy requirement. Suggestions are captured by the test. Each run uses model quota.
