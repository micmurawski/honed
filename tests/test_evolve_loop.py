"""The scored loop, without model calls: a benchmark round whose agent, grader, reflector and curator are scripted."""

import dataclasses
import json
import re
import shutil
from pathlib import Path

import pytest
from click.testing import CliRunner

import honed.curation
import honed.reflection
import honed.verification
from honed import evolve
from honed.benchmark import Suite
from honed.cli import main
from honed.curation import Curator
from honed.evolve import BudgetSpent, Spending
from honed.reflection import ReflectionError, Reflector, TaskRun, Usage
from honed.resources import AgentConfig
from honed.resources.rejections import read_rejections
from honed.verification import Verifier

from .test_benchmark import RECIPE, PassingGrader, Worker, bench_folder, git, write_tasks
from .test_curation import ScriptedCurator, edit
from .test_evolve import make_project, scripted_recipe
from .test_reflection import Scripted

DEV = ["antitrust/review-antitrust-matter-0", "tax/review-tax-matter-1"]
TEST = ["banking/review-banking-matter-2", "real-estate/review-real-estate-matter-1"]
LESSON = {"reasoning": "r", "error_identification": "e", "root_cause_analysis": "c", "correct_approach": "a",
          "key_insight": "k", "ratings": [{"ref": "skills/retry/SKILL.md#L17", "usefulness": "harmful"}]}
PLENTY = 10**9


class Agent(Worker):
    """Leaves the memo when its skill says "max 2"; on cases outside dev, ``elsewhere`` says whether the change
    ("max 2") or the release ("max 3") does."""

    def __init__(self, made, elsewhere, usage=None):
        super().__init__()
        self.made, self.elsewhere, self.usage = made, elsewhere, usage or Usage(input=1000)

    def task(self, project, prompt, *, home=None, unsafe_host=False, env=None):
        done = super().task(project, prompt, home=home, unsafe_host=unsafe_host, env=env) if home else TaskRun(
            "Done.", self.usage, 1.0, "s")
        skill = (project / ".claude/skills/retry/SKILL.md").read_text()
        self.made.append(str(project))
        dev = any(case in str(project) for case in DEV)
        memo = project / "output" / "memo.md"
        memo.unlink(missing_ok=True)
        if ("max 2" if dev else self.elsewhere) in skill:
            memo.parent.mkdir(exist_ok=True)
            memo.write_text("Risks flagged.")
        return dataclasses.replace(done, usage=self.usage)


@pytest.fixture
def bench(agent, tmp_path, monkeypatch):
    """A project with a benchmark and its recipe; ``script`` sets what the curator changes and how the agent does."""
    project = make_project(agent, tmp_path, monkeypatch)
    evolve.install_evolve_skill(project, "claude")
    folder = project / "benchmarks" / "lab"
    write_tasks(folder / "data")
    bench_folder(folder, {"path": "data"}, {"splits": {"dev": DEV, "test": TEST}})
    recipe = project / "benchmarks" / "evolve.py"
    shutil.copy(RECIPE, recipe)
    git(project, "add", "-A")
    git(project, "commit", "-q", "-m", "The benchmark")

    class Reviewer:
        def __init__(self, harness, **options):
            pass

        def handoff(self, prompt, session, agent, schema, *, provenance=None, **_):
            reflection = Reflector(runtime=Scripted([LESSON])).reflect(prompt, agent, schema)
            return dataclasses.replace(reflection, evidence={"session": session.id, "provenance": provenance})

    class Bench:
        def __init__(self):
            self.project, self.recipe, self.folder, self.made, self.prompts = project, recipe, folder, [], []
            self.workspace = project / ".honed" / "workspace"

        def script(self, change=("max 3", "max 2"), elsewhere="max 2", usage=None, agent=None):
            def work(root, tool):
                edit(root, *change)
                assert not tool("commit_change", message="Two tries are enough")["error"]
                tool("finish", summary="Changed one thing.")

            def curator(harness, **options):
                runtime = ScriptedCurator(work)
                runtime.sent = self.prompts
                return Curator(runtime=runtime)

            monkeypatch.setattr(honed.reflection, "Reflector", Reviewer)
            monkeypatch.setattr(honed.curation, "Curator", curator)
            monkeypatch.setattr(honed.verification, "Verifier", lambda *a, **k: Verifier(
                runtime=agent or Agent(self.made, elsewhere, usage), grader=PassingGrader()))

        def loop(self, **options):
            said = []
            looped = evolve.loop(project, recipe=recipe, **{"budget_tokens": PLENTY, **options}, echo=said.append)
            return looped, said

        def records(self):
            return honed.verification.record.all_verifications(AgentConfig.from_workspace(self.workspace))

        def installed(self):
            return (project / ".claude/skills/retry/SKILL.md").read_text()

    return Bench()


