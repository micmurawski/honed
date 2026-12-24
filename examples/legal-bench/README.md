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
- `Dockerfile`: the sandbox the agent and its grader run in: Claude Code, pandoc and Python's document libraries.
- `run.sh`: setup, a few rounds with the benchmark recipe (`honed/evolve/recipes/benchmark.py`), and the test report.

```sh
docker build -t honed-legal examples/legal-bench
examples/legal-bench/run.sh /tmp/legal-agent 1
```

It is expensive: a round is 72 dev runs of the candidate (and 72 of the release, once per release), each graded on
about 60 criteria. The study put a 100-task test run at $120–160 with a cheaper model under test. Draw a smaller split
to try it (`honed benchmark split benchmarks/lab --test 20 --force` after shrinking dev by hand), and set `MODEL` in
`benchmarks/evolve.py`. See [Benchmarks](../../docs/guides/benchmarks.md).
