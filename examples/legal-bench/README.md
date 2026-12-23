# Evolve a legal agent against LAB

A project whose agent configuration (`project/CLAUDE.md`) is evolved against Harvey's Legal Agent Benchmark, the way
the [harness-optimization study](https://huggingface.co/spaces/joelniklaus/harness-optimization) evolved its harness:
a small dev split is the gate, a held-out test split is reported on once, and a change is kept only when it scores
better by a margin.

- `project/benchmarks/lab/benchmark.json`: the benchmark, pinned to one commit of
  [harvey-labs](https://github.com/harveyai/harvey-labs) (MIT). Its tasks are fetched into a cache on first use, not
  committed.
- `project/benchmarks/lab/split.json`: the study's 24 dev and 100 test task ids, so scores compare with its numbers.
  See `NOTICE.md` for both licences.
- `Dockerfile`: the sandbox the agent and its grader run in. See [Build the image](#build-the-image).
- `learn.sh`: the agent learns on the job, without a score. See [Learn](#learn).
- `test.sh`: the first and the last version run the same held-out tasks. See [Test](#test).
- `needs.sh`: the checks `learn.sh` and `test.sh` start with.
- `run.sh`: setup, a few rounds with the benchmark recipe (`honed/evolve/recipes/benchmark.py`), and the test report.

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

## Learn

`learn.sh` lets the agent work through LAB tasks of the dev split, one session each. The agent reflects when it sees
fit, and from those reflections honed makes the configuration's next version, which the next task uses. Nothing is
graded. Give it a folder for the experiment, outside this repository, and the model to use:

```sh
bash examples/legal-bench/learn.sh /tmp/legal-experiment --model claude-sonnet-5 --tasks 3
```

It needs Docker, the image above (`HONED_BENCHMARK_IMAGE`, default `honed-legal`), Claude Code credentials in the file
`HONED_BENCHMARK_ENV` (default `~/.config/honed/claude.env`, with `CLAUDE_CODE_OAUTH_TOKEN=...` from
`claude setup-token`), and `python3` with honed. It first lists whatever is missing.

| Option | Meaning | Default |
| --- | --- | --- |
| `--model MODEL` | The model that works on the tasks and curates | none: required at the first start |
| `--tasks N` | How many tasks to learn on | 24, the maximum |
| `--evolve-every N` | Make a new version after every N tasks | 1 |
| `--seed N` | Draws the order of the tasks | 0 |
| `--seed-config NAME` | `lab-parity` starts with LAB's `docx`, `pptx` and `xlsx` skills, `bare` with `project/CLAUDE.md` alone | `lab-parity` |
| `--timeout SECONDS` | The time limit of a task | 3600 |
| `--arm NAME` | The experiment's name | the folder's name |

It costs one agent session per task, and one curation per group of tasks that left a reflection: with the defaults, 24
sessions and at most 24 curations. A session that has to be repeated costs one more.

**To resume,** run the same command again. A session that failed, reached its time limit or a usage limit, or left a
reflection unfinished starts again from the beginning, with the same version; an evolution that failed runs again
without a new session. When a proposal was left open, the error says how to finish or discard it by hand first. An
option left out keeps its value from the first start, and one with another value is refused. So is a rebuilt image:
finish learning with the image and the honed version you started with.

Exit status 0 means that learning is finished. The command then prints honed's own measure: how many ratings in the
reflections were helpful and how many harmful, for each episode and each version. This is not LAB's score. Run again,
it prints the same and changes nothing.

## Test

`test.sh` compares what the agent started with and what it learned: the first and the last version each run the same
held-out tasks once, without the reflect skill and without learning. The runs are kept in the experiment's folder, in
`tests/`, and are not graded. Give it the folder of an experiment whose learning is finished, and try a sample first:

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
with the image you learned with.

Exit status 0 means that every run of the set you asked for is finished. Run again, the command says so and makes none.
It is refused before learning is finished, and when the last version has the first one's content, as nothing was learned.

## Run it

```sh
examples/legal-bench/run.sh /tmp/legal-agent 1
```

It is expensive: a round is 72 dev runs of the candidate (and 72 of the release, once per release), each graded on
about 60 criteria. The study put a 100-task test run at $120–160 with a cheaper model under test. Draw a smaller split
to try it (`honed benchmark split benchmarks/lab --test 20 --force` after shrinking dev by hand), and set `MODEL` in
`benchmarks/evolve.py`. See [Benchmarks](../../docs/guides/benchmarks.md).