def test_a_change_that_wins_on_dev_and_loses_on_fresh_cases_is_not_released(bench):
    bench.script(elsewhere="max 3")
    looped, said = bench.loop(rounds=1)
    assert looped.released == () and "max 3" in bench.installed()
    assert "better on lab-dev, but not on 2 case(s) no round had used" in looped.rounds[0].reason
    assert len(bench.made) == 8  # Dev with the release and the change, then two fresh cases with each.
    (refused,) = read_rejections(bench.workspace)
    assert refused["score"] == {"candidate": 0.0, "release": 1.5}  # 1 pooled, ½ all-pass.
    assert "1 round(s) made" in looped.stopped and said[-1].endswith("Released nothing; spent 8,000 tokens.")


def test_a_change_that_also_gains_on_fresh_cases_is_released_and_installed(bench):
    bench.script()
    looped, _ = bench.loop(rounds=1)
    assert looped.released == ("1.0.1",) and "max 2" in bench.installed()
    assert looped.spending.tokens == 8000 and not looped.unfinished
    (fresh,) = [record for record in bench.records() if record["benchmark"]["split"] == "fresh"]
    assert fresh["benchmark"]["held_out"]  # No curator reads it, and the report places no node by it.
    assert len(fresh["benchmark"]["cases"]) == 2 and not set(fresh["benchmark"]["cases"]) & {*DEV, *TEST}
    assert not any("banking-matter-2" in made or "real-estate-matter-1" in made for made in bench.made)  # Never test.


def test_every_decision_draws_cases_no_split_or_round_has_used(bench):
    suite, release = Suite.load(bench.folder), AgentConfig.from_workspace(bench.workspace)
    assert len(suite.unused(release)) == 6
    bench.script(elsewhere="max 3")
    bench.loop(rounds=3)
    drawn = [case for record in bench.records() for case in record["benchmark"].get("cases", ())]
    assert len(drawn) == len(set(drawn)) == 6 and suite.unused(release) == []
    before = len(bench.made)
    looped, _ = bench.loop(rounds=1)  # None left: said before anything is spent.
    assert "0 case(s) are left" in looped.rounds[0].reason and len(bench.made) == before
    with pytest.raises(ValueError, match="0 case"):
        suite.fresh(1, agent=release, seed="s")


def test_the_loop_stops_after_rounds_that_release_nothing(bench):
    bench.script(change=("ex1", "ex2"))
    looped, _ = bench.loop(rounds=9, patience=2)
    assert len(looped.rounds) == 2 and "2 round(s) in a row released nothing" in looped.stopped
    assert "Changes rejected before" in bench.prompts[1]  # The second round knows what the first refused.


def test_the_loop_stops_when_its_budget_is_spent_and_carries_on_with_the_round(bench):
    bench.recipe.write_text(bench.recipe.read_text().replace("PARALLEL = 4", "PARALLEL = 1"))
    bench.script()
    looped, said = bench.loop(budget_tokens=1000)
    assert looped.unfinished and looped.rounds == () and "the budget of 1,000 tokens" in looped.stopped
    assert len(bench.made) == 1 and "spent 1,000 tokens" in said[-1]
    looped, _ = bench.loop(budget_tokens=3500)  # The next step is priced from the runs made: it does not start.
    assert looped.unfinished and "estimated at" in looped.stopped
    looped, _ = bench.loop(rounds=1)
    assert looped.released == ("1.0.1",)  # Also what was curated before it stopped.
    assert len(bench.made) == len(set(bench.made)) == 8  # No run made twice.


