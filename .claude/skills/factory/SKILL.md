---
name: factory
description: Run honed's software factory, a mickro-factory recipe with three lines - an interview (from scratch or a GitHub issue) through spec, plan, test-first tasks, hardening and review to a branch with a pull request description; a GitHub pull request reviewed, improved, pushed until CI is green and commented on; and a release. Use when the user wants to build a feature or fix with the factory, have the factory review, improve or finish a pull request, run, check, watch, resume or adapt the factory or its prompts, open a pull request from a finished run, or prepare a honed release.
metadata:
  version: 0.4.0
  mickro-factory: 0.3.2
---

# honed's factory

The recipe is `factory.py` beside this file, with one prompt per step in `prompts/` and the agents' skills in
`plugin/`. `README.md` says what each stage does and what was fitted to honed. Paths below are relative to the
repository root.

## Before anything runs

1. `fac --version` must be 0.3.1 or later (the recipe uses `Prompts`, `Pass` and task models). If it is older or
   missing, tell the user and suggest `pipx install --force mickro-factory` (or `pipx install -e <clone>`).
2. The main checkout's `.venv` must have the dev and docs extras: `.venv/bin/ruff`, `.venv/bin/mypy` and
   `.venv/bin/mkdocs` exist. If not: `python -m pip install -e '.[dev,docs]'` there. In a worktree without its own
   `.venv` the recipe finds the main checkout's by itself; `HONED_BIN=/path/to/bin` overrides that.
3. Check the recipe; this is free and starts no agents:

   ```sh
   fac check .claude/skills/factory/factory.py:factory
   ```

## Run

A run calls Claude many times and costs money. Never start one unless the user asked for it in this conversation,
and always pass a budget. Propose the command, with an `--id` made from what they want, and let them run it:

```sh
fac run .claude/skills/factory/factory.py:factory --id <slug> --budget 30
```

A run builds milestone 1 of the plan: a walking skeleton. `.factory/MILESTONES.md` lists every milestone with a rough
cost; point the user to it when they approve the plan. `FACTORY_MILESTONES=1-2` (or any range) builds more in one
run. The next milestone is its own run of the `milestone` flow, in a worktree of the branch the earlier run left
(`factory/<id>/main`, which still holds `.factory/`), with `FACTORY_MILESTONES=<n>`; README.md has the commands.
Build the next milestone before dropping `.factory/` for a pull request, or keep a copy of it.

There is no idea input: the interview asks what to build first. Don't pass `--input idea=...`; fac ignores it
without a word, so the description would be lost. For an issue, the user names it when the interview asks, and the
agent reads it with `gh`.

The interview and every approval open a terminal window for the user. While it runs:

```sh
fac list runs            # what ran and how it ended
fac top --id <slug>      # every task and what it is doing
fac watch --id <slug> code
fac inbox                # what is waiting for the user; fac review answers it
fac resume               # continue a run that stopped
```

Runs keep their prompts and agent output in `~/.mickro-factory/runs/<id>`. When asked why a step failed, read its
journal there before guessing.

## Open the pull request

Approving `approve-pr` opens it: the `open-pr` step pushes the branch `<run-id>` without `.factory/` and opens the
pull request against `BASE`. If that step failed (read `fac watch --id <id> open-pr`), fix the cause and
`fac retry --id <id> open-pr`. For a run made with an older recipe, which ends at `approve-pr`:

1. `git switch -c <branch-name> factory/<id>/main` in a worktree or a clean checkout, and commit what the run's
   `main` worktree left uncommitted there.
2. Keep `.factory/PR.md` as the body (copy it out), then `git rm -r .factory` and commit "Drop factory documents".
3. Push and `gh pr create --base <BASE> --body-file <copied PR.md>`, ending the body with the attribution lines this
   session uses.

## Review, improve and finish a pull request

```sh
.claude/skills/factory/pr.sh <number> [budget-usd, default 15]
```

Propose this command; don't run it unless the user asked for a run in this conversation. It checks the head out in
`.claude/worktrees/pr-<number>`, fetches the base (pull requests here are often stacked: `gh pr view <n> --json
baseRefName`), and runs the `pr` flow. The user approves the fixes and the comment in the `approve-push` window;
after that the run pushes one commit to the pull request's branch, fixes CI until it is green, and posts the
comment. It never approves or merges.

When a run stops:
- `pr-context` blocked: the pull request is not open, or the worktree is not at its head; run `pr.sh` again.
- `push` blocked: someone pushed to the branch meanwhile. Run `pr.sh` again; a new head gives a new run id.
- `ci-fix` blocked: the failure is unrelated to the pull request. Tell the user what the agent found.
- Stopped at `ci-help`: CI is still red after 3 rounds; read `fac watch --id <id> ci-fix` before advising.

## Release

```sh
fac run .claude/skills/factory/factory.py:release --id release-<version> --budget 5 --input version=<version>
```

It ends after `approve-release` with the bump on `factory/<id>/main`. Merge that to `main` the usual way; tagging
and `gh release create` are the user's (docs/development/releases.md), as PyPI uploads cannot be replaced.

## Adapt it

- Change what an agent is told in `prompts/<step>.md`; `prompts/house.md` goes first in every step.
- Commands and the base branch are at the top of `factory.py` (`Your environment`). A new check goes into the task
  loop, `Merge(verify=...)` if it is a command, and `Hardened`.
- Keep names unique within a flow and re-run `fac check` for all three flows (`:factory`, `:pr` with `--input pr=1`,
  `:release`) after any change.
- Update `README.md` when a stage or check changes, and bump `metadata.version` above.
