---
name: evolve
description: Evolve this project's skills and instructions for HARNESS from its sessions. Use when the user invokes /evolve in Claude Code or $evolve in Codex, with estimate, diff, amend, apply, discard, ignore or status, or asks to improve the project's agent configuration from past sessions.
---

# Evolve

This project's HARNESS configuration (its skills and instructions) is evolved by honed. A **round** reads the
HARNESS sessions run in the project since the last one, reflects on each, and curates the configuration from the
reflections into a **proposal**: a new version, not yet installed. The user reviews it, amends it, and applies it.
All the work is done by the `honed evolve` command; your part is to run it and present what it says.

## Commands

| The user invokes | You run |
|---|---|
| `/evolve` in Claude Code or `$evolve` in Codex | `honed evolve --json --open` |
| `/evolve estimate` or `$evolve estimate` | `honed evolve --estimate` |
| `/evolve diff` or `$evolve diff` | `honed evolve diff` |
| `/evolve amend` or `$evolve amend` | `honed evolve amend -m "<why, in the user's words>"` |
| `/evolve apply` or `$evolve apply` | `honed evolve apply --json` (`--push` to push the workspace) |
| `/evolve discard` or `$evolve discard` | `honed evolve discard -m "<why, in the user's words>"` (without `-m` if they gave no reason) |
| `/evolve ignore <pattern>` or `$evolve ignore <pattern>` | `honed evolve ignore <pattern>` (`--remove` to stop ignoring) |
| `/evolve status` or `$evolve status` | `honed evolve status` |

Run them in the project's root folder. If `honed` is missing, or `honed --version` differs from the `honed` version
in this skill's frontmatter, say so before running anything.

In Codex, prefix every `honed` command with `HONED_INDEX=.honed/learning.sqlite`. Codex's writable workspace
contains the SQLite session index there; `honed setup` adds it to `.gitignore`. In other harnesses, run the
commands as written.

## A round

`honed evolve` takes minutes: reflections and curation run in their own agent sessions. Run it in the
background and wait for it to finish; do not start a second one.

Its first line (on stderr) is `Progress: file://…/.honed/cache/progress.html`: a page that shows the round live —
which step it is on, each session's reflection as it finishes, and the round's log — and `--open` opens it in the
browser. Give the user that link straight away, before waiting.

A round takes the reflections made already instead of making them again: those the session's own agent made with
`/reflect` (the reflect skill), and those earlier rounds made. Its log says how the sessions split — `N covered,
M partly covered, K not reflected on` — and it reflects only on the sessions no reflection covers, and on what came
after the reflections of the partly covered ones. Every reflection is kept in the session index; the user can
list them with `honed sessions query 'select:reflection'`.

When it finishes, show the user:

1. the new version and what it changes: for each changed section, the reason given and the ratings behind it;
2. the diff (`honed evolve diff`), or its most important parts when it is long;
3. the report's path, for the whole picture, and the round's progress page (`progress` in the JSON).

If it reports that there is nothing to do yet (too few sessions), say how many sessions it found and stop.

For `/evolve estimate`, show the line it prints: the sessions a round would reflect on, their size, and what it
would cost going by earlier rounds. It makes no model calls.

## Amendments

While a proposal is open, its files are in `.honed/workspace/`. When the user asks for a change to the
proposal, edit those files, not the installed ones: installed files only change on apply. After each change the
user accepts, commit it with `honed evolve amend -m "<why>"`. Keep the `<!-- res_… -->` markers
on headings: they carry each section's history.

## Applying

`/evolve apply` releases the proposal and installs it. Tell the user that the changes take effect in their **next**
session, since a harness reads skills when a session starts. Run `honed evolve apply --push --json` when the user asks
to push too: it pushes the workspace to its remote. Either way the user commits the installed files and
`.honed/workspace` (a git submodule) together.

## The recipe

How a round works is `evolve.py` next to this file, with its prompts in `prompts/`. This skill is not part of the
configuration that evolves: edit the recipe and prompts here when the user asks, and the next round uses them.

## What you do not do

- Do not review the sessions or edit the configuration yourself during a round; the round does that.
