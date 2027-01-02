---
name: reflect
description: >-
  Record what helped or hurt in this project's agent instructions and skills from this session.
  do not wait to be asked: reflect after a mistake, when you learn or notice something useful, when work is finished,
  before context is compacted, or in a non-interactive run before your final answer. Also reflect when the user invokes /reflect
  in Claude Code or $reflect in Codex. Not for trivial sessions, or when nothing happened since your last reflection.
---

# Reflect

honed improves this project's HARNESS configuration (its instructions and skills) from evidence of how it helped or
hurt real work. You are in the best place to give that evidence: you have this session in context. A reflection
takes one short turn; it is kept with the session it judges, and `/evolve` (where the project uses it) curates the
configuration from such reflections — so keep it honest and grounded in what happened.

## When

You decide. A session may have several reflections, each on the work since the last one; one that would only repeat
the last, or has nothing to say, is not worth making.

- **After a mistake or a wrong turn:** recover first, then reflect, when you know the cause and what fixed it.
- **In a non-interactive run** nobody will tell you the work is done, and your last message is the run's result.
  Reflect when the work is finished and checked, before that message, and make the message the answer to the task.

## Steps

In each command below, replace `HARNESS` with the agent running this session: `claude`, `codex`, `pi`, `opencode`,
or `antigravity`. Codex and Antigravity share the `.agents/skills` folder, so choose the one you are currently using.

In Codex, prefix every `honed` command with `HONED_INDEX=.honed/learning.sqlite`. Codex's writable workspace
contains the SQLite session index there; `honed setup` adds it to `.gitignore`. In other harnesses, run the
commands as written.

1. Run `honed reflect begin --harness HARNESS --trigger "<why now, in a few words>"` in the project's root folder.
   It prints a **marker**, the **question**, the answer's JSON schema, and how to cite lines.
2. Answer the question about this session — since its start, or since your last reflection in it. Cite lines only
   from the release copies named by `honed reflect begin`, using paths relative to that folder (e.g.
   `context/AGENTS.md#L12`, `skills/<name>/SKILL.md#L3`). Do not cite Honed's installed `/evolve` or `/reflect`
   skills; they are not part of the judged release. Rate a line only when the session shows its effect; an empty
   rating is better than a guessed one.
3. Write the answer as valid JSON to a file (a single-quoted shell here-doc avoids interpolation; JSON `null` is not
   Python syntax), then run `honed reflect submit <marker> --file <path>`. If it lists problems, fix them and submit
   the complete reflection again, until it is accepted.
4. Tell the user in one line that you reflected, and on what; then go on with their work. In a non-interactive run,
   leave that line out of your final answer.

Do not edit the configuration while reflecting, and do not continue the task until the reflection is accepted. If
`honed` is missing, or `honed --version` differs from the `honed` version in this skill's frontmatter, say so, do not
reflect, and go on with the work.
