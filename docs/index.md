<img src="assets/honed-mark.svg" alt="" width="88" align="right">

# honed

honed improves your coding agent's instructions and skills from evidence of how it actually worked. It reads the
sessions your agent ran in a project, rates each part of its `CLAUDE.md`, `AGENTS.md` and skills against what happened,
and proposes a new version. You review the proposal like a pull request before it is installed.

It works in Claude Code, Codex, Pi and OpenCode.

## Improve your project's agent

You need Python 3.11 or newer, git, and your coding agent, installed and signed in.

**1. Install honed and set your project up.** Do this once per project:

```sh
python -m pip install honed
cd your-project
honed setup
```

Setup finds your agent, installs the `/evolve` and `/reflect` skills for it, and commits only what it installed. It asks
where to keep the history of versions: "keep it on this machine for now" is fine to begin with.

**2. Work as usual.** A round needs at least three sessions from the last week. Sessions you ran in the project before
setup count too.

**3. Type `/evolve` in your agent.** honed reflects on those sessions and proposes a new version, which takes a few
minutes and makes real model calls. `/evolve estimate` first says how many sessions it would read, without any.

**4. Look at what it proposes, and decide:**

| Type | To |
| --- | --- |
| `/evolve diff` | see each change, with the reason for it |
| `/evolve apply` | install the new version; your next session uses it |
| `/evolve discard` | drop it. Say why, and later rounds are told |

You can also ask the agent to change the proposal before you apply it. `honed evolve rollback VERSION`, in a terminal,
goes back to an earlier version.

[Evolve a project with /evolve](guides/evolve-skill.md) covers the rest: sharing versions with your team, choosing what
honed learns from, and editing the recipe a round follows.

**No project at hand?** `examples/quickstart/run.sh`, in a clone of the
[repository](https://github.com/micmurawski/honed), makes a toy project with a wrong instruction, works in it, and runs
a round that finds it. This is the [report](examples/quickstart-report.html) such a round leaves.

## Other ways in

- **Measure each change** on a benchmark, and keep only what scores better:
  [Evolve against a benchmark](guides/benchmarks.md).
- **Build your own pipeline** from sessions, reflectors, curators and mergers:
  [Your first pipeline in Python](start/first-ace.md).
- **Look up a term or a command:** [Concepts](concepts.md) defines every concept, and the [CLI](reference/cli.md) page
  lists every command.
