# Quickstart: one /evolve round on a toy project

`shelf` is a tiny command-line book tracker with a `CLAUDE.md` and one skill. One line of its `CLAUDE.md` is
wrong: it says to run the tests with `python3 tests/run_all.py`, which doesn't exist. The script works in the project
the way you would, then lets honed learn from those sessions:

1. copies `project/` into a new folder and sets it up for evolution with one command
   (`honed setup --harness claude --local`: `git init`, the evolve and reflect skills, and a commit of them; the
   workspace stays on your machine, as the project is a throwaway);
2. runs three Claude Code sessions in it, one per file in `tasks/`. They may edit files, run Python, and reflect on their
   own work with `/reflect`; other shell commands are refused;
3. runs a round (`honed evolve`): a reflector reviews `CLAUDE.md` and the skill against each session and rates the
   sections it can judge, and a curator edits the configuration from those ratings into a proposal;
4. prints the proposal, its diff, and the path of the round's report.

```sh
examples/quickstart/run.sh            # in a new temporary folder; or give one: run.sh ~/shelf
MODEL=haiku examples/quickstart/run.sh   # the three work sessions on a cheaper model
```

It needs git and Claude Code, installed and signed in. When `honed` is not on PATH, the script installs it from this
checkout with `python3 -m pip install -e` (into the active virtual environment, if there is one).
It makes real model calls: three short sessions, up to three reflections, and one curation. That takes about five minutes, and
the round costs up to about a dollar on Claude Code's default model (the report's **Token usage** tab shows what each run
cost). The sessions come on top.

Expect the testing instruction to be rated harmful and rewritten to `python3 -m unittest`, and the `add-command` skill
to be rated helpful and kept. The model decides, so the details vary from run to run. A session may also mention its new
command in `CLAUDE.md`: the round keeps that as a hand edit. The round uses the reflections the sessions made with `/reflect`, and pays only for
sessions, or long ends of them, that none covers. The published
[evolution report](https://micmurawski.github.io/honed/examples/report.html) is a separate, larger Graphify example
with four releases and parallel candidates that are merged between releases. The quickstart prints the path to its
own report. Then:

```sh
cd <the folder it printed>
honed evolve diff       # the proposal again
honed evolve apply      # install it: the next session reads the new CLAUDE.md
open <the report it printed>   # every section, its ratings, and what changed
```

In your own project the round is the same: run `honed setup` in it, work as usual, and type `/evolve` in Claude Code.
