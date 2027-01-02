"""One representation interface over complete execution graphs and three ways of comparing step sequences."""

import json

import numpy as np
import pytest
from click.testing import CliRunner

from honed.cli import main
from honed.sessions import Session, Sessions
from honed.sessions.analysis.representations import (
    METHODS,
    Analysis,
    NotEnoughData,
    Representation,
    Step,
    StepCase,
    UnsupportedQuery,
    ask,
    create_representation,
    step_cases,
    tools,
)
from honed.sessions.analysis.representations.deviance import programs
from honed.sessions.analysis.representations.labels import graded_runs, read_labels
from honed.sessions.analysis.representations.stats import auc, folds
from honed.sessions.analysis.representations.steps import step_text, steps_from_events

from .conftest import event
from .test_round_trip import LAYOUT, ev
from .test_sessions import write_jsonl


def fake_embed(texts):
    """Equal first words mean equal steps: enough to test grouping without a model."""
    words = sorted({t.split()[0] for t in texts})
    return np.eye(len(words) + 1, dtype=np.float32)[[words.index(t.split()[0]) for t in texts]]


def last_word_embed(texts):
    return fake_embed([t.split()[-1] for t in texts])


def shell(command, output="ok", error=False):
    return Step("tool", "shell", commands=(command,), output=output, error=error)


def batch(n=20, planted=True, harness="claude"):
    """Passing sessions run pytest last. With planted=False the outcome has nothing to do with the steps."""
    rng = np.random.default_rng(3)
    cases = []
    for i in range(n):
        good = i % 2 == 0
        tested = good if planted else bool(rng.integers(2))
        steps = [Step("tool", "read", paths=(f"a{i}.py",)), Step("tool", "edit", paths=("b.py",)),
                 shell("pytest -q" if tested else "ls -la")]  # fmt: skip
        cases.append(StepCase(f"s{i:02d}", steps, good, "t", harness))
    return cases


OPTIONS = {
    "global_cot": {"embed": fake_embed, "text": lambda s: s.commands[0] if s.commands else s.name},
    "divergent_paths": {"embed": last_word_embed},
    "deviance": {},
}


@pytest.fixture(params=OPTIONS)
def method(request):
    return request.param


# --- one vocabulary for every harness -------------------------------------------------------------------------------

NATIVE = {  # How each harness names and spells: run pytest, read a file, load the skill tdd.
    "claude": [("Bash", {"command": "pytest -q", "description": "Run tests"}), ("Read", {"file_path": "/work/a.py"}),
               ("Skill", {"skill": "tdd"})],
    "codex": [("exec_command", {"cmd": "pytest -q", "workdir": "/work", "yield_time_ms": 1000}),
              ("exec_command", {"cmd": "cat /work/a.py"}),
              ("exec_command", {"cmd": "sed -n 1,200p .agents/skills/tdd/SKILL.md"})],
    "pi": [("bash", {"command": "pytest -q", "timeout": 5}), ("read", {"path": "a.py"}),
           ("read", {"path": "/work/.pi/skills/tdd/SKILL.md"})],
    "opencode": [("bash", {"command": "pytest -q", "description": "Run tests"}), ("read", {"filePath": "/work/a.py"}),
                 ("skill", {"name": "tdd"})],
    "antigravity": [("run_command", {"CommandLine": '"pytest -q"', "Cwd": '"/work"', "WaitMsBeforeAsync": "500"}),
                    ("view_file", {"AbsolutePath": '"/work/a.py"', "StartLine": "1"}),
                    ("view_file", {"AbsolutePath": '"/work/.agents/skills/tdd/SKILL.md"'})],
}  # fmt: skip


def recorded(harness, tmp_path):
    """The session written as ``harness`` writes it, then read back through the index."""
    events = [ev(0, role="user", text="Fix it", harness=harness), ev(1, text="Looking", harness=harness)]
    for i, (name, arguments) in enumerate(NATIVE[harness]):
        text = json.dumps(arguments)
        failed = i == 0
        events += [ev(2 + 2 * i, "tool_call", tool_name=name, call_id=f"c{i}", arguments=arguments, text=text,
                      harness=harness),
                   ev(3 + 2 * i, "tool_result", "tool", tool_name=name, call_id=f"c{i}", harness=harness,
                      status="failure" if failed else "success", text="Exit code 1\n1 failed" if failed else "ok"),
                   ]  # fmt: skip
    path = tmp_path / harness / LAYOUT[harness]
    path.parent.mkdir(parents=True)
    path.write_text(Session.from_events(events).export(harness, strict=False).text)
    index = Sessions(tmp_path / f"{harness}.sqlite")
    index.add(tmp_path / harness, harness=harness)
    return index.get()


