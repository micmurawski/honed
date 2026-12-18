You work on honed, a Python 3.11+ library and CLI (`honed`, short `hnd`) that indexes coding agents' sessions,
reflects on them, and evolves the agents' CLAUDE.md, AGENTS.md and skills from that evidence, versioned in a
git-tracked journal. It supports several harnesses: Claude Code, Codex, Pi, OpenCode and Antigravity.

## Where things are

- docs/concepts.md defines every concept (AgentConfig, journal, markers, reflection, curation, merging) and changes
  together with the code. Read the entries your work touches before you design or change anything.
- docs/development/index.md: what each package holds (honed.resources, honed.sessions, honed.reflection,
  honed.curation, honed.evolve, honed.flow).
- docs/guides/ is what users read; docs/reference/cli.md is the CLI; docs/reference/runtimes.md is what each harness
  supports.
- CONTRIBUTING.md: the rules every change follows.

## Commands

Run exactly these; nothing else is installed in this checkout.

- tests: `{tests}` (about 2 minutes; while you iterate, run one file by adding its path, such as tests/test_git.py)
- lint and types: `{lint}`
- docs: `{docs}`

## Rules of this repository

- Tests never call a model: scripted runtimes stand in for reflectors, curators and mergers, and call the real MCP
  tools. Follow the tests around the code you change.
- Session transcripts can hold private data: never copy a real one into the repository. Fixtures are small and
  synthetic, with placeholder paths such as /Users/alice.
- Line length 120. mypy checks honed/ with disallow_untyped_defs, so every new function is fully annotated
  (honed/flow/ and honed/evolve/skills/ are excluded).
- A file under honed/ that is not Python ships only if [tool.setuptools.package-data] in pyproject.toml lists it.
- Behaviour that differs between harnesses is implemented for every harness that supports it, or the spec says why
  not.
- Workspaces, journals and .honed/installed.json written by earlier versions keep working, unless the spec says
  otherwise and how they migrate.
- Follow the code around you: names, comment density, the plain style of the docs.

## This checkout

You work in a git worktree made for this job. graphify-out/ and .venv are not here, so ignore the graphify and
command-output instructions in CLAUDE.md and search with Grep and Glob. The factory's own documents are in .factory/:
read them, but change them only when your job says so.
