# Evolve a legal agent against LAB

A project whose agent configuration (`project/CLAUDE.md`) is evolved on Harvey's Legal Agent Benchmark (LAB), in one of
two ways:

- **An experiment:** the agent learns on the job from its own reflections, without a score (`learn.sh`). Then the first
  and the last version run the same held-out tasks (`test.sh`), and LAB's own grader scores those runs. The sections
  below go through it in order, from installing honed to the scores.
- **The benchmark recipe** (`run.sh`), the way the
  [harness-optimization study](https://huggingface.co/spaces/joelniklaus/harness-optimization) evolved its harness: a
  small dev split is the gate, a held-out test split is reported on once, and a change is kept only when it scores
  better by a margin. See [Run the benchmark recipe](#run-the-benchmark-recipe).

This folder holds:

- `project/benchmarks/lab/benchmark.json`: the benchmark, pinned to one commit of
  [harvey-labs](https://github.com/harveyai/harvey-labs) (MIT). Its tasks are fetched into a cache on first use, not
  committed.
- `project/benchmarks/lab/split.json`: the study's 24 dev and 100 test task ids. See `NOTICE.md` for both
  licences.
- `Dockerfile`: the sandbox the agent and its grader run in. See [Build the image](#build-the-image).
- `learn.sh`: the agent learns on the job, without a score. See [Learn](#learn).
- `test.sh`: the first and the last version run the same held-out tasks. See [Test](#test).
- `needs.sh`: the checks `learn.sh` and `test.sh` start with.
- `run.sh`: setup, a few rounds with the benchmark recipe (`honed/evolve/recipes/benchmark.py`), and the test report.

What an experiment costs:

| Step | A trial of 3 tasks | Everything |
| --- | --- | --- |
| `learn.sh --tasks 3`, or without `--tasks` | 3 sessions, at most 3 curations | 24 sessions, at most 24 curations |
| `test.sh --sample 3`, or without `--sample` | 6 sessions | 200 sessions |
| Grading by hand, with LAB's two judges | about 720 verdicts | about 24,000 verdicts |

## Install honed

You need git, Docker (running), Python 3.11 or later, and Claude Code on this machine, which makes the agent's token.
Clone this repository and install honed from it into a virtual environment:

```sh
git clone https://github.com/micmurawski/honed && cd honed
python3 -m venv .venv && . .venv/bin/activate
python3 -m pip install -e .
```

Run the commands below from the repository's root, with this environment active.

## Build the image

From the root of this repository:

```sh
docker build -t honed-legal examples/legal-bench
```

The image holds a pinned Claude Code, pandoc 3.11, LibreOffice, and the Node and Python tools that LAB's `docx`, `pptx`
and `xlsx` skills call. It also holds `honed`, which the agent reflects with: by default the published release with
this checkout's version number. For unreleased work, name another one with the build argument `HONED`, either a git
reference that is pushed (a branch, a tag or a commit):

```sh
docker build -t honed-legal --build-arg HONED=git+https://github.com/micmurawski/honed@main examples/legal-bench
```

or a wheel of this checkout, built into the example's folder, where the build finds it (delete it afterwards):

```sh
python3 -m pip wheel --no-deps --wheel-dir examples/legal-bench .
docker build -t honed-legal --build-arg HONED=./honed-0.4.3-py3-none-any.whl examples/legal-bench
```

An experiment needs the same honed version in the image as on this machine. The check compares version numbers only:
unreleased code whose number has not changed passes it, so rebuild the image yourself when that code changes. Docker
reuses the layer of a git reference it has already installed: name a commit, or add `--no-cache`, to get a branch's
newest code.

## Write the credentials file

The agent in the container signs in with a token of your Claude account. `claude setup-token` prints one. Put it in
`~/.config/honed/claude.env`, on one line without quotes:

```text
CLAUDE_CODE_OAUTH_TOKEN=...
```

Keep the file to yourself: `chmod 600 ~/.config/honed/claude.env`. To keep it elsewhere, set `HONED_BENCHMARK_ENV` to
its path. Everything in it is given to the agent's container, so the judges' keys for grading do not belong there.

## Learn

`learn.sh` lets the agent work through LAB tasks of the dev split, one session each. The agent reflects when it sees
fit, and from those reflections honed makes the configuration's next version, which the next task uses. Nothing is
graded. Give it a folder for the experiment, outside this repository, and the model to use:

```sh
bash examples/legal-bench/learn.sh /tmp/legal-experiment --model claude-sonnet-5-6 --tasks 3
```

It needs Docker, the image above (`HONED_BENCHMARK_IMAGE`, default `honed-legal`), the credentials file above
(`HONED_BENCHMARK_ENV`, default `~/.config/honed/claude.env`), and `python3` with honed. It first lists whatever is
missing.

| Option | Meaning | Default |
| --- | --- | --- |
| `--model MODEL` | The model that works on the tasks and curates | none: required at the first start |
| `--tasks N` | How many tasks to learn on | 24, the maximum |
| `--evolve-every N` | Make a new version after every N tasks | 1 |
| `--recipe FILE` | A script that chooses which episodes and reflections each new version is made from (`choose_episodes`, `choose_reflections`) | all of the N tasks' |
| `--seed N` | Draws the order of the tasks | 0 |
| `--seed-config NAME` | `lab-parity` starts with LAB's `docx`, `pptx` and `xlsx` skills, `bare` with `project/CLAUDE.md` alone | `lab-parity` |
| `--timeout SECONDS` | The time limit of a task | 3600 |
| `--arm NAME` | The experiment's name | the folder's name |

It costs one agent session per task, and one curation per group of tasks that left a reflection: with the defaults, 24
sessions and at most 24 curations. A session that has to be repeated costs one more.

**To resume,** run the same command again. A session that failed, reached its time limit or a usage limit, or left a
reflection unfinished starts again from the beginning, with the same version; an evolution that failed runs again
without a new session. When a stop left a proposal open or a release half made, the error lists the commands to run
first, in the experiment's `project/` folder: they release the proposal, drop it, or remove what was left. A release
that only was not installed yet is installed for you. An option left out keeps its value from the first start, and one
with another value is refused. So is a rebuilt image: finish learning with the image and the honed version you started
with.

Exit status 0 means that learning is finished. The command then prints honed's own measure: how many ratings in the
reflections were helpful and how many harmful, for each episode and each version. This is not LAB's score. Run again,
it prints the same and changes nothing.

## Test

`test.sh` compares what the agent started with and what it learned: the first and the last version each run the same
held-out tasks once, without the reflect skill and without learning. The runs are kept in the experiment's folder, in
`tests/`, and are not graded: you do that [by hand](#grade-by-hand) afterwards. Give it the folder of an experiment
whose learning is finished, and try a sample first:

```sh
bash examples/legal-bench/test.sh /tmp/legal-experiment --sample 3
```

It needs what `learn.sh` needs, and lists whatever is missing. The model and the time limit are the experiment's.

| Option | Meaning | Default |
| --- | --- | --- |
| `--sample N` | Run only N tasks, the same ones for both versions; a larger sample contains a smaller one | all 100 tasks |
| `--parallel N` | How many runs are made at once | 4 |

It costs two agent sessions per task, one for each version: 200 sessions for the whole test, 6 for `--sample 3`. A run
that fails is tried again, at most twice, and each try costs one more. One that reaches its time limit is a result,
and is not tried again. The command prints how many new runs it will make before it starts.

**To resume,** run the same command again. Finished runs are kept, and only the missing ones are made. So a larger
sample, or the whole test after a sample, also costs only the runs it adds. A usage limit, or a run that failed three
times, stops the test: no other run starts, and those under way are finished and kept. A rebuilt image is refused: test
with the image you learned with. So is anything else that would make new runs differ from the finished ones, such as a
last version you changed by hand, or a newer honed that runs tasks in another way.

Exit status 0 means that every run of the set you asked for is finished. Run again, the command says so and makes none.
It is refused before learning is finished, and when the last version has the first one's content, as nothing was learned.

## Grade by hand

LAB's own grader, `lab_core.evaluation.run_eval`, scores the test runs. You start it yourself, from the LAB checkout
that honed has already fetched into its cache at the pinned commit.

**What it needs,** on this machine and not in the image:

- Python 3.12 or 3.13, with the libraries the grader imports, in an environment of its own:

  ```sh
  python3.12 -m venv ~/.venvs/lab-grading
  ~/.venvs/lab-grading/bin/python -m pip install anthropic==2.18.0 "openai>=1.50.0" "google-genai>=1.51.0" httpx \
      pdfplumber markitdown openpyxl python-pptx pandas matplotlib seaborn
  ```

  Never install `lab-core` from PyPI: the package of that name there is not Harvey's. LAB's code needs no installing,
  as Python finds `lab_core` in the checkout it is started from.
- pandoc 3.5 or later on the `PATH`, to read `.docx` files. Check with `pandoc --version`: a Linux distribution's
  package is often older than pandoc's [releases](https://github.com/jgm/pandoc/releases).
- The judges' keys, in a file apart from the agent's credentials: `~/.config/honed/judges.env` (`chmod 600` it too).
  LAB's standard judges, `claude-sonnet-4-6` and `gpt-5.5`, need both keys:

  ```text
  ANTHROPIC_API_KEY=...
  OPENAI_API_KEY=...
  ```

**What it reads and writes,** in the checkout, for a run you name `<run-id>`:

| Path in the checkout | What it is |
| --- | --- |
| `tasks/<task>/task.json` | The task and its criteria, already there |
| `results/<run-id>/output/` | The run's deliverables: you copy them here |
| `results/<run-id>/scores_<judge>.json` | Written with two judges, one file for each |
| `results/<run-id>/scores_dual.json` | Written with two judges: their average. Missing when a criterion stayed ungraded |
| `results/<run-id>/scores.json` | Written with a single judge |

**The command** for one run, from the checkout's root, with the grading environment's `python` and the keys exported:

```sh
python -m lab_core.evaluation.run_eval --run-id <run-id> --task <task>
```

`--judges MODEL [MODEL]` names one or two other judges.

**All runs of a test.** `tests/runs.jsonl` in the experiment's folder has a line for each finished run: its task, its
version (`first` or `last`), and its folder under `tests/`, where `project/output/` holds the deliverables. Save this
script as `grade-by-hand.sh`, outside this repository, with your experiment's absolute path in it:

```sh
EXPERIMENT=/tmp/legal-experiment
LAB="${HONED_BENCHMARK_CACHE:-$HOME/.cache/honed/benchmarks}/github-com-harveyai-harvey-labs-d2c8fbbb91f3"
PYTHON="$HOME/.venvs/lab-grading/bin/python"

set -a; . "$HOME/.config/honed/judges.env"; set +a
cd "$LAB" || exit 1
"$PYTHON" -c 'import json, sys
for run in map(json.loads, sys.stdin): print(run["version"], run["task"], run["folder"])' \
    < "$EXPERIMENT/tests/runs.jsonl" |
while read -r version task folder; do
  id="$version-$(printf %s "$task" | tr / _)"
  scores="$EXPERIMENT/scores/$id"
  [ -f "$scores/scores_dual.json" ] && continue  # Graded already.
  rm -rf "results/$id" && mkdir -p "results/$id/output" "$scores"
  cp -R "$EXPERIMENT/tests/$folder/project/output/." "results/$id/output/"
  "$PYTHON" -m lab_core.evaluation.run_eval --run-id "$id" --task "$task" < /dev/null
  cp "results/$id"/scores*.json "$scores/"
  [ -f "$scores/scores_dual.json" ] || echo "Not graded: $task, $version version" >&2
done
```

Then run `bash grade-by-hand.sh`. It grades copies, so the runs stay as they are. It keeps the scores in the
experiment's folder, in `scores/`: honed may fetch its cached checkout again, and `results/` would be lost with it.

It costs one verdict per criterion from each judge. A task has about 60 criteria, so with two judges a run takes about
120 verdicts: about 720 for `--sample 3`, 24,000 for the whole test. They are billed to the two API keys.

**To resume,** run it again. It skips the runs that have a `scores_dual.json`, and grades the others from the
beginning. If you use a single judge, put `scores.json` in its place in the script.

**The result.** For each task, compare `scores_dual.json` in `scores/first-<task>/` (what the agent started with) and
in `scores/last-<task>/` (what it learned), where `_` stands for each `/` in the task's id. Compare only tasks whose
two runs are both graded, by the same judges. honed does not add these scores up.

## What differs from LAB's harness

The agent gets LAB's text, documents and folders and, with `lab-parity`, its skills. But it is Claude Code, not LAB's
own agent. Keep these differences in mind when you compare your scores with ones from LAB's harness:

- LAB's text is in the prompt, not in the system prompt.
- The skills load when the agent needs them. LAB puts their manuals in the system prompt.
- There is no `finish` tool: Claude Code ends its session itself.
- The container has network access.

## Run the benchmark recipe

`run.sh` is the other way to evolve the configuration: a score decides which changes are kept. honed's own grader gives
that score, so it does not compare with LAB's. It needs the same image and credentials file, and the `honed` command
on the `PATH`. Give it a folder for the project and the number of rounds:

```sh
examples/legal-bench/run.sh /tmp/legal-agent 1
```

It is expensive: a round is 72 dev runs of the candidate (and 72 of the release, once per release), each graded on
about 60 criteria. The study put a 100-task test run at $120–160 with a cheaper model under test. To try rounds
cheaply, set `HONED_BENCHMARK_SAMPLE=2`: they then use 2 dev tasks (the 100 test runs at the end stay). The models are
in `benchmarks/lab/benchmark.json`, under `setup`; what the rounds do is in `benchmarks/evolve.py`. See
[Benchmarks](../../docs/guides/benchmarks.md).
