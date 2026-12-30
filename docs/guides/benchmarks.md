# Evolve against a benchmark

A benchmark is a set of cases with a grader. Each candidate configuration runs the same cases, graded the same way,
so you can tell whether a change made the agent better. Keep the benchmark in the project's repository, beside the
agent it judges: `benchmark.json` says where the cases come from, and `split.json` says which of them a loop may learn
from.

```text
benchmarks/lab/benchmark.json   the source, pinned; its format; runs per split; how to score
benchmarks/lab/split.json       which case ids are dev (learned from) and test (held out)
```

`examples/legal-bench` is a complete example for Harvey's Legal Agent Benchmark (LAB). [The design
note](../development/benchmarks.md) explains the choices, and what the harness-optimization study did with LAB.

## benchmark.json

```json
{
  "name": "lab",
  "source": {"git": "https://github.com/harveyai/harvey-labs",
             "commit": "d2c8fbbb91f381591e27ce7ed08d2a22969b0a00", "paths": ["lab_core", "tasks"], "license": "MIT"},
  "format": "lab",
  "split": "split.json",
  "runs": {"dev": 3, "test": 1},
  "setup": {"harness": "claude", "model": "claude-sonnet-5-6", "judge": "claude-sonnet-5-6",
            "grading": "agentic", "image": "honed-legal", "timeout": 3600},
  "score": {"pooled": 1.0, "all_pass": 0.0, "tokens_per_million": 0.005, "min_delta": 0.01}
}
```

- **`source`:** a git repository pinned to a full commit hash. On first use, only that commit and only `paths` are
  fetched, into `~/.cache/honed/benchmarks` (or `HONED_BENCHMARK_CACHE`). If you add a path later, the source is
  fetched again. Alternatively, `{"path": "data"}` points to a folder committed beside the manifest.