def test_every_method_uses_the_same_recordings_and_agent_interface(tmp_path):
    histories = [recorded(harness, tmp_path) for harness in NATIVE]
    methods = {name: create_representation(histories, name, **OPTIONS.get(name, {})) for name in METHODS}
    assert set(methods) == {*OPTIONS, "aeg", "weighted", "workgraph", "decision-trace"}
    assert all(isinstance(method, Representation) and isinstance(method, Analysis) for method in methods.values())
    assert {tool["name"].split("__")[0] for tool in tools(methods.values())} == set(METHODS)
    graph, paths = methods["aeg"], methods["global_cot"]
    assert graph.summary()["sessions"] == methods["weighted"].case_count == len(NATIVE)
    work = methods["workgraph"]
    assert len(work.query("overview").rows) == len(NATIVE)
    sid = histories[0].id
    assert work.query("overview", session=f"claude:{sid}").rows[0]["harness"] == "claude"
    events = {eid for seq in graph.sequences for action in seq.actions for eid in action.event_ids}
    calls = [step.event_id for case in paths.sessions for step in case.steps if step.kind == "tool"]
    assert len(calls) == 3 * len(NATIVE) and all(event_id in events for event_id in calls)
    for method, name in [(graph, "variants"), (paths, "popular_paths")]:
        choice = json.dumps({"tool": f"{method.method}__{name}"})
        assert ask([graph, paths], "Paths?", lambda _, choice=choice: choice) == method.query(name)


@pytest.mark.parametrize("harness", NATIVE)
def test_the_same_session_reads_the_same_in_every_harness(harness, tmp_path):
    (case,) = step_cases([recorded(harness, tmp_path)])
    assert case.harness == harness and case.prompt == "Fix it"
    said, tests, read, skill = case.steps
    assert (said.kind, said.text) == ("message", "Looking")
    assert (tests.name, tests.commands, tests.paths, tests.input) == ("shell", ("pytest -q",), (), {})
    assert step_text(tests) == "shell: pytest -q" and tests.error and "1 failed" in tests.output
    assert not read.error and "a.py" in step_text(read) and "/work" not in step_text(read)
    assert read.name == ("shell" if harness == "codex" else "read")  # Codex has no read tool: a real difference.
    assert skill.skills == ("tdd",)


def test_sessions_of_several_harnesses_share_one_representation(tmp_path):
    histories = [recorded(harness, tmp_path) for harness in NATIVE]
    rows = create_representation(histories, "deviance").query("popular_facts").rows
    assert {row["fact"]: row["in_sessions"] for row in rows}.items() >= {
        "ran pytest": 5, "loaded the skill tdd": 5, "used read": 4}.items()  # fmt: skip


def once(call_id="toolu_01EpEGf7QmcMGAoJo9", start=0, native_type=None):
    """An agent says what it does, runs the tests and sees them fail."""
    at = {"native_type": native_type}
    return [
        event(start, text="Running the tests.", **at),
        event(start + 1, kind="tool_call", tool_name="Bash", action_kind="shell.exec", call_id=call_id,
              arguments={"command": "pytest -q" if start == 0 else "cd /x && pytest -q"}, **at),
        event(start + 2, kind="tool_result", role="tool", call_id=call_id, text="1 failed",
              status="failure" if start == 0 else None, **at),
    ]  # fmt: skip


@pytest.mark.parametrize("native_type", ["api-request-blob", "response_item"])
def test_what_the_record_holds_twice_is_one_step(native_type):
    steps = steps_from_events([*once(), *once(start=10, native_type=native_type)])
    assert [step.kind for step in steps] == ["message", "tool"]
    assert steps[1].error and steps[1].commands == ("pytest -q",)  # The copy does not say that it failed.


