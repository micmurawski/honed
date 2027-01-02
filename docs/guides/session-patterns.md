# Find patterns across sessions

What do many sessions do alike, and what do the failed ones do differently? Select sessions with a query, from any
harness, and ask:

```sh
honed s q --json 'after:30d select:session count:200' | honed s represent deviance explain_failure --outcomes passed.json
```

```python
from honed.sessions import Sessions
from honed.sessions.analysis.representations import create_representation

with Sessions() as sessions:
    batch = [sessions.get(m.id) for m in sessions.list(cwd="path/to/project")]
    found = create_representation(batch, "deviance", outcomes={"0f3c2a91-…": True, "77b1c0de-…": False})
    print(found.query("explain_failure"))
    found.plot().html("why.html")   # or .png("why.png")
```

## Which method for which question

| Your question | Method | Question name |
| --- | --- | --- |
| **What steps and paths are popular?** | `global_cot` | `popular_steps`, `popular_paths` |
| **Will this session fail? When did it turn? How early can I tell?** | `divergent_paths` | `predict`, `timeline`, `early_warning` |
| **Which sessions went like this one?** | `divergent_paths` | `similar` |
| **Why do sessions fail? What did this one do differently?** | `deviance` | `explain_failure`, `check_session` |
| **How did sessions with and without a tool, program or skill turn out?** | `deviance` | `compare name=…` |
| Can I trust these predictions? | all | `reliability` |
| Which configuration sections did sessions use? | [`honed s uses`](sessions.md#which-sections-sessions-use) | |
| Was it good work? What did the user mean? | None: someone has to read the sessions. [Reflections](reflections.md) do | |

`honed s represent METHOD` lists the questions of a method. Asking the wrong one names the right one. Every answer is
computed, so the same sessions always give the same answer, and an agent can run the command as it runs any other.

## Outcomes are yours

A transcript does not record whether the work succeeded, and honed does not guess it. Questions about popularity need no
outcomes. The others need at least 4 passes and 4 failures. Give them as:

- `--outcomes passed.json`: a JSON object from session ID (the harness's, or the indexed one) to `true` or `false`.
  An ID that names none of the piped sessions is an error.
- `--runs DIR`: graded [benchmark runs](benchmarks.md). A run passed when all its assertions hold, and its eval is its
  task. Runs broken by the harness, the sandbox or the grader are left out. The sessions must be kept with the runs and
  indexed: `honed s sync DIR --harness claude`.

`--tasks tasks.json` says which sessions did the same task. Without it, a difference may come from the tasks, and
answers say so.

## Sessions of different harnesses

Sessions of Claude, Codex, Pi, OpenCode and Antigravity can be compared in one batch. Each is read as **steps** with one
vocabulary: Claude's `Bash` and Codex's `exec_command` are both `shell`, and a skill counts as loaded whether a tool
loaded it or the agent read its `SKILL.md`.

Harnesses still differ in what they can do. Codex reads files with shell commands, so it never "uses read". `deviance`
and `global_cot`'s `outcome_steps` therefore compare sessions within a harness when enough of its sessions passed and
failed. When they cannot, the answer names the harness as a possible cause.

A session stands for its main thread. To compare subagents, select threads: `select:thread -at:root`.

## The methods

**`global_cot`** groups steps with similar text and reads each session as a route through the groups. After
[Global CoT Analysis](https://github.com/Centrattic/global-cot-analysis). `--text` chooses the text: `actions`
(default), `messages`, `all`, `thinking`, or `skills`, which groups by exact skill name. It is weaker at explaining
failure: "right order number" and "wrong order number" read alike. `--llm` adds the original's second stage, which asks a
model whether two similar groups mean the same.

**`divergent_paths`** places each session, step by step, between the average pass and the average failure. After
[Divergent Paths](https://arxiv.org/abs/2610.19614). It gives a chance, not a reason. By default a session is the plain
average of its steps, the paper's baseline. `--encoder` takes one you trained with
`representations.encoder.train_encoder`, which needs many tasks: trained on 18, it did worse than the baseline. The
paper's own encoders need OpenAI embeddings, so they work from Python only (`embeddings=`).

**`deviance`** lists exact facts (ran this program, passed this value, got an error), takes the one that best separates
passes from failures, then the next best among sessions alike on it, and stops when shuffled outcomes would do as well.
Deviance mining is [a family of techniques](https://arxiv.org/abs/1608.08252); this one is honed's own. Add facts of your
own with `facts=`. What it finds goes together with failure. Only trying a change on new sessions shows that it helps.

## What it needs, and privacy

It comes with honed. `global_cot` and `divergent_paths` download a text model (about 420 MB) on first use, which runs
on your computer. `deviance` uses no model. Only `--llm` needs more: `pip install igraph leidenalg`, left to you because
both are GPL.

Session text leaves your computer only with `--llm`, which sends redacted steps through `claude -p`. Pages and PNGs hold
redacted text from your sessions: look before you share them.
