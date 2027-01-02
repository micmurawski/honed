"""``honed benchmark``: check a benchmark kept in a repository, draw its split, and run its held-out split once."""

from __future__ import annotations

import json
from pathlib import Path

import click

from honed.sandbox import Docker
from honed.utils import AliasedGroup

from .setup import RunSetup
from .split import Split, build, proportions
from .suite import MANIFEST, HeldOutError, Suite

FOLDER = click.Path(exists=True, file_okay=False, path_type=Path)


def _suite(folder: Path) -> Suite:
    if not (folder / MANIFEST).is_file():
        raise click.ClickException(f"no {MANIFEST} in {folder}")
    return Suite.load(folder)


def _setup(suite: Suite, *, harness: str | None = None, model: str | None = None,
           judge: str | None = None) -> RunSetup:
    """The benchmark's setup, with what a command's options say instead."""
    given = {"harness": harness, "model": model, "judge": judge, "grading": "procedural" if judge else None}
    return suite.manifest.setup.model_copy(update={name: value for name, value in given.items() if value is not None})


def _docker(suite: Suite, image: str | None, env_file: str | None) -> Docker:
    try:
        return suite.manifest.setup.sandbox(image=image, env_file=env_file)
    except ValueError as error:
        raise click.ClickException(str(error)) from None


@click.group(name="benchmark", cls=AliasedGroup, aliases=["b", "bench"])
def benchmark() -> None:
    """Benchmarks kept in a repository (benchmark.json and split.json): see docs/guides/benchmarks.md."""


@benchmark.command("check", aliases=["c"])
@click.argument("folder", type=FOLDER)
def check_command(folder: Path) -> None:
    """Fetch the source if needed, and check the split against it."""
    suite = _suite(folder)
    every = suite.all()
    click.echo(f"{suite.name}: {len(every.evals)} case(s) in {suite.fetch()}")
    if suite.split is not None:
        for name, ids in suite.split.splits.items():
            held = " (held out)" if name in suite.split.held_out else ""
            click.echo(f"  {name}: {len(ids)} case(s), fingerprint {suite.split.fingerprint(name)}{held}")
    problems = suite.check()
    for problem in problems:
        click.echo(f"  problem: {problem}", err=True)
    if problems:
        raise SystemExit(1)


@benchmark.command("split", aliases=["sp"])
@click.argument("folder", type=FOLDER)
@click.option("--by", default="area", show_default=True, help="One dev case per value of this key; all in test.")
@click.option("--test", type=int, default=100, show_default=True, help="How many cases test holds.")
@click.option("--harder", multiple=True, default=("criteria", "documents", "deliverables", "bytes"),
              show_default=True, help="Keys where more is harder: test gets the hardest case of each.")
@click.option("--balance", multiple=True, default=("work_type", "bytes_quartile"), show_default=True,
              help="Keys test follows the whole benchmark's proportions of.")
@click.option("--size", default="bytes", show_default=True, help="The numeric key dev spreads over.")
@click.option("--seed", type=int, default=0, show_default=True)
@click.option("--keep-dev", is_flag=True, help="Keep the dev split there is (a frozen gate); draw only test.")
@click.option("--force", is_flag=True, help="Replace a split there is.")
def split_command(folder: Path, by: str, test: int, harder: tuple[str, ...], balance: tuple[str, ...], size: str,
                  seed: int, keep_dev: bool, force: bool) -> None:
    """Draw dev and test from the source and write split.json."""
    _split(folder, by, test, harder, balance, size, seed, keep_dev, force)


def _split(folder: Path, by: str, test: int, harder: tuple[str, ...], balance: tuple[str, ...], size: str,
           seed: int, keep_dev: bool, force: bool) -> None:
    suite = _suite(folder)
    target = folder / suite.manifest.split
    if target.is_file() and not (force or keep_dev):
        raise click.ClickException(f"{target} exists: a committed split is a contract; pass --force to replace it")
    cases = suite.cases()
    dev = suite.split.splits.get("dev") if keep_dev and suite.split is not None else None
    drawn = build(cases, by=by, test=test, harder=harder, balance=balance, size=size, seed=seed, dev=dev)
    split = Split(splits=drawn, held_out=["test"], source=suite.manifest.source.describe(), seed=seed,
                  built_by=f"honed benchmark split --by {by} --test {test} --seed {seed}")
    target.write_text(json.dumps(split.model_dump(), indent=2) + "\n", encoding="utf-8")
    click.echo(f"wrote {target}: dev {len(drawn['dev'])}, test {len(drawn['test'])}")
    for key in (by, *balance):
        click.echo(f"  {key}: all {proportions(cases, [c['id'] for c in cases], key)}")
        click.echo(f"  {' ' * len(key)}  test {proportions(cases, drawn['test'], key)}")


@benchmark.command("estimate", aliases=["e"])
@click.argument("folder", type=FOLDER)
@click.option("--project", type=click.Path(exists=True, file_okay=False, path_type=Path), default=Path("."),
              show_default=True, help="The project whose earlier runs (.honed/cache/benchmarks) price the round.")
@click.option("--split", "split_name", default="dev", show_default=True)
@click.option("--candidates", type=int, default=1, show_default=True, help="Configurations the round runs.")
def estimate_command(folder: Path, project: Path, split_name: str, candidates: int) -> None:
    """What running a split costs, from the earlier runs of this benchmark."""
    from .budget import estimate_round, history

    suite = _suite(folder)
    subject = suite.subject(split_name)
    runs = history(project.resolve() / ".honed" / "cache" / "benchmarks" / suite.subject("dev"))
    evals = suite.all().select(suite._ids(split_name), benchmark=subject)  # Counted, not read.
    click.echo(f"{subject}: {estimate_round(evals, suite.runs(split_name), runs, candidates=candidates)}")


