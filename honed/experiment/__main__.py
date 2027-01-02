"""What the example's scripts call: ``python -m honed.experiment learn`` and ``test``."""

from __future__ import annotations

import shlex
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import click

from honed.evolve.setup import honed_version
from honed.reflection.runtimes import Runtime
from honed.verification.task import LimitReached

from .learn import _sandbox, default_runtime, learn, learned
from .measure import measure
from .project import STARTING
from .settings import ExperimentError, Settings, open_experiment, stored_settings
from .testing import run_tests


@click.group(context_settings={"help_option_names": ["-h", "--help"]})
def main() -> None:
    """Run an experiment: a configuration learns on a benchmark's tasks, then its first and last version are tested."""


@contextmanager
def _failures_told(step: str) -> Iterator[None]:
    """End the command with what failed in ``step``, and how to go on."""
    try:
        yield
    except ExperimentError as error:  # It says itself what to do next.
        raise click.ClickException(f"{step}: {error}") from error
    except (RuntimeError, OSError, ValueError, LimitReached) as error:
        raise click.ClickException(f"{step}: {error}. The same command continues") from error
    except KeyboardInterrupt:
        raise click.ClickException(f"{step}: interrupted. The same command continues") from None


def _check_honed(runtime: Runtime, example: Path, started: Settings | None) -> None:
    """Refuse an image whose honed is not this machine's: the agent reflects with the one, and the other reads it."""
    host, image = honed_version(), _sandbox().image
    reported = runtime.version_of("honed").split()[-1]  # "honed, version 0.4.3"
    if reported == host:
        return
    build = shlex.join(["docker", "build", "-t", image, str(example)])
    differ = f"the image {image} has honed {reported}, and this machine has honed {host}; they must be the same"
    if started is None:
        raise ExperimentError(f"{differ}. Build the image again, then run the same command:\n  {build}")
    raise ExperimentError(f"{differ}. This experiment was started with honed {started.honed}, and its learning must be "
                          f"finished with that version and the same image: install honed {started.honed} on this "
                          "machine, then run the same command. For a new experiment, build the image again:\n"
                          f"  {build}")


@main.command("learn")
@click.argument("folder", type=click.Path(file_okay=False, path_type=Path))
@click.option("--example", required=True, type=click.Path(exists=True, file_okay=False, path_type=Path),
              help="The example's folder: its Dockerfile, and its project with the benchmark.")
@click.option("--model", help="The model that works on the tasks and curates. Required at the first start.")
@click.option("--tasks", type=int, help="How many tasks to learn on (default: all 24).")
@click.option("--evolve-every", type=int, help="Episodes per evolution (default: 1).")
@click.option("--seed", type=int, help="Draws the order of the tasks (default: 0).")
@click.option("--seed-config", type=click.Choice(STARTING), help="The starting configuration (default: lab-parity).")
@click.option("--timeout", type=float, help="Seconds per task (default: 3600).")
@click.option("--arm", help="The experiment's name (default: the folder's).")
@click.option("--recipe", type=click.Path(exists=True, dir_okay=False, path_type=Path),
              help="A script that chooses the episodes and reflections each evolution curates from (default: all of "
                   "its group's).")
def learn_command(folder: Path, example: Path, model: str | None, tasks: int | None, evolve_every: int | None,
                  seed: int | None, seed_config: str | None, timeout: float | None, arm: str | None,
                  recipe: Path | None) -> None:
    """Learn in the experiment in FOLDER, made if there is none. The same command continues one that stopped, and
    shows the result of one that is finished. An option left out keeps its value from the first start."""
    given = {"model": model, "tasks": tasks, "evolve_every": evolve_every, "seed": seed, "seed_config": seed_config,
             "timeout": timeout, "arm": arm, "recipe": recipe}
    with _failures_told(f"learning in {folder}"):
        runtime = default_runtime(folder, model=model, timeout=timeout)
        started = stored_settings(folder)
        if started is None:  # Before the experiment is made: it keeps the image it starts with.
            _check_honed(runtime, example, None)
        with open_experiment(folder, example=example, runtime=runtime, given=given, create=True) as experiment:
            finished = learned(experiment).finished
            left = experiment.settings.tasks - len(experiment.episodes())
        if started is not None and not finished:
            _check_honed(runtime, example, started)
        if not finished:
            click.echo(f"{left} session{'' if left == 1 else 's'} to run in {folder}")
        learn(folder, example=example, runtime=runtime, echo=click.echo)
        with open_experiment(folder, example=example, runtime=runtime) as experiment:
            click.echo(f"\nhoned's own measure (not the benchmark's score):\n\n{measure(experiment)}")


@main.command("test")
@click.argument("folder", type=click.Path(file_okay=False, path_type=Path))
@click.option("--example", required=True, type=click.Path(exists=True, file_okay=False, path_type=Path),
              help="The example's folder, the one the experiment learned with.")
@click.option("--sample", type=int, help="Run only the first N tasks of the drawn order (default: all of them).")
@click.option("--parallel", type=int, default=4, show_default=True, help="How many runs are made at once.")
def test_command(folder: Path, example: Path, sample: int | None, parallel: int) -> None:
    """Run the held-out tasks with the first and the last version of the experiment in FOLDER, whose learning is
    finished. The same command continues a test that stopped: it makes only the missing runs."""
    with _failures_told(f"testing in {folder}"):
        run_tests(folder, example=example, sample=sample, parallel=parallel, echo=click.echo)


if __name__ == "__main__":
    main(prog_name="python -m honed.experiment")
