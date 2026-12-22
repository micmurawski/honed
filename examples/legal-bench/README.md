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

## Run it

```sh
examples/legal-bench/run.sh /tmp/legal-agent 1
```

It is expensive: a round is 72 dev runs of the candidate (and 72 of the release, once per release), each graded on
about 60 criteria. The study put a 100-task test run at $120–160 with a cheaper model under test. Draw a smaller split
to try it (`honed benchmark split benchmarks/lab --test 20 --force` after shrinking dev by hand), and set `MODEL` in
`benchmarks/evolve.py`. See [Benchmarks](../../docs/guides/benchmarks.md).