- **`format`:**
  - `lab`: one case per `tasks/**/task.json`, with the task's `documents/` as input files. Each rubric criterion
    becomes an assertion on the deliverables it names, which the agent must save at the top level of `output/`.
    `source.paths` must include `lab_core`, which holds LAB's own task text. A task with a `docs_dir` is refused when
    it is selected to run.
  - `evals`: an `evals.json` in the [evaluating-skills](verification.md#evals) format, with `benchmark` in place of
    `skill_name`.
- **`runs`:** how many times each case runs, per split. Three dev trials halve the noise of one.
- **`setup`:** how the cases are run and graded. Rounds and `honed benchmark test` both read it, because two scores
  compare only when everything here is the same:
  - `harness` and `model`: what runs the cases. A weaker model leaves more to learn.
  - `judge` and `grading`: the model that grades, and how. `agentic` (the default) is an agent that reads the
    deliverables in the sandbox. `procedural` converts them to text there and makes one direct, cached call per
    criterion, which is much cheaper on a long rubric. It needs `pip install 'honed[api]'` and `ant auth login` (or a
    key).
  - `image`: the Docker image. It needs the harness and the tools the cases' files need;
    `examples/legal-bench/Dockerfile` adds pandoc and Python's document libraries.
  - `timeout`: seconds a case may take.
  - **Name both models.** A harness's default model changes over time, so without a name no run starts. Neither does one
    in an image or with a harness version that honed cannot tell.
  - What differs by machine is in the environment: `HONED_BENCHMARK_ENV`, the credentials file (default
    `~/.config/honed/claude.env`), and `HONED_BENCHMARK_IMAGE`, another name for the image.
- **`score`:**
  - A configuration scores
    `pooled × pooled pass rate + all_pass × all-pass rate − tokens_per_million × tokens per run / 1e6`.
  - `all_pass` is 0 by default: the rate is reported, not scored. It is sparse, so one lucky run can move it by more
    than the margin.
  - Tokens are averaged over the runs that reported them. A run stopped by its time limit reports none, and is not
    counted as free. If one side has no token counts at all, tokens are left out of the comparison.
  - A candidate is proposed only when its score beats the release's by `min_delta`.
  - Optionally, `significance` (e.g. `0.1`) also requires the gain to hold case by case. A one-sided sign test
    counts the cases the candidate did better and worse on, and must reach that level. On 24 cases, a gain that one
    lucky case carries does not pass.
  - Both scores are computed from raw results every time, so changing the weights never compares old scores with
    new ones.

## split.json

```json
{"splits": {"dev": ["antitrust-competition/draft-pre-notification-briefing-paper", "…"], "test": ["…"]},
 "held_out": ["test"],
 "source": {"git": "https://github.com/harveyai/harvey-labs", "commit": "d2c8fbbb91f381591e27ce7ed08d2a22969b0a00"},
 "seed": 20260611}
```

The ids are the contract: commit them, and don't redraw a split that results were reported on. `honed benchmark
check` fetches the source if needed, checks every id against it, and prints each split's fingerprint.

To draw your own split:

```sh
honed benchmark split benchmarks/lab --by area --test 100 --seed 1
```

- **dev:** one case per value of `--by`, spread over the size quartiles.
- **test:** first the hardest case on each `--harder` key (criteria, documents, deliverables, bytes), then at least
  one case per value of `--by`. The rest are chosen so the split follows the whole benchmark's proportions on each
  `--balance` key.
- `--keep-dev` keeps a frozen dev split and draws only test.
- The command prints each split's proportions beside the whole benchmark's.

## A round

Write a script that builds on honed's benchmark recipe, `benchmarks/evolve.py`, and run rounds with it:

```python
BASE = "benchmark"
```

That is all of it until you [change something](#make-it-yours).

```sh
honed evolve --recipe benchmarks/evolve.py
honed evolve apply          # when it proposes a change
```

A round:

1. Checks the benchmark against its source, and checks that the release quotes no test case.
2. Runs the release on dev, `runs` times per case, in the sandbox. This happens once per release and `setup`: later
   rounds reuse the runs, and another model, judge or image makes new ones.
3. Picks runs to reflect on: by default the worst run of each of the `REFLECT_ON` cases the release did worst on
   ([`choose_runs`](#make-it-yours)). For each, a reflector gets the run's session, with every criterion it failed and
   the grader's evidence.
4. A curator makes **one** change. Its prompt asks for a mechanism that fixes failures across cases, and forbids
   copying any case's facts into the configuration.
5. **Guard:**
   - A change that quotes a test case is refused.
   - With `REFUSE_DEV_QUOTES`, so is one that quotes a dev case.
   - The scan reads everything that is installed: context, skills, hooks, MCP servers, rules, workflows, commands and
     extensions. It finds copied text, not paraphrases.
   - Wording that several cases share ("PASS if the memo identifies…") is not counted as a quote.
6. Runs the change on dev. The round proposes it only if its score beats the release's by `min_delta` (and, with
   `significance`, case by case). The decision is in the round's `decision.json`, with the case-by-case comparison:
   - wins, losses and ties;
   - the mean per-case gain, with a bootstrap interval;
   - the sign test's p-value.
7. Remembers a refusal. A change that did not score better, or that quotes a case, is recorded with its verdict and
   scores in the workspace's `rejections.jsonl`, and the next rounds' curators are shown it. A round stopped by runs
   without a result records nothing: that is no verdict on the change.

With `CANDIDATES = 2` (or more), the round curates several candidates. Each one works from its share of the
reflections (the i-th takes every N-th), so they differ. Each runs on dev, and the decision is per candidate:

- If more than one beats the release, `MERGER` merges them: by default an agentic `Merger(RUNTIME)`;
  `ProceduralMerger("first")` merges with git and needs no model.
- The merge runs on dev too, and the best-scoring winner is proposed. On a tie, the first wins: the smallest change.
- `decision.json` lists every decision.
- Each candidate costs a dev run of the split. Price the round with `honed benchmark estimate --candidates`.

A run without a result (the harness, sandbox, provider or grader failed; see
[Verification](verification.md#what-runs)) is in no score. While the release or a candidate has one, nothing is
promoted: a hard case missing from one side would raise its score. The next round makes only those runs again.

What is recorded:
- **Committed:** every dev run's summary, to the configuration's `verifications.jsonl`. The report's [Lineage
  view](report.md#lineage) then places each candidate by its dev score (the loop's own score, by default), including
  candidates not promoted. `honed benchmark test` records its held-out run too, which the view marks without
  scoring by it.
- **Kept locally:** the runs, under `.honed/cache/benchmarks/<benchmark>-dev/<content>-<setup>/`, both
  hashes. `.honed/cache/rounds.jsonl` has a line for each call: the recipe's files by hash, honed's version, what came
  of it and what it spent.

Settings of the recipe, which a script can set:
- `RUNTIME`: the harness that reflects and curates.
- `SANDBOX`: a `Docker(...)` of your own, instead of the `setup`'s image with the credentials file.
- `PARALLEL`, `RETRIES` and `TIMEOUT` (of a reflection or curation).

## A loop

`honed evolve loop` runs such rounds one after the other, as the recipe's [`loop`](#make-it-yours) says. The one it comes
with releases each winner before the next round starts:

```sh
honed evolve loop --recipe benchmarks/evolve.py --rounds 10 --budget 50
```

Nobody reviews a change between rounds, so the loop is stricter than a round of its own:

- **A winner must also gain on cases no round has used.** Winning on dev is partly luck, and more so the more changes
  are tried there. The winner and the release both run on cases drawn at random from outside every split, as many as dev
  has and as often. The change is released only if it scores above the release there too. `CONFIRM` in the recipe sets
  how many. Each decision draws new cases; when too few are left, a round says so and spends nothing. A recipe that does
  not confirm a winner leaves it open for you, and the loop stops.
- **It needs a cap.** `--budget` (USD) or `--budget-tokens` caps what this command spends on runs, grading, reflections
  and curations. A step that earlier runs price above what is left does not start. Once the cap is reached no new run
  starts, but those under way finish, so up to `PARALLEL` runs may go over. `--budget` needs a harness that reports its
  cost, which `procedural` grading does not: use tokens there. A run that reports nothing, such as one stopped by its
  time limit, is counted as the dearest one so far.
- **It stops by itself** after `--rounds`, after 3 rounds in a row that release nothing (`--patience`), at the cap, or
  at a usage limit. After the last two the round stays open, and the same command carries on with it.

The loop installs each release in the project, never pushes, and never runs the test split. Report on the last release
once with `honed benchmark test`. The report marks the runs on fresh cases as held out: they place no node, and no
curator reads them.

A round with a winner costs three times what running dev once does: the change on dev, then the change and the release
on as many fresh cases. The first round also runs the release on dev. Try the recipe by hand first: a loop repeats
whatever a single round does, wrong or right.

## Make it yours

A script with `BASE = "benchmark"` holds only what differs from honed's recipe. It runs inside that recipe: a name it
defines replaces the recipe's, and it uses the recipe's other names (`WITH_SKILL`, `REFLECT_ON`) without importing them.

The strategy is three functions. What they do as shipped is only a default:

| Function | Decides | As shipped |
| --- | --- | --- |
| `choose_runs(evolution, runs)` | Which of the release's dev runs are reflected on | The worst run of the `REFLECT_ON` worst cases |
| `choose_reflections(evolution, reflections)` | Which reflections the curator works from | All of them |
| `loop(rounds)` | What `honed evolve loop` does after each round | Release what is confirmed; stop after `--patience` rounds without a release |

Reflect on the cases whose runs disagree most, instead of the worst ones:

```python
BASE = "benchmark"


def choose_runs(evolution, runs):
    rates = {}
    for run in runs.of(WITH_SKILL):
        if run.error is None:
            rates.setdefault(run.eval_id, []).append(run)
    spread = lambda case: max(r.grading.pass_rate for r in case) - min(r.grading.pass_rate for r in case)
    cases = sorted(rates.values(), key=spread, reverse=True)[:REFLECT_ON]
    return [min(case, key=lambda run: run.grading.pass_rate) for case in cases]
```

Try two candidates a round once progress stalls, and stop after three releases:

```python
BASE = "benchmark"


def loop(rounds):
    global CANDIDATES
    released = 0
    for proposal in rounds:          # Each step runs a round.
        if proposal.confirmed:
            rounds.release()
            released += 1
            if released == 3:
                return "three releases"
        elif proposal.version is None:
            CANDIDATES = 2           # The recipe is loaded once, so this holds for the next rounds.
```

What a script can define:

- **Any setting or function of the recipe**, e.g. `REFLECT_ON = 3`, `CONFIRM`, `CURATE` or a `decide` of your own. The
  [recipe](https://github.com/micmurawski/honed/blob/main/honed/evolve/recipes/benchmark.py) lists them.
- **Helpers of its own**, named with an underscore first.
- **Prompts:** `prompts/reflect.md` and `prompts/curate.md` beside the script replace honed's.

A name the recipe lacks is refused, so a misspelled one cannot be ignored. So is a step (`guard`, `verify`, …): to
change the steps themselves, copy the whole recipe. `BASE` can also be the path of another script, from this one's
folder.

A script follows honed's recipe when you upgrade honed; a copy stays as it is. Either way `rounds.jsonl` records the
hashes of what ran.

In a loop:

- `rounds.release()` releases and installs the open proposal, `rounds.refuse(reason)` drops it and tells later curators
  why, and leaving it open ends the loop. `rounds.done` lists the finished rounds.
- **honed keeps the limits.** The cap, usage limits and `--rounds` end the loop whatever the function does, and nothing is
  pushed. An unconfirmed change needs `rounds.release(unconfirmed=True)`.
- **The cap counts what the recipe reports** with `evolution.spend(usage, what)`. Report the model calls you add. The
  loop says so when a round used a model and reported nothing.
- **The function starts anew** when the command carries on after a cap or a limit, so its own counters do too.

The ratings of a reflection that `choose_reflections` leaves out still count in the outline the curator sees. Leave its
run out in `choose_runs` to keep it away from the curator altogether.

## The test split

The loop never reads test: `Suite.evals("test")` refuses. Report on it once per release:

```sh
honed benchmark test benchmarks/lab
```

It runs and grades as `setup` says, like the dev runs. `--model`, `--judge`, `--harness` and `--image` change that for
once; the score then compares with no dev score.

It first checks that the release quotes no test case. It then runs the split, records the result like any
verification, and prints the pooled and all-pass rates. A second run on the same configuration is refused unless you
pass `--again`, and every run stays recorded. A test split that is run often turns into a dev split.

Curators and mergers do not see held-out results: `verifications.jsonl` in their clone lacks those runs. The branch
keeps them, and so does the clone's git history, which an agent that can run git could still read.

## Replaying a fix

Some fixes act only on what a run left behind: for example, a hook that moves the deliverables to where the grader
reads them. Such a fix can be measured on runs already made, without running the agent again. That costs grading
only:

```text
honed benchmark replay benchmarks/lab .honed/cache/benchmarks/lab-dev/<content>-<setup> \
    --fix 'mkdir -p output && mv -n *.docx output/ 2>/dev/null; true'
```

Each run's project is copied, and the fix runs in the copy (writable, in Docker). The copy is graded again, and
`benchmark.json` compares the fixed runs with the originals.

- Use the judge the runs were graded with (`--judge`), or the comparison mixes two judges.
- Replay tells you whether a mechanism is worth adding as a hook. A fix that would change how the agent works, such
  as an instruction, still needs real runs.

In code, `honed.verification.replay(Benchmark.load(folder), evals, fix, grader, into=…)` does the same. There, `fix`
can be a shell command or a function of the project folder.

## In code

```python
from honed.benchmark import Suite, decide
from honed.verification import Verifier

suite = Suite.load("benchmarks/lab")
dev = suite.evals("dev")                                    # Evals(benchmark="lab-dev")
result = Verifier("claude", sandbox=SANDBOX).verify(candidate, dev, baseline=release, runs=suite.runs("dev"),
                                                    into="out/dev", parallel=4, retries=2, keep_sessions=True)
decision = decide(result.summary("with_skill"), result.summary("baseline"), suite.manifest.score)
```

## Cost

LAB is expensive:
- **A dev round:** 72 runs of the candidate (24 cases × 3) and their grading, about 4,400 criterion judgements.
- **The release's runs:** once per release.
- **For comparison:** the study put one 100-task test run at $120–160 with an open model under test and one judge
  call per criterion.

Try a small split first: a hand-made dev of 4–6 cases and `"runs": {"dev": 1}`.

Price a round before it runs. `honed benchmark estimate benchmarks/lab` gives the runs and criteria a round makes,
priced from earlier runs of the same benchmark (the agent's and the grader's usage, from each run's `timing.json` and
`grading.json`). The recipe logs the same estimate at the start of a round. `BUDGET` (USD) or `BUDGET_TOKENS` stops it
before any run when the estimate is higher. A first round has no history, so it is counted but not priced, and its runs
price the next one. A harness that reports no cost (Claude Code in some setups) is priced in tokens only.
