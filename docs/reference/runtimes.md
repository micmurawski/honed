# Runtime support

Reflectors, curators, and mergers run in the harnesses you already use. honed connects its
tools (`submit_reflection`, or `commit_change` and `finish`) to each run as an MCP server served
from your own process, and turns off your own customizations — hooks, skills, context files —
where the harness allows it.

| Harness | Reflect | Hand off a session | Curate / merge | How |
| --- | --- | --- | --- | --- |
| Codex | yes | yes | yes | `codex exec --json` (`exec fork` to hand off, `exec resume` for later turns); read-only sandbox to reflect, `workspace-write` to edit |
| Claude Code | yes | yes | yes | `claude -p`; Read/Grep/Glob, plus Edit/Write to edit |
| Pi | yes | yes | yes | `pi -p --mode json`; read/grep/find/ls, plus edit/write; tools through a run-only extension |
| OpenCode | yes | yes | yes | `opencode run --format json`; isolated run config, restricted permissions, per-run MCP tools |
| Antigravity | no | no | no | reads MCP servers only from your own configuration, so honed cannot connect its tools for one run |

Sessions can be indexed from Claude Code, Codex, Pi, OpenCode, and Antigravity, and exported to
any of their formats; `--best-effort` keeps what a format cannot represent as labelled text.

Notes:

- Agents never run commands while curating or merging; every commit goes through
  `commit_change`.
- A verifier's agent under test is the exception: `Runtime.task` (Claude Code and Codex) runs it with the project's
  own settings, every tool, and no permission prompts, so it is refused outside a sandbox unless `unsafe_host=True`.
  See [verify skills](../guides/verification.md).
- Handed-off sessions are installed as copies in the harness's home (or `home=`), redacted (see
  [redaction](../guides/reflections.md#redaction)); the original transcript is never changed.
- `timeout=` bounds each turn: the subprocess is killed for Claude Code and Pi, and for Codex the turn is abandoned
  and its client closed. Either way the run fails with a `timeout` error.
- Each run's token usage comes from the harness: Claude Code's JSON result (`usage`, `total_cost_usd`), Pi's
  assistant messages (`usage`, one per model call), Codex's thread token usage (its running total, so each turn
  counts the difference), and OpenCode's JSON `step_finish` events (`tokens`, `cost`). See
  [token usage](../guides/report.md#token-usage).

## Sandboxes

By default a harness runs on your machine, limited only by the tools above. A sandbox puts the whole process in a
container, one per turn, removed when the turn ends:

```python
from honed.reflection import Reflector
from honed.sandbox import Docker

sandbox = Docker("honed-agent", env_file="~/.config/honed/claude.env")
reflection = Reflector("claude", sandbox=sandbox).handoff(PROMPT, session, agent, SCHEMA)
```

`Curator` and `Merger` take `sandbox=` too, and the `/evolve` recipe has a `SANDBOX` setting.

Inside, the harness sees:

- its workspace, read-only unless it curates or merges (its `.git` folder stays read-only);
- a home directory of its own, at the same path as outside: an empty one per conversation, or the one a handed-off
  session was installed in, filled from `Docker(home=...)` first;
- the few files honed hands it (Pi's extension, OpenCode's run configuration, the folder a Claude session was recorded
  in), read-only, and whatever you add with `read_only=`;
- none of your environment, except `env=` and `env_file=`.

The image must exist locally and contain the harness. Give it credentials with `env_file` (`docker --env-file`
format, e.g. `CLAUDE_CODE_OAUTH_TOKEN=...` from `claude setup-token`, or `OPENAI_API_KEY=...`), or credential files
copied into each home with `home=`. Containers run as your user, without capabilities, with 4 GB of memory by default.

honed's tool server still listens on your machine's loopback only, behind a random path; the harness reaches it as
`host.docker.internal`. On Linux, where a bridge network cannot reach the host's loopback, pass `network="host"`.

Not yet covered: running every harness end to end in a container was tested with a stand-in process, not with each
harness and its credentials. Codex applies its own sandbox inside the container, which may need extra Docker options.