def test_an_agent_that_repeats_itself_is_believed():
    for second in ("toolu_01KM5fRR72CifYJgbG", "call_0"):
        first = "call_0" if second == "call_0" else "toolu_01EpEGf7QmcMGAoJo9"
        steps = steps_from_events([*once(first), *once(second, start=10)])
        assert [step.kind for step in steps] == ["message", "tool"] * 2


def test_a_copy_without_an_original_is_kept():
    assert len(steps_from_events(once(native_type="api-request-blob"))) == 2


def test_steps_are_redacted_and_relative_to_the_project():
    call = ev(1, "tool_call", tool_name="bash", call_id="c", text="", arguments={
        "command": "cd /work/src && cat /work-other/x && curl -H token=sk-ant-REDACTED"})  # fmt: skip
    (case,) = step_cases([Session.from_events([ev(0, role="user", text="Go"), call])])
    assert case.id == "native-1"
    assert case.steps[0].commands[0].startswith("cd src && cat /work-other/x") and "sk-ant" not in str(case.steps)


def test_subagents_are_not_the_sessions_own_steps():
    child = {"run_id": "child", "parent_run_id": "r"}
    session = Session.from_events([
        ev(0, role="user", text="Go"), ev(1, text="Main"),
        ev(2, role="user", text="Sub task").model_copy(update=child), ev(3, text="Sub").model_copy(update=child),
    ])  # fmt: skip
    assert [s.text for s in step_cases([session])[0].steps] == ["Main"]
    thread = next(t for t in session.threads if t.id == "child")
    assert [s.text for s in step_cases([thread])[0].steps] == ["Sub"]


def test_labels_are_the_callers_and_a_mistyped_one_is_an_error():
    session = Session.from_events([ev(0, role="user", text="Go"), ev(1, text="Done")])
    assert step_cases([session])[0].outcome is None
    (case,) = step_cases([session], outcomes={"native-1": False}, tasks=lambda case: case.prompt)
    assert case.outcome is False and case.task == "Go"
    assert step_cases([session], outcomes={"s": True})[0].outcome is True
    with pytest.raises(LookupError, match="1 outcome label.*nativ-1"):
        step_cases([session], outcomes={"nativ-1": True})


def test_root_aliases_resolve_once_in_either_order():
    session = Session.from_events([ev(0, role="user", text="Go"), ev(1, text="Done")])
    root = session.root_thread
    for selected in ([session, root], [root, session]):
        (case,) = step_cases(selected, outcomes={root.id: False}, tasks={session.id: "task"})
        assert (case.id, case.outcome, case.task) == ("native-1", False, "task")
        with pytest.raises(ValueError, match="conflicting outcome"):
            step_cases(selected, outcomes={session.id: True, root.id: False})


def test_overlapping_selections_cannot_supply_extra_grades():
    sessions = [
        Session.from_events([ev(0, text="Done").model_copy(
            update={"session_id": sid, "session_native_id": sid, "run_id": f"run-{sid}"}
        )]) for sid in ("a", "b", "c", "d")
    ]
    selected = sessions + [s.root_thread for s in sessions]
    rep = create_representation(selected, "deviance", outcomes=lambda case: case.session_id in {"a", "b"})
    assert len(rep.sessions) == 4
    for query in ("explain_failure", "reliability"):
        with pytest.raises(NotEnoughData, match="2 passed and 2 failed"):
            rep.query(query)


def test_sessions_stay_in_one_fold_and_count_once_per_outcome():
    cases = batch(8)
    for i, case in enumerate(cases):
        case.session_id = f"session-{i % 4}"
    with pytest.raises(NotEnoughData, match="2 passed and 2 failed"):
        create_representation(cases, "deviance").query("reliability")
    groups = ["mixed", "mixed", "bad", "bad", "good", "good"]
    y = np.array([0, 1, 0, 0, 1, 1])
    parts = folds(y, 2, groups=groups)
    for group in set(groups):
        assert len(set(parts[np.array(groups) == group])) == 1
    for i in range(2):
        assert set(y[parts == i]) == {0, 1}


# --- the methods ----------------------------------------------------------------------------------------------------


