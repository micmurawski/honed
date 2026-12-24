# Design: sandboxes and the Verifier

Status: both parts are implemented; benchmarks built on the Verifier are in [Design: benchmarks in the repository](benchmarks.md). Part 1 (sandboxes) is in `honed.sandbox`; part 2 (the Verifier) is in
`honed.verification`, on top of it. What differs from the design below is marked *Built:*.

honed's learning cycle ends with a candidate: the curator edits a worktree of the agent's configuration, and a
person merges it or not. Nothing checks whether the candidate's skills still work, or work better than before. The
[agentskills.io guide to evaluating skills](https://agentskills.io/skill-creation/evaluating-skills) describes how:
run test prompts with the skill and without it (or with its previous version), grade the outputs against
assertions, and compare pass rate, time and tokens. A **Verifier** does that, beside the Reflector and the Curator:

```text
sessions → Reflector → journal → Curator → candidate → Verifier → benchmark → merge
```

Reflectors and curators never run commands: their harness gets read-only tools, plus edit tools to curate. The agent
a Verifier tests has to run with its skills, its hooks and its commands, as it does for the user — on prompts honed
did not write and against files it should not reach. That is what sandboxes are for, so they come first.

## Part 1: sandboxes

Modelled on the Docker sandbox of mickro-factory, adapted to honed's synchronous runtimes.

### API

```python
from honed.sandbox import Docker, Host

Reflector("claude", sandbox=Docker("honed-agent", env_file="~/.config/honed/claude.env"))
Curator("codex", sandbox=...)   # Merger too; Runtime(sandbox=...) underneath; Host() is the default
```

- `Sandbox.wrap(command, room, env=, name=)` turns a harness command into the command that runs it isolated.
  `Host` returns it unchanged.
- `Room(workspace, writable, cwd, home, read_only)` is what one harness process may see.
- `Docker(image, env_file, env, home, read_only, network, memory, cpus, extra_args)`: one container per turn,
  `--rm --init --pull=never --cap-drop=ALL --security-opt=no-new-privileges --pids-limit=1024`, run as the user's
  uid:gid.

### Decisions

- **Same paths inside and outside.** The workspace, the home and every read-only path are mounted at their host
  paths. Prompts cite files by path, Claude finds a session by the folder it was recorded in, and Pi and OpenCode
  read run files honed wrote: none of that needs rewriting.
- **A home per conversation.** Turns of one conversation share a home (where the harness keeps the session it
  resumes); it is removed afterwards. A handed-off session is installed into that home, where the harness looks in
  it (`.claude/projects`, `.codex/sessions`, ...); `Reflector(home=)` stays the harness's home on this machine.
  `Docker(home=)` is a template copied into each new home (settings, credential files).
- **A writable workspace keeps `.git` read-only.** honed commits in a curator's or merger's clone on this machine
  afterwards, so the harness must not change its hooks or configuration.
- **Credentials** come only from `env_file` / `env` / the home template, never from the user's environment. The
  values of `env` reach the container through the docker client's environment, not its command line, which any user
  of the machine can read.
- **honed's tools.** The MCP server still listens on 127.0.0.1 behind a random path. Its DNS-rebinding protection
  now also accepts `host.docker.internal`, and tool URLs are rewritten to that host for a container (`--add-host`
  makes the name work on Linux too). With `network="host"` the URL is unchanged.
- **Timeouts.** Killing the docker client leaves the container running, so a timed-out turn also removes it by name.
- **Failures.** A sandbox that cannot work (no docker, missing image or file) fails the turn with code `sandbox`.

### Open questions

- Codex applies its own sandbox (Landlock/seccomp on Linux) inside the container; it may need
  `extra_args=["--security-opt=seccomp=unconfined"]` or `sandbox_mode="danger-full-access"` when already isolated.
- On Linux with a bridge network the host's loopback is unreachable; `network="host"` works but weakens isolation.
  Binding the server to the docker bridge address is the alternative.
- Only a stand-in process was run in a real container (tool call, read-only workspace, no host files); each harness
  end to end with real credentials is still to be tried.

## Part 2: the Verifier

### Evals

Kept with the workspace, not in the AgentConfig, so the curator cannot edit what judges it:
`.honed/evals/<skill>/evals.json`, in the guide's format:

```json
{"skill_name": "csv-analyzer",
 "evals": [{"id": 1, "prompt": "…", "expected_output": "…", "files": ["evals/files/sales.csv"],
            "assertions": ["The output includes a bar chart image file", "…"]}]}
```

*Built:* evals live wherever `Evals.load(path)` is pointed at (the recipe's `EVALS` folder), and `files` are copied
to the same relative paths in each run's project. A relative `EVALS` is taken from the project. A path that is not a
folder holding `<skill>/evals/evals.json` stops the round in `find_sessions`, before reflection and curation are paid
for, so a mistyped path never skips verification unnoticed.

`honed.verification.Evals.load(path)` validates it (pydantic), and an assertion may also be a script check:
`{"script": "test -f chart.png"}` — the guide's advice to grade mechanical checks with code.

### Running

```python
verifier = Verifier("claude", model="…", sandbox=Docker("honed-agent", env_file=...))
benchmark = verifier.verify(candidate, evals, baseline=release, runs=3, into=".honed/verify/iteration-1")
```

For each eval × configuration (`with_skill`: the candidate; `without_skill` or `old_skill`: the baseline) × run:

1. Make a fresh project folder, copy the eval's files into it, and install the configuration into it
   (`AgentConfig.install(harness, project)`).
2. Run the harness on the prompt in the sandbox, with the project writable and its own settings loaded — a new
   runtime mode, `Runtime.task(project, prompt)`, unlike reflection which turns the user's customizations off
   (e.g. `claude -p --setting-sources project`, `codex exec` with `sandbox_mode="danger-full-access"` since the
   container is the sandbox). It refuses `Host()` unless `unsafe_host=True`.
3. Keep the outputs, the transcript, and `timing.json` (`total_tokens`, `duration_ms`) from the runtime's `Usage`.

*Built:* each run is `eval-<id>/<configuration>/run-<n>/` with the project in `project/` (named so an agent asked
for `output/` does not take it for that folder; runs verified into `outputs/` before still load), plus `run.json`,
`timing.json` and `grading.json`. Claude Code, Codex, Pi and OpenCode can run tasks. `parallel`, `retries` (a harness
that exited without output) and `keep_sessions` (the harness's session store, never the sandbox home) are options.
`resume=True` carries on a verification into the same folder: finished runs are kept, runs whose grading
failed are graded again, runs without a result are made again, and `max_runs` caps the new runs of one call. When
runs are left, `verify` raises `Incomplete` and records nothing.

### Grading

- An assertion that names `deliverables` fails without a grader when one of them is missing.
- Script assertions run in the same sandbox, in the run's outputs.
- The rest go to a grader: a `Runtime.conversation` over the outputs (read-only, like a reflector) with a
  `submit_grading` tool. The tool refuses a grading that skips or repeats an assertion or passes one without
  evidence, so the grader retries — the same validation loop as `submit_reflection`.
- *Built:* the grader is a role (`honed.roles`): `AgenticGrader` as above, or `ProceduralGrader`, which converts
  the deliverables to text in the sandbox and makes one cached model call per criterion. The grader's own usage is
  kept in `grading.json` as `grader_usage`, which benchmark budgets price rounds from.
- A run that reached its time limit fails every assertion. Any other error leaves the run without a result
  (`Run.no_result`): no `grading.json`, in no mean, counted in `benchmark.json` as `no_result`. An unknown error has
  no result either, so a new kind of crash is never scored as a failure.
- Each graded run gets `grading.json`: `assertion_results[{text, passed, evidence}]` and `summary{passed, failed, total,
  pass_rate}`.

### Aggregating

`benchmark.json` per iteration: for each configuration, mean and standard deviation of `pass_rate`,
`time_seconds` and `tokens`, and the `delta` between them. The Verifier also lists assertions that pass in both
configurations (not telling the skill apart), fail in both, or vary across runs of one configuration (flaky).
Human notes go in `feedback.json`, as in the guide.

### In the learning cycle

- `Verification` is recorded with the candidate like a curation, so the report shows it beside the change.
  *Built:* as a line of `verifications.jsonl` on the candidate's branch (union-merged), outside the journal; the
  report's Lineage view places every candidate by it.
- The `/evolve` recipe gets an optional `verify` node after `curate` (off by default: it costs runs × evals × 2
  agent sessions plus grading), with `EVALS`, `RUNS` and `SANDBOX` settings. It does not verify without `SANDBOX`:
  the agent under test runs every tool. A candidate whose pass rate drops
  below the baseline's is marked, not discarded: merging stays a person's decision.

### Not covered

- Whether the skill triggered at all (the guide leaves it out too). The transcript shows it, so a later
  `triggered` check can read the session.
- Blind A/B comparison by a grader; the guide calls it optional.