def test_a_usage_limit_stops_the_loop_and_keeps_the_round(bench):
    class Limited(Agent):
        def task(self, *args, **kwargs):
            raise ReflectionError("limit", "You've hit your weekly limit")

    bench.script(agent=Limited([], ""))
    looped, _ = bench.loop()
    assert looped.unfinished and looped.rounds == () and "limit" in looped.stopped


def test_a_loop_releases_no_proposal_its_recipe_did_not_confirm(bench):
    looped = evolve.loop(bench.project, recipe=scripted_recipe([("max 3", "max 2", "Two tries")], {}), budget=1.0,
                         echo=lambda line: None)
    assert looped.released == () and "without confirming" in looped.stopped and "max 3" in bench.installed()
    assert evolve.status(bench.project)["proposal"] == "1.0.1"  # Left open for a person.


def scripted(bench, **functions):
    """The bench's recipe with its functions replaced: each is the text of a function's body."""
    text = bench.recipe.read_text()
    for name, body in functions.items():
        arguments = {"loop": "rounds", "choose_runs": "evolution, runs",
                     "choose_reflections": "evolution, reflections"}[name]
        text = text.replace(f"def {name}(", f"def {name}_before(", 1)
        text = text.replace("def _suite(", f"def {name}({arguments}):\n    {body}\n\n\ndef _suite(", 1)
    bench.recipe.write_text(text)


def test_the_recipes_loop_decides_what_happens_between_rounds(bench):
    """It refuses a confirmed change, changes a setting for the next round, and stops where it likes."""
    scripted(bench, loop="""global REFLECT_ON
    for proposal in rounds:
        if len(rounds.done) == 1:
            rounds.refuse("not this quarter")
            REFLECT_ON = 1
        else:
            return f"enough: {rounds.release()}\"""")
    bench.script()
    looped, _ = bench.loop(rounds=9)
    assert [done.reason for done in looped.rounds] == ["not this quarter", None]
    assert looped.released == ("1.0.1",) and looped.stopped == "enough: 1.0.1" and "max 2" in bench.installed()
    assert "not this quarter" in bench.prompts[1]  # The next curator is told.
    logs = [path.read_text() for path in sorted((bench.project / ".honed/cache/rounds").glob("*/round.log"))]
    assert [log.count("to reflect on") for log in logs] == [2, 1]  # The recipe is loaded once: its change holds.


def test_the_recipes_loop_cannot_go_past_the_cap(bench):
    scripted(bench, loop="""while True:
        try:
            next(rounds)
        except StopIteration:
            return "never said"
        except Exception:
            rounds.caught = getattr(rounds, "caught", 0) + 1
            if rounds.caught == 3:
                return "went on regardless\"""")
    bench.recipe.write_text(bench.recipe.read_text().replace("PARALLEL = 4", "PARALLEL = 1"))
    bench.script()
    looped, _ = bench.loop(budget_tokens=1000)
    assert looped.unfinished and "the budget of 1,000 tokens" in looped.stopped and len(bench.made) == 1


@pytest.mark.parametrize("release, released", [("release()", ()), ("release(unconfirmed=True)", ("1.0.1",))])
def test_an_unconfirmed_change_is_released_only_when_the_loop_says_so(bench, release, released):
    scripted(bench, loop=f"next(rounds)\n    rounds.{release}")
    bench.recipe.write_text(bench.recipe.read_text().replace("CONFIRM = None", "CONFIRM = 0"))
    bench.script()
    if released:
        assert bench.loop()[0].released == released
    else:
        with pytest.raises(ValueError, match="unconfirmed=True"):
            bench.loop()
        assert "max 3" in bench.installed()