def test_finds_a_planted_cause_and_draws_it(method, tmp_path):
    representation = create_representation(batch(), method, **OPTIONS[method])
    assert representation.query("reliability").rows[0]["auroc"] == 1.0
    figure = representation.plot()
    figure.html(tmp_path / "a.html")
    marks = {"global_cot": ('class="p" d="M560 ', 4), "divergent_paths": ('class="run"', 20),
             "deviance": ('class="run"', 20)}  # fmt: skip
    text, count = marks[method]
    assert (tmp_path / "a.html").read_text().count(text) == count
    figure.png(tmp_path / "a.png")
    assert (tmp_path / "a.png").read_bytes()[:4] == b"\x89PNG"


def test_outcomes_unrelated_to_steps_give_no_finding():
    assert create_representation(batch(40, planted=False), "deviance").query("explain_failure").rows == []
    representation = create_representation(batch(40, planted=False), "global_cot", **OPTIONS["global_cot"])
    assert representation.query("outcome_steps").rows == []


def test_the_cause_is_named_and_a_session_checked_against_it():
    representation = create_representation(batch(), "deviance")
    (row,) = representation.query("explain_failure").rows
    assert row["fact"] in ("ran ls", "ran pytest")
    assert "at 1 of 1" in representation.query("check_session", session="s01").text
    assert "at 0 of 1" in representation.query("check_session", session="s02").text


def test_too_few_failures_is_refused(method):
    cases = batch()
    for case in cases[3:]:
        case.outcome = True
    with pytest.raises(NotEnoughData, match="1 failed"):
        create_representation(cases, method, **OPTIONS[method]).query("reliability")


@pytest.mark.parametrize("kind", ["task", "harness"])
def test_a_difference_between_tasks_or_harnesses_is_not_blamed_on_the_agent(kind):
    """One group nearly always fails and always uses 'make'. Within a group, nothing differs."""
    cases = []
    for i in range(40):
        hard = i % 2 == 0
        good = i % 20 == 0 if hard else i % 20 != 1
        group = {"task": "hard" if hard else "easy", "harness": "claude"} if kind == "task" else \
            {"task": "one", "harness": "codex" if hard else "claude"}  # fmt: skip
        cases.append(StepCase(f"s{i}", [shell("make" if hard else "npm test")], good, **group))
    answer = create_representation(cases, "deviance").query("explain_failure")
    assert answer.rows == [] and answer.caveats == []
    for case in cases:
        setattr(case, kind, None)
    assert create_representation(cases, "deviance").query("explain_failure").rows


def test_harnesses_that_cannot_be_held_equal_are_named_in_the_answer():
    cases = batch()
    for case in cases:
        case.harness = "claude" if case.outcome else "codex"
    caveats = create_representation(cases, "deviance").query("explain_failure").caveats
    assert any("claude, codex" in note and "may come from the harness" in note for note in caveats)


def test_a_session_never_sees_its_own_outcome(method):
    cases = batch()
    before = create_representation(cases, method, **OPTIONS[method])._score(np.arange(1, 20), np.array([0]))
    cases[0].outcome = False
    after = create_representation(cases, method, **OPTIONS[method])._score(np.arange(1, 20), np.array([0]))
    assert before == after


def test_questions_are_checked():
    representation = create_representation(batch(), "deviance")
    with pytest.raises(UnsupportedQuery, match="divergent_paths"):
        representation.query("timeline", session="s00")
    with pytest.raises(TypeError, match="takes"):
        representation.query("compare", nme="pytest")
    with pytest.raises(TypeError, match="needs name"):
        representation.query("compare")
    with pytest.raises(TypeError, match="whole number"):
        representation.query("popular_facts", top="many")
    with pytest.raises(LookupError, match="matches 10"):
        representation.query("check_session", session="s0")


def test_stage_two_merges_what_the_judge_accepts():
    pytest.importorskip("leidenalg")  # GPL, so not a dependency.
    texts = ["run tests", "execute tests", "write docs"]
    cases = [StepCase(f"s{i}", [Step("message", text=text)]) for i, text in enumerate(texts)]
    vectors = {"run": [1, 0, 0], "execute": [0.6, 0.8, 0], "write": [0, 0, 1]}
    options = {"text": "messages", "merge_threshold": 0.5,
               "embed": lambda texts: np.array([vectors[t.split()[0]] for t in texts], np.float32)}  # fmt: skip
    apart = create_representation(cases, "global_cot", **options).paths
    assert apart[0] != apart[1]
    asked = []
    paths = create_representation(cases, "global_cot", judge=lambda a, b: asked.append((a, b)) or True, **options).paths
    assert paths[0] == paths[1] != paths[2] and len(asked) == 1


