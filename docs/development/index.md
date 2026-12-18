# Contributing

```sh
python -m pip install -e '.[dev]'
./lint.sh                 # ruff and mypy on honed/
python -m pytest -q       # tests/ ; the Graphify fixtures need the tests/fastapi submodule
```

Tests make no model calls: scripted runtimes stand in for reflectors, curators, and mergers, and
call the real MCP tools. Live checks are the cookbook scripts.

## Where things are defined

- [Concepts](../concepts.md) (`docs/concepts.md`) defines every concept — AgentConfig, journal, markers,
  reflection, curation, merging — and is updated together with the code.

## Layout

| Package | Holds |
| --- | --- |
| `honed.resources` | AgentConfig, resources, workspace, journal, ratings, markers, git, installation |
| `honed.sessions` | Transcript indexing and selection; `analysis/` contains graph and pattern views, `scanner/` behavioural matching, and `export/` harness conversions |
| `honed.reflection` | Reflector, harness runtimes, the MCP tool server, Markdown rendering |
| `honed.curation` | Curator and Merger |
| `honed.evolve` | The `/evolve` skill: setup, rounds, and its recipe |
| `honed.flow` | Flow tracking and its visualisation |

Session analysis APIs are available from `honed.sessions.analysis` (and the supported
`honed.sessions` package exports). The former flat imports such as `honed.sessions.workgraph` have
been removed.

## The factory

`.claude/skills/factory/` is a [mickro-factory](https://github.com/micmurawski/mickro-factory) recipe for changes to
honed: an interview, a spec and a plan you approve, then test-first tasks in parallel worktrees, each checked with
the commands above, a scan for private data and a check that the wheel ships every file, a review, and a pull
request description. A second flow reviews a GitHub pull request, fixes what needs no decision, pushes the fixes
after you approve, keeps CI green and comments (`.claude/skills/factory/pr.sh <number>`); a third prepares a release. Its `README.md` describes the stages; with Claude Code, ask
for a change "through the factory" and the `factory` skill checks the recipe and gives you the command to run.