def test_a_recipe_without_a_loop_gets_the_default_one(bench):
    bench.recipe.write_text(bench.recipe.read_text().replace("def loop(", "def unused("))
    bench.script(change=("ex1", "ex2"))
    looped, _ = bench.loop(rounds=9, patience=2)
    assert "2 round(s) in a row released nothing" in looped.stopped


def test_the_recipe_chooses_the_runs_reflected_on_and_the_reflections_curated_from(bench):
    scripted(bench, choose_runs=f"return [run for run in runs.of(WITH_SKILL) if run.eval_id == {DEV[1]!r}]")
    bench.script()
    evolve.run(bench.project, recipe=bench.recipe)
    (log,) = (bench.project / ".honed/cache/rounds").glob("*/round.log")
    assert f"to reflect on: {DEV[1]}" in log.read_text() and f"to reflect on: {DEV[0]}" not in log.read_text()
    assert "curating from 1 of 1" in log.read_text()
    evolve.discard(bench.project)
    scripted(bench, choose_reflections="return []")
    curated = len(bench.prompts)
    assert evolve.run(bench.project, recipe=bench.recipe).reason == "no reflection was chosen to curate from"
    assert len(bench.prompts) == curated


def test_the_guides_examples_run(bench):
    """The two functions docs/guides/benchmarks.md shows, put in the recipe as a reader would."""
    guide = (Path(__file__).parents[1] / "docs/guides/benchmarks.md").read_text()
    examples = re.findall(r"```python\n(def (?:choose_runs|loop)\(.*?)```", guide, re.DOTALL)
    assert len(examples) == 2
    marker = "def _suite("
    bench.recipe.write_text(bench.recipe.read_text().replace(marker, "\n\n".join(examples) + "\n\n" + marker, 1))
    bench.script(elsewhere="max 3")
    looped, _ = bench.loop(rounds=1)
    assert "but not on 2 case(s)" in looped.rounds[0].reason
    bench.script()
    assert bench.loop(rounds=1)[0].released == ("1.0.1",)


def test_a_round_of_its_own_confirms_nothing_unless_the_recipe_says_so(bench):
    bench.script(elsewhere="max 3")
    assert not evolve.run(bench.project, recipe=bench.recipe).confirmed and len(bench.made) == 4
    evolve.discard(bench.project, "Try again")
    bench.recipe.write_text(bench.recipe.read_text().replace("CONFIRM = None", "CONFIRM = 1"))
    assert "but not on 1 case(s)" in evolve.run(bench.project, recipe=bench.recipe).reason


def test_a_loop_needs_a_budget_it_can_keep(bench):
    with pytest.raises(ValueError, match="without asking"):
        evolve.loop(bench.project, recipe=bench.recipe)
    refused = CliRunner().invoke(main, ["evolve", "--project", str(bench.project), "loop", "--recipe",
                                        str(bench.recipe)])
    assert refused.exit_code == 1 and "give it a budget" in refused.output
    bench.script()
    with pytest.raises(ValueError, match="reported no cost"):
        bench.loop(budget_tokens=None, budget=5.0)


def test_the_loop_command_prints_what_it_did(bench):
    bench.script(usage=Usage(input=1000, cost=0.5))
    done = CliRunner().invoke(main, ["evolve", "--project", str(bench.project), "loop", "--recipe", str(bench.recipe),
                                     "--rounds", "1", "--budget", "20", "--json"])
    assert done.exit_code == 0, done.output
    result = json.loads(done.stdout)
    assert result["released"] == ["1.0.1"] and result["spent"] == {"tokens": 8000, "cost": 4.0}


def test_spending_counts_a_run_that_did_not_say_as_the_dearest_so_far():
    spending = Spending(budget=1.0)
    spending.add(Usage(input=10, cost=0.3), "a run")
    spending.add(Usage(input=5, cost=0.1), "a run")
    spending.add(Usage(), "a check that used no model")
    assert spending.cost == pytest.approx(0.4)
    with pytest.raises(BudgetSpent, match="budget of"):
        spending.add(Usage(), "a timed-out run", unknown=True)
        spending.add(Usage(), "a timed-out run", unknown=True)
    assert spending.cost == pytest.approx(1.0)