def test_skills_are_grouped_by_exact_name():
    use = lambda *names: [Step("tool", "skill", skills=(name,)) for name in names]
    cases = [StepCase("a", use("sdlc:code-review", "tdd")), StepCase("b", use("sdlc:codebase-design", "tdd")),
             StepCase("c", [shell("ls")])]  # fmt: skip
    representation = create_representation(cases, "global_cot", text="skills")
    assert [row["in_sessions"] for row in representation.query("popular_steps").rows] == [2, 1, 1]
    assert create_representation(cases, "deviance").query("compare", name="tdd").rows[0]["in_sessions"] == 2


def test_ask_runs_the_picked_query_and_shows_the_model_no_session_text():
    cases = batch()
    cases[0].steps.append(shell("secret-command"))
    representation = create_representation(cases, "deviance")
    seen = []
    reply = '```json\n{"tool": "deviance__compare", "input": {"name": "pytest"}}\n```'
    answer = ask(representation, "does pytest help?", lambda prompt: seen.append(prompt) or reply)
    assert answer.rows[0]["passed_with"] == "10 of 10" and "secret-command" not in seen[0]
    with pytest.raises(UnsupportedQuery, match="intent"):
        ask(representation, "was it a good idea?", lambda prompt: '{"cannot": "intent is not recorded"}')
    with pytest.raises(ValueError, match="unknown tool"):
        ask(representation, "x", lambda prompt: '{"tool": "deviance__made_up", "input": {}}')
    assert all(tool["input_schema"]["type"] == "object" for tool in tools([representation]))


def test_programs_in_a_shell_command():
    line = "cd x && FOO=1 /usr/bin/python3 -m pytest -q tests | tail -3; git diff --stat"
    assert programs(line) == {"cd", "pytest", "tail", "git diff"}
    assert programs("cat > f <<'E'\nrm everything\nE\nls") == {"cat", "ls"}
    assert "it's" not in programs("echo it's broken")


def test_training_learns_a_signal_hidden_under_noise(tmp_path):
    """Passing shows in one small direction; large task-by-task noise hides it from a plain average."""
    from honed.sessions.analysis.representations.encoder import Encoder, train_encoder

    rng = np.random.default_rng(0)

    def task(n=24):
        y = np.arange(n) % 2
        noise = rng.normal(size=(n, 1, 8)) * 4 * (np.arange(8) > 0)
        a = noise + rng.normal(size=(n, 5, 8)) * 0.2 + (np.arange(8) == 0) * (y[:, None, None] * 2 - 1)
        return [(x.astype("f4"), x.astype("f4")) for x in a], y

    train_encoder([task() for _ in range(12)], episodes=250, lr=1e-3).save(tmp_path / "e.pt")
    pairs, y = task()
    cases = [StepCase(str(i), [shell("x")] * 5, bool(v), "new") for i, v in enumerate(y)]
    ready = {str(i): pair for i, pair in enumerate(pairs)}

    def score(**options):
        representation = create_representation(cases, "divergent_paths", embeddings=ready, **options)
        return representation.query("reliability").rows[0]["auroc"]

    assert score(encoder=Encoder.load(tmp_path / "e.pt")) > 0.95 > score() + 0.1


def test_auc():
    assert auc(np.array([3, 2, 1.0]), np.array([1, 1, 0])) == 1.0 and auc(np.ones(4), np.array([1, 0, 1, 0])) == 0.5


# --- labels and the command -----------------------------------------------------------------------------------------


def test_label_files_hold_one_kind_of_label(tmp_path):
    (tmp_path / "a.json").write_text('{"x": true, "y": "failed"}')
    with pytest.raises(ValueError, match="to true or false"):
        read_labels(tmp_path / "a.json", bool)


