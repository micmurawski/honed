# honed's software factory

From an interview to a reviewed branch with a pull request description, with a person approving at each
stage. A second line reviews, improves and finishes a GitHub pull request; a third prepares a release. Built on [mickro-factory](https://github.com/micmurawski/mickro-factory)
0.3.2 from its SDLC starter (`fac new`), and fitted to this repository.

```sh
fac check .claude/skills/factory/factory.py:factory
fac run .claude/skills/factory/factory.py:factory --id since-flag --budget 30     # the interview asks what to build
fac run .claude/skills/factory/factory.py:release --id release-0.5.0 --budget 5 --input version=0.5.0
.claude/skills/factory/pr.sh 12 15        # the pr flow on pull request #12, with a $15 budget
```

The file defines four flows, so name one after the `:`.

## `factory`: interview to pull request

| Stage | What happens | You | Writes (on the run's branch) |
| --- | --- | --- | --- |
| interview | asks what to build (or reads the issue you name), then only about decisions: harnesses, old data, privacy | answer | `.factory/REQUIREMENTS.md` |
| spec | written, then read by a fresh reviewer (up to 3 rounds) | answer open questions, approve | `.factory/SPEC.md` |
| plan | vertical slices with interfaces, in milestones; a check that the milestones fit, then an analyst | approve | `.factory/plan.md`, `.factory/tasks.md`, `.factory/MILESTONES.md` |
| tasks | each task test first in its own worktree: tests, lint, private data, review; merged with tests and lint | help if one fails | code, docs |
| hardening | the whole change: full tests (with the Graphify fixtures), lint, docs, wheel contents, private data, a branch review | | |
| pull request | PR description in the repository's template, and a changelog entry under `## Unreleased` | approve | `.factory/PR.md`, `CHANGELOG.md` |

```text
interview >> spec * review * approve >> plan * review * approve >> each task
  >> hardening >> pull request * approve >> open-pr
```

### Milestones

The planner splits the work into milestones. Milestone 1 is a walking skeleton: the smallest end-to-end version that
works and proves the design. Each later milestone only adds to it. `.factory/plan.md` holds every task, and
`.factory/tasks.md` the ones this run builds: milestone 1 by default, or what `FACTORY_MILESTONES` names (`1-2`, or
`2`). A Python check makes sure no task depends on a later milestone and that `tasks.md` copies the plan exactly.
It then writes `.factory/MILESTONES.md`, with the tasks per milestone and a rough cost from earlier builds on this
machine, for you to read before you approve the plan.

To build the next milestone, start the `milestone` flow in a worktree of the branch the earlier run left, before
`.factory/` is dropped:

```sh
git worktree add .claude/worktrees/<slug>-m2 factory/<run-id>/main
cd .claude/worktrees/<slug>-m2
FACTORY_MILESTONES=2 fac run .claude/skills/factory/factory.py:milestone --id <slug>-m2 --budget 30
```

It checks that the earlier milestones are built, writes `tasks.md` for the next one, and goes on as `factory` does
from the plan's approval.

Approving `approve-pr` is your consent to publish: `open-pr` then commits what the last steps left, without
`.factory/` and without nested git repositories (a source a builder cloned to read; submodules keep the commit HEAD
records), pushes it as the branch `<run-id>` (`FACTORY_PR_BRANCH` overrides) and opens the pull request against
`BASE` with `.factory/PR.md` as its body, titled after the spec (`FACTORY_PR_TITLE` overrides). Run again, it updates
the branch and the open pull request. `factory/<run-id>/main` keeps `.factory/` for the next milestone.

## `pr`: review, improve and finish a pull request

| Stage | What happens | You | Writes (on the run's branch) |
| --- | --- | --- | --- |
| pr-context | `gh` collects the pull request: description, reviews, line comments, base, who may push | | `.factory/PR-CONTEXT.md`, `.factory/pr.json` |
| pr-review | a code review against the pull request's own base; open review comments become findings too | | `.factory/findings.json` |
| improve | fixes the findings that need no decision, test first; tests, lint, docs, wheel, private data; a fresh reviewer checks each finding (up to 3 rounds) | | code |
| summary | the review comment: what was fixed, what the author must decide | approve or ask for changes | `.factory/COMMENT.md` |
| finish | pushes the fixes as one commit on the pull request's branch, waits for CI, fixes what fails (up to 3 rounds) | help if CI stays red | |
| comment | posts the approved comment, with the pushed commit | | |

```text
pr-context >> pr-review >> (improve * checks * verify) >> summary * approve
  >> ((ci-fix >> push) * ci) >> comment          pr-review -clean-> summary
```

`pr.sh` checks the pull request's head out in `.claude/worktrees/pr-<n>` (a run starts from its workspace's HEAD),
fetches its base, and runs the flow there. Nothing reaches GitHub before `approve-push`. After it, the run pushes
and posts without asking again; it never approves, merges or force-pushes:

- The push is one commit on top of the head that was reviewed, without `.factory/`. If the branch moved on GitHub in
  the meantime, nothing is pushed and the run stops: start again from the new head.
- When the factory can't push (a fork without maintainer edits, or no write access), the comment carries the patch.
- Pull requests can be stacked (#12 merges into `verifier`), so the review and the private-data check compare with
  the pull request's base, not `main`.
- "Finished" means: findings without an open decision are fixed, every check passes locally, CI is green on the
  pushed head, and the author has a comment listing what is left for them. Merging stays with a person.

## `release`: a version bump

`release-prep` checks `## Unreleased` against the version (a breaking change needs more than a patch), sets
`project.version`, renames the changelog heading, runs every check and writes `.factory/RELEASE.md` with the
publishing commands from `docs/development/releases.md`. You approve; `publish` and `dogfood` are placeholders,
because PyPI files are immutable and a person publishes.

## What differs from the starter

- **Commands** name the main checkout's `.venv/bin` (factory worktrees have no `.venv`; `HONED_BIN` overrides it):
  `pytest -q -x` per task (about 2 minutes), the whole suite with the `tests/fastapi` submodule in hardening,
  `ruff check honed && mypy` as `./lint.sh` does, and `mkdocs build --strict`.
- **Builders may fetch, read-only**: `git fetch`, `git clone`, `git ls-remote`, and WebFetch from github.com, so a
  task can read a public source at a pinned commit, such as a benchmark. Nothing that pushes or posts: anything else
  an unattended agent tries is refused. What they fetch is untrusted text in their context.
- **Checks written for honed** (Python functions in `factory.py`):
  - `private-data`: changed files must not hold this machine's home path or git email, and no large `.jsonl` or
    database, because CONTRIBUTING forbids real transcripts as fixtures.
  - `packaged`: builds the wheel and fails for any file under `honed/` missing from it, since non-Python files ship
    only when `[tool.setuptools.package-data]` lists them.
- **House rules** (`prompts/house.md`) go first in every prompt: the layout, the commands, scripted runtimes instead
  of model calls, typed code, harness parity, compatibility with old workspaces, and that `graphify-out/` is absent
  in factory worktrees.
- **Prompts** ask about harnesses, old data and privacy (interview, spec, reviews); docs travel with the task that
  changes behaviour; `CHANGELOG.md` is written once, by the pull request step, so tasks never conflict on it.
- **Documents** go to `.factory/`, not the repository root.
- **Release** replaces the starter's generic release plan and its `shipping-and-launch` skill. Deploy and monitor
  became `publish` and `dogfood`.
- **No `idea` input**, as in mickro-factory 0.3.2: you are interviewed about it anyway, so the interview asks
  first. Name an issue and it reads it with `gh issue view`. Run inputs are kept for values a machine already has:
  `pr` (a number) and `version`.
- **Concurrency** is 2, as each task round runs the whole test suite.
- **The `pr` flow** is new: it has no counterpart in the starter. Its GitHub steps are `Scripted` Python functions,
  so pushing and commenting are deterministic, not agent decisions.

## Files

```text
factory.py   the four flows, the commands at the top, the Python checks
prompts/     one Markdown file per step, plus house.md that every step gets first
plugin/      skills the agents load with --plugin-dir (tdd, code-review, grilling, ...); see plugin/SOURCES.md
pr.sh        starts the pr flow on a pull request's head
SKILL.md     teaches Claude Code in this repository when and how to use the factory
```

To change what an agent is told, edit its prompt file; `fac check` reads them all, so a missing one fails before a
run. This directory is part of the project's Claude configuration, so `/evolve` can propose changes to the prompts
from the sessions the factory's agents ran, like any other skill.

## Credits

The step prompts follow the starter's, which came from ideas in [Matt Pocock's skills](https://github.com/mattpocock/skills),
[Jesse Vincent's superpowers](https://github.com/obra/superpowers), [GitHub Spec Kit](https://github.com/github/spec-kit) and
[Addy Osmani's agent-skills](https://github.com/addyosmani/agent-skills). The vendored skills and their MIT licences
are listed in [plugin/SOURCES.md](plugin/SOURCES.md).