@benchmark.command("replay", aliases=["r"])
@click.argument("folder", type=FOLDER)
@click.argument("runs", type=click.Path(exists=True, file_okay=False, path_type=Path))
@click.option("--fix", required=True, help="A shell command run in each run's project (a copy), e.g. one that moves "
                                           "the deliverables where the grader reads them.")
@click.option("--into", type=click.Path(file_okay=False, path_type=Path), help="Default: next to RUNS, -replay-N.")
@click.option("--image", help="The Docker image the fix and the grader run in.")
@click.option("--env-file", help="Variables for the container.")
@click.option("--harness", type=click.Choice(["claude", "codex"]), help="The grader's harness, without --judge.")
@click.option("--judge", help="Grade procedurally with this Claude model. Use the judge RUNS were graded with.")
def replay_command(folder: Path, runs: Path, fix: str, into: Path | None, image: str | None,
                   env_file: str | None, harness: str | None, judge: str | None) -> None:
    """Grade RUNS (a benchmark's runs folder) again after FIX, without running the agent: what the fix would score.
    An option left out is as "setup" in benchmark.json says."""
    from honed.verification import Benchmark, replay

    suite = _suite(folder)
    source = Benchmark.load(runs)
    evals = suite.all().select([str(run.eval_id) for run in source.runs], benchmark=source.skill)
    grader = _setup(suite, harness=harness, judge=judge).verifier(_docker(suite, image, env_file)).grader
    target = into
    number = 1
    while target is None or (into is None and target.exists()):
        target, number = runs.parent / f"{runs.name}-replay-{number}", number + 1
    result = replay(source, evals, fix, grader, into=target)
    before, after = result.summary(result.configurations[1]), result.summary(result.configurations[0])
    click.echo(f"{source.skill}: pooled {before['pooled_pass_rate']['mean']:.1%} → "
               f"{after['pooled_pass_rate']['mean']:.1%}, all-pass {before['all_pass_rate']['mean']:.1%} → "
               f"{after['all_pass_rate']['mean']:.1%} ({target / 'benchmark.json'})")


@benchmark.command("test", aliases=["t"])
@click.argument("folder", type=FOLDER)
@click.option("--project", type=click.Path(exists=True, file_okay=False, path_type=Path), default=Path("."),
              show_default=True, help="The project whose installed release is tested.")
@click.option("--split", "split_name", default="test", show_default=True)
@click.option("--image", help="The Docker image the agent and the grader run in.")
@click.option("--env-file", help="Variables for the container (default: ~/.config/honed/claude.env).")
@click.option("--harness", type=click.Choice(["claude", "codex", "pi", "opencode"]))
@click.option("--model", help="The model the agent under test runs.")
@click.option("--parallel", type=int, default=4, show_default=True)
@click.option("--judge", help="Grade procedurally with this Claude model, one cached call per criterion.")
@click.option("--again", is_flag=True, help="Run it though this release was run on the split already.")
@click.option("--max-runs", type=click.IntRange(min=1), help="Make at most this many new runs now; run the command "
                                                             "again to carry on.")
def test_command(folder: Path, project: Path, split_name: str, image: str | None, env_file: str | None,
                 harness: str | None, model: str | None, parallel: int, judge: str | None, again: bool,
                 max_runs: int | None) -> None:
    """Run the held-out split once on the project's release, and record it (verifications.jsonl).

    It is run and graded as "setup" in benchmark.json says, like the dev rounds. --image, --harness, --model and
    --judge do it otherwise this once: the score then compares with no dev score.

    A run stopped before it finished (Ctrl-C, a usage limit, --max-runs) is carried on by the same command: the runs
    it finished are kept, and it is recorded once, when every run is made."""
    from honed.evolve.setup import WORKSPACE
    from honed.resources import AgentConfig
    from honed.verification import Incomplete

    from .setup import cache_folder, prepare

    suite = _suite(folder)
    release = AgentConfig.from_workspace(project.resolve() / WORKSPACE)
    try:
        evals = suite.held_out(split_name, agent=release, again=again)
    except HeldOutError as error:
        raise click.ClickException(str(error)) from None
    found = suite.leaks(release, split_name)
    for leak in found:
        click.echo(f"leak: {leak.file} quotes {leak.case}: {leak.text!r}", err=True)
    if found:
        raise click.ClickException("the release quotes the held-out split: its score would not mean anything")
    verifier = _setup(suite, harness=harness, model=model, judge=judge).verifier(_docker(suite, image, env_file))
    try:
        prepared = prepare(release, evals, verifier, runs=suite.runs(split_name))
    except ValueError as error:
        raise click.ClickException(str(error)) from None
    into = cache_folder(project.resolve(), suite.subject(split_name)) / (prepared.name + ("-again" if again else ""))
    try:
        result = verifier.verify(
            release, evals, into=into, runs=suite.runs(split_name), configurations=(True, False), parallel=parallel,
            retries=2, resume=True, max_runs=max_runs, suite={**suite.labels(split_name), "setup": prepared.setup})
    except Incomplete as stopped:
        raise click.ClickException(f"{stopped} (the same command)") from None
    summary = result.summary("with_skill")
    click.echo(f"{suite.subject(split_name)} on {release.version}: pooled {summary['pooled_pass_rate']['mean']:.1%}, "
               f"all-pass {summary['all_pass_rate']['mean']:.1%} ({into / 'benchmark.json'})")
    if missing := result.no_result["with_skill"]:
        click.echo(f"{missing} run(s) have no result and are not in these rates; the same command makes them again",
                   err=True)