def test_graded_runs_give_outcomes_and_tasks(tmp_path):
    from honed.verification.grading import AssertionResult, Grading
    from honed.verification.task import TIME_LIMIT, Run, finish_run

    def run(number, results, error=None):
        folder = tmp_path / f"run-{number}"
        folder.mkdir()
        made = Run("case-1", "with_skill", number, folder, error=error, session_id=f"native-{number}")
        (folder / "timing.json").write_text(json.dumps(made.timing()))
        if results is not None:
            grading = Grading([AssertionResult(str(i), ok, "") for i, ok in enumerate(results)])
            (folder / "grading.json").write_text(json.dumps(grading.to_dict()))
        finish_run(made)

    run(1, [True, True])
    run(2, [True, False])
    run(3, None, error=f"{TIME_LIMIT}: stopped")
    run(4, None, error="sandbox: did not start")
    run(5, None)
    outcomes, tasks = graded_runs(tmp_path)
    assert outcomes == {"native-1": True, "native-2": False, "native-3": False}
    assert set(tasks.values()) == {"case-1"}


@pytest.fixture
def index(tmp_path):
    from .test_query import call, result, user

    for i in range(10):
        native = f"native{i}"
        write_jsonl(tmp_path / "claude" / "project" / f"{native}.jsonl", [
            user(native, "Fix it", f"2026-10-0{1 + i % 9}T10:00:00Z"),
            call(native, 1, "pytest -q" if i % 2 else "ls"), result(native, 1, "ok"),
        ])  # fmt: skip
    path = str(tmp_path / "index.sqlite")
    assert CliRunner().invoke(main, ["sessions", "--index", path, "sync", str(tmp_path / "claude")]).exit_code == 0
    return path


def represent(index, *args):
    runner = CliRunner()
    queried = runner.invoke(main, ["sessions", "--index", index, "query", "--json", "select:session"])
    return runner.invoke(main, ["sessions", "--index", index, "represent", *args], input=queried.stdout)


def test_command_answers_and_draws(index, tmp_path):
    labels = tmp_path / "outcomes.json"
    labels.write_text(json.dumps({f"native{i}": bool(i % 2) for i in range(10)}))
    page = tmp_path / "why.html"
    done = represent(index, "deviance", "explain_failure", "--outcomes", str(labels), "--html", str(page), "--json")
    assert done.exit_code == 0, done.output
    assert json.loads(done.stdout)["rows"][0]["fact"] in ("ran pytest", "ran ls")
    assert "5 passed, 5 failed, 0 without" in done.stderr and page.read_text().startswith("<!DOCTYPE html>")
    top = represent(index, "deviance", "popular_facts", "top=1")
    assert top.stdout.count("fact:") == 1 and "10 without an outcome" in top.stderr


def test_command_exposes_aeg_questions_answers_and_figures(index, tmp_path):
    listing = CliRunner().invoke(main, ["sessions", "represent", "aeg"])
    assert listing.exit_code == 0 and "transitions" in listing.output and "reliability" not in listing.output
    html, png = tmp_path / "paths.html", tmp_path / "paths.png"
    done = represent(index, "aeg", "transitions", "state=START", "top=1", "--abstraction", "phase",
                     "--json", "--html", str(html), "--png", str(png))  # fmt: skip
    assert done.exit_code == 0, done.output
    answer = json.loads(done.stdout)
    assert answer["method"] == "aeg" and answer["rows"][0]["count"] == 10
    assert "10 branches from 10 sessions at phase" in done.stderr and "passed" not in done.stderr
    assert "Most frequent execution transitions" in html.read_text()
    assert png.read_bytes().startswith(b"\x89PNG")


def test_command_explains_what_it_cannot_do(index):
    assert "explain_failure" in CliRunner().invoke(main, ["sessions", "represent", "deviance"]).output
    for args, message in (
        (("deviance", "explain_failure"), "needs at least 4 of each"),
        (("deviance", "timeline", "session=x"), "use divergent_paths"),
        (("deviance", "popular_facts", "5"), "NAME=VALUE"),
        (("deviance", "compare"), "needs name"),
        (("deviance", "popular_facts", "--llm"), "for global_cot"),
        (("deviance", "popular_facts", "--abstraction", "phase"), "for aeg"),
        (("aeg", "overview", "--outcomes", index), "cannot use --outcomes"),
        (("aeg", "reliability"), "deviance"),
        (("aeg", "loops", "top=many"), "whole number"),
    ):
        done = represent(index, *args)
        assert done.exit_code != 0 and message in done.output, done.output
