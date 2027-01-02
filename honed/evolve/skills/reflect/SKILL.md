---
name: reflect
description: Record what helped or hurt in this project's HARNESS instructions and skills, from this session. You decide when; do not wait to be asked. Use it after recovering from a mistake or a wrong turn, when you learn or notice something that would help future work, when a substantial piece of work is finished (a commit or pull request, tests going from failing to passing, a multi-step task), and before the context is compacted. When no user is there to say the work is done (a non-interactive run), use it before your final answer. Also use it when the user says the work is done or invokes /reflect in Claude Code or $reflect in Codex. Not for trivial sessions, or when nothing happened since your last reflection.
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

1. Run `honed reflect begin --harness HARNESS --trigger "<why now, in a few words>"` in the project's root folder.
   It prints a **marker**, the **question**, the answer's JSON schema, and how to cite lines.
2. Answer the question about this session — since its start, or since your last reflection in it. Cite the lines of
   the instructions and skills you actually followed or that should have guided you, by the paths you have them
   under (`CLAUDE.md#L12`, `.claude/skills/<name>/SKILL.md#L3`), or the copies the command names. Rate a line only
   when the session shows its effect; an empty rating is better than a guessed one.
3. Write the JSON to a file and run `honed reflect submit <marker> --file <path>`. If it lists problems, fix them
   and submit the complete reflection again, until it is accepted.
4. Tell the user in one line that you reflected, and on what; then go on with their work. In a non-interactive run,
   leave that line out of your final answer.

Do not edit the configuration while reflecting, and do not continue the task until the reflection is accepted. If
`honed` is missing, or `honed --version` differs from the `honed` version in this skill's frontmatter, say so, do not
reflect, and go on with the work.
