<p align="center">
  <img src="https://raw.githubusercontent.com/micmurawski/honed/main/docs/assets/honed-mark.svg" alt="honed logo" width="112">
</p>

<h1 align="center">honed</h1>

**Your coding agent's `CLAUDE.md`, `AGENTS.md`, and skills, improved from evidence of how it actually worked.**

honed reads the sessions your agent ran in a project, has a reviewer agent rate each line of its instructions and
skills against what happened, and has a curator rewrite what hurt and keep what helped. Every rating and change lands
in a git-tracked journal, so each new version says why it changed, and you review it like a pull request before
installing it. It works across Claude Code, Codex, Pi, OpenCode, and Antigravity.

## Quickstart

```sh
python -m pip install honed
cd your-project
honed setup
```

Work in the project as usual. After three sessions or more, type in your agent:

| Type | To |
| --- | --- |
| `/evolve` | reflect on the last week's sessions and propose a new version of the project's instructions and skills |
| `/evolve diff` | see what it changes, and why |
| `/evolve apply` | install it |

`honed setup` makes the folder a git repository if it is not one, detects the agent (Claude Code, Codex, Pi or
OpenCode; pass `--harness claude` when it can't tell), installs the `/evolve` and `/reflect` skills, and commits only
what it installed. Run it again after upgrading honed: it updates the skills, and keeps a recipe or prompt
you edited.

The **workspace** (`.honed/workspace`) keeps every version of the configuration and why it changed. Give it a remote:
setup asks, and offers to create a private GitHub repository with `gh` (`--create-remote` does it without asking;
`--remote URL` uses one you have). It is pushed there, the project holds it as a submodule so a clone fetches it, and
`honed evolve apply` pushes each release. Without a remote (`--local`) it stays on your machine, out of the project,
until `honed evolve remote URL` gives it one.

Evolution is per project: each project keeps its own versioned configuration and learns from its own sessions.
`/reflect` alone can be installed for every project, into the agent's own folder (`~/.claude/skills`, ...):
`honed skills install reflect --global --harness claude`.

The agent amends a proposal when you ask. A round is a short Python recipe (`evolve.py` in the evolve skill, with its
prompts beside it) that you can edit: see [the guide](docs/guides/evolve-skill.md).

No project at hand? [`examples/quickstart/run.sh`](examples/quickstart/) sets up a toy project whose `CLAUDE.md` has
a wrong instruction, runs three Claude Code sessions in it, and runs a round that finds and fixes it. The
[example evolution report](https://micmurawski.github.io/honed/examples/report.html) shows four releases, parallel
candidates, merges, and section histories from a Graphify evolution workspace.

## Supported agents

| Agent | Read its sessions | Install configurations (project / global) | `/evolve` in it | Reflect, curate, merge |
| --- | --- | --- | --- | --- |
| [Claude Code](https://docs.anthropic.com/en/docs/claude-code) | yes | yes / yes | yes | yes |
| [Codex](https://github.com/openai/codex) | yes | yes / yes | yes | yes |
| [Pi](https://github.com/badlogic/pi-mono) | yes | yes / yes | yes | yes |
| [OpenCode](https://opencode.ai) | yes | yes / yes | yes | yes |
| [Antigravity](https://antigravity.google) | yes | yes / no | no | no |

Configurations cover context files (`CLAUDE.md`, `AGENTS.md`, …), skills, hooks, and MCP servers, as far as each
agent supports them (Pi has no hooks or MCP servers). Details per harness: [runtime support](docs/reference/runtimes.md).

## The framework

`honed` is a framework for context engineering: it turns your agents' sessions into evidence, and that evidence into
versioned changes to their context files, skills, hooks, prompts, and MCP servers. It doesn't prescribe an agent
design; it gives you the pieces — a session index and query language, reflectors, curators, mergers, and a
git-tracked journal — to build your own improvement pipelines.

Build agentic context-engineering pipelines on top of `honed`: inspect sessions, extract reusable lessons and failures, curate versioned updates, evaluate their effect, and install the resulting capabilities into agent environments. The framework is designed to let these pipelines evolve as new artifacts and evaluation methods emerge, drawing direction from work on [agentic context engineering](https://arxiv.org/pdf/2510.04618), [meta-skill evolution](https://arxiv.org/pdf/2607.05297), [self-evolving agent skills](https://arxiv.org/pdf/2608.02636), [self-evolving agents](https://arxiv.org/html/2507.21046v4), and [meta context engineering](https://arxiv.org/pdf/2601.21557).

## The learning cycle

```text
sessions ─▶ reflection ─▶ ratings in the journal ─▶ curation ─▶ candidate ─▶ merge ─▶ new version
```

From Python, in a project where you have used Claude Code
([step by step](https://micmurawski.github.io/honed/start/first-ace/)):

```python
from typing import Annotated
from pydantic import BaseModel
from honed.curation import Curator
from honed.reflection import Reflector
from honed.resources import CategoricalScale, AgentConfig, Ref
from honed.sessions import Sessions

usefulness = CategoricalScale("usefulness", ["harmful", "neutral", "helpful"], ordered=True)

class Rated(BaseModel):
    ref: Ref
    usefulness: Annotated[str, usefulness]

class Lesson(BaseModel):
    key_insight: str
    ratings: list[Rated]

agent = AgentConfig.from_installation("claude", ".", name="my-agent", version="1.0.0")
agent = agent.init_workspace("artifacts/my-agent")        # git-tracked, with a journal

with Sessions("artifacts/sessions.sqlite") as sessions:
    sessions.add_harness_store("claude", ".")
    session = sessions.get(sessions.list(cwd=".")[0].id)  # the newest
reflection = Reflector("claude").handoff("Review the configuration against this session.",
                                         session, agent, Lesson)
agent.add_reflection(reflection)                          # ratings → journal

curation = Curator("claude").curate("Address the reflections.", [reflection], agent, scales=[usefulness])
print(agent.diff(curation.candidate()))
```

Run pipelines in parallel worktrees (`agent.to_worktree(path)`) and combine their candidates with
`Merger("claude").merge(prompt, [candidate_1, candidate_2])`. Install the result into any
harness with `agent.install("codex", "path/to/project")`.

## Further reading

- [Concepts](docs/concepts.md) — every concept, kept in step with the code.
- [Documentation](docs/index.md) — guides and reference; preview it with
  `python -m pip install -e '.[docs]' && python -m mkdocs serve`.
- [Quickstart example](examples/quickstart/) — a toy project and one round, end to end.
- [Cookbook](cookbook/) — `live_reflect.py`, `live_ace.py`, `live_ace_with_merge.py`.

## Contributing and license

Contributions are welcome: see [CONTRIBUTING.md](CONTRIBUTING.md), and report vulnerabilities as
[SECURITY.md](SECURITY.md) describes. honed is licensed under the [Apache License 2.0](LICENSE).
