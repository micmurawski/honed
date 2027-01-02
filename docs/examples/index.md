# Cookbook

## Quickstart: one /evolve round on a toy project

`examples/quickstart/run.sh` needs nothing but honed and Claude Code. It copies a tiny book-tracker project (a
`CLAUDE.md` with one wrong instruction, and one skill) into a new git repository, sets it up for `/evolve`, runs three
Claude Code sessions in it, then runs a round: reflections on each session, a curation, the proposal's diff, and the
[report](quickstart-report.html).

```sh
examples/quickstart/run.sh [FOLDER]      # default: a new temporary folder
```

See `examples/quickstart/README.md` for what to expect.

## A legal agent evolved against LAB

`examples/legal-bench` evolves a legal agent's `CLAUDE.md` against Harvey's Legal Agent Benchmark, as the
[harness-optimization study](https://huggingface.co/spaces/joelniklaus/harness-optimization) did: the benchmark is
pinned in the project (`benchmarks/lab/benchmark.json`, with the study's dev and test split), each round runs the
benchmark recipe, and the held-out test split is reported on once. It needs Docker and makes many model calls; see
[Evolve against a benchmark](../guides/benchmarks.md).

```sh
docker build -t honed-legal examples/legal-bench
examples/legal-bench/run.sh /tmp/legal-agent 1
```

## Graphify pipelines

The [example evolution report](report.html) comes from `cookbook/evolve.py`: Graphify's skill and context evolved
over four rounds on the FastAPI repository. Each round ran coding tasks in Claude Code, Codex, Pi, and OpenCode,
reflected on every session, curated one candidate per harness, and merged them into a release. Its runs predate token
usage recording, so the **Token usage** tab is empty.

Runnable scripts in `cookbook/`, each a complete pipeline on the Graphify configuration in
`tests/fastapi` and the training sessions under `logs/`, which are not in the repository: use them as
patterns, with your own configuration and sessions. They make real model calls.

| Script | What it does |
| --- | --- |
| `cookbook/live_reflect.py` | Imports the Graphify configuration (each harness's own hooks included) into a workspace, then reflects on sessions that ran Graphify with the `Lesson` schema and records the ratings. |
| `cookbook/live_ace.py` | One ACE round: the same reflections, then one curation over all of them, ending with the configuration diff. |
| `cookbook/live_ace_with_merge.py` | Parallel pipelines: each in its own worktree, reflecting on its own sessions and curating; a merger combines the candidates and the run ends with the diff from the base. |

```sh
.venv/bin/python cookbook/live_ace_with_merge.py
```

Results go under `artifacts/live-reflection/`: the workspace (`graphify/`), the session index,
saved reflections, and — for merged runs — one directory per run with its worktrees.
