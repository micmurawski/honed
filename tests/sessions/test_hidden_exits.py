"""A script's recorded status is not always that of the command that matters in it."""

import pytest

from honed.sessions.analysis.aeg.events import Case, canonical
from honed.sessions.analysis.aeg.exits import hidden, split, summary
from honed.sessions.analysis.aeg.graph import outcome
from honed.sessions.analysis.aeg.labels import command_family, label_case
from honed.sessions.analysis.representations.steps import steps_from_events
from honed.sessions.models import Event

FAILED = "FAILED tests/test_a.py::test_b - assert 1 == 2\n==== 2 failed, 10 passed in 1.20s ===="
PASSED = "============ 12 passed, 1 skipped in 0.52s ============"


def event(number, **kw):
    harness = kw.pop("harness", "claude")
    return Event(id=f"e{number}", source_id="s", session_id="s", run_id="r", harness=harness, raw={},
                 reference={"path": "x.jsonl", "generation": 0, "line": number, "byte_offset": 0,
                                                "byte_length": 1}, **{"text": "", **kw})  # fmt: skip


def ran(command, output="", *, status=None, harness="claude", number=1):
    return [
        event(number, kind="tool_call", role="assistant", tool_name="Bash", action_kind="shell.exec",
              call_id=f"c{number}", arguments={"command": command}, harness=harness),
        event(number + 1, kind="tool_result", role="tool", call_id=f"c{number}", text=output, status=status,
              harness=harness),
    ]  # fmt: skip


def actions(events):
    rows = [row for row in map(canonical, events) if row is not None]
    return label_case(Case("c", "s", "n", "t", "main", "claude", True, False, None, None, None, rows))


def label(*args, **kw):
    return actions(ran(*args, **kw))[0].label


@pytest.mark.parametrize("command", [
    "pytest", "cd app && pytest -q", "pytest -q 2>&1", "pytest &> log", "pytest && echo fine", "echo x | pytest",
    "ruff check . ; pytest", "pytest || exit 1", "set -e\npytest\necho done", "set -o pipefail; pytest | tail",
    "set -euo pipefail\npytest | tail\necho done", "pytest | tail; exit ${PIPESTATUS[0]}", "pytest; exit $?",
    "pytest; code=$?; echo $code; exit $code", "pytest && ls | head", "(cd app && pytest)", "pytest -k 'a | b; c'",
    "pytest  # then; | tail", "pytest;", "pytest\n", "cat <<'EOF' > f\na | b\nEOF\npytest",
    "echo $(ls | head; pwd) && pytest",
])  # fmt: skip
def test_a_pass_that_can_be_believed(command):
    assert label(command) == "TEST:ok"


@pytest.mark.parametrize("command", [
    "pytest | tail -5", "pytest 2>&1 | tee log", "pytest |& tail", "pytest; echo done", "pytest\necho done",
    "pytest || true", "pytest || echo failed", "pytest && echo ok || echo bad", "pytest &", "pytest; git status",
    "(cd app && pytest) | tail", "if pytest; then echo y; fi", "for f in a b; do pytest $f; done",
    "pytest | tail; exit $?", "uv run pytest -q | tail", "pytest <<< 'x' | tail",
])  # fmt: skip
def test_a_pass_the_command_could_hide_a_failure_behind(command):
    assert label(command) == "TEST:unknown"


def test_the_runners_own_summary_settles_a_hidden_result():
    assert label("pytest | tail", FAILED) == "TEST:fail"
    assert label("pytest | tail", PASSED) == "TEST:ok"
    assert label("pytest | tail", "no tests ran in 0.01s") == "TEST:unknown"
    assert label("python app.py | tail", FAILED) == "RUN:unknown"  # Not a test run: its text is only text.
    assert label("pytest", PASSED, status="failure") == "TEST:fail"  # A recorded failure is kept.


@pytest.mark.parametrize(("output", "said"), [
    (FAILED, "fail"), (PASSED, "ok"), ("3 passed in 0.1s", "ok"), ("1 error in 0.10s", "fail"),
    ("\x1b[31m==== 1 failed in 0.1s ====\x1b[0m", "fail"), (f"{FAILED}\n{PASSED}", "fail"),
    ("Tests:       1 failed, 3 passed, 4 total", "fail"), ("      Tests  4 passed (4)", "ok"),
    ("test result: FAILED. 1 passed; 1 failed;", "fail"), ("test result: ok. 2 passed; 0 failed;", "ok"),
    ("Ran 3 tests in 0.001s\n\nOK", "ok"), ("Ran 3 tests in 0.001s\n\nFAILED (failures=1)", "fail"),
    ("Ran 0 tests in 0.000s\n\nOK", None), ("12 failed attempts in the log", None), ("", None),
])  # fmt: skip
def test_summaries(output, said):
    assert summary(output) == said


def test_results_that_say_how_far_they_go():
    assert label("pytest", "Command running in background with ID: b1") == "TEST:unknown"
    codex = {"harness": "codex"}
    header = "Chunk ID: a\nWall time: 1.0 seconds\n"
    assert label("pytest", header + "Process exited with code 1\nOutput:\nx", **codex) == "TEST:fail"
    assert label("pytest", header + "Process exited with code 0\nOutput:\nx", **codex) == "TEST:ok"
    assert label("pytest", header + "Process running with session ID 7\nOutput:\n", **codex) == "TEST:unknown"
    assert label("pytest", "Exit code: 2\nWall time: 1 seconds\nOutput:\nx", **codex) == "TEST:fail"
    assert label("pytest", "Exit code: 2", **codex) == "TEST:unknown"
    assert label("pytest", header + "Process exited with code 1\n", **codex) == "TEST:unknown"
    assert label("pytest", "Output:\nProcess exited with code 0", **codex) == "TEST:unknown"
    assert label("pytest", '{"exit_code":1,"output":"example"}', **codex) == "TEST:fail"
    printed = header + "Process exited with code 0\nOutput:\nProcess exited with code 1"
    assert label("pytest", printed, **codex) == "TEST:ok"


@pytest.mark.parametrize(("command", "family"), [
    ("uv run pytest -q", "test"), ("uv run --with x -q pytest", "test"), (".venv/bin/pytest", "test"),
    (".venv/bin/python -m pytest", "test"), ("python3.13 -m pytest", "test"), ("npx vitest run", "test"),
    ("poetry run pytest", "test"), ("bundle exec rspec", "test"), ("coverage run -m pytest", "test"),
    ("./node_modules/.bin/jest", "test"), ("uv run ruff check", "build"), ("uv run app.py", "run"),
    ("uv run python app.py", "run"), ("npx create-app", "run"), ("grep pytest pyproject.toml", "search"),
    ("git commit -m 'fix\npytest\n'", "git"), ("python - <<'EOF'\npytest\nEOF", "run"), ("./bin/serve", "run"),
])  # fmt: skip
def test_what_a_command_runs(command, family):
    assert command_family(command) == family


def test_reading_and_editing_keep_their_labels():
    assert label("cat src/a.py | head") == "EXPLORE:src"
    assert label("sed -i s/a/b/ src/a.py | cat") == "EDIT:src"


def test_an_unknown_check_neither_passes_nor_clears_a_failure():
    done = event(99, kind="message", role="assistant", text="All done.")
    case = Case("c", "s", "n", "t", "main", "claude", True, False, None, None, None, [])
    failed = ran("pytest", FAILED, status="failure")
    unclear = ran("pytest | head -3", number=3)
    assert outcome(case, actions([*failed, *unclear, done])) == "abandoned"
    assert outcome(case, actions([*failed, *ran("pytest", number=3), done])) == "completed"


def test_steps_carry_what_is_known():
    events = [*ran("pytest | tail", FAILED), *ran("pytest | tail", number=3), *ran("pytest", number=5)]
    steps = steps_from_events(events)
    assert [(step.error, step.unclear) for step in steps] == [(True, False), (False, True), (False, False)]


def test_splitting_keeps_every_command_in_order():
    parts = split("cd a && b | c; d 'x;y' &\n\ne")
    assert [(part.text, part.operator) for part in parts] == [
        ("cd a", "&&"), ("b", "|"), ("c", ";"), ("d 'x;y'", "&"), ("e", "")]  # fmt: skip
    assert split("") == [] and split("'unclosed | x") and split("a <<EOF\nnever closed")
    assert not hidden(split("a"), 0)
