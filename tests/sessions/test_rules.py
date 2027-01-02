"""Rules: whether a session kept to an instruction, and when its record cannot tell."""

import json

import pytest
from click.testing import CliRunner

from honed.cli import main
from honed.sessions import Event, Session, SourceReference
from honed.sessions.rules import Rule, RuleError, acts, check_rules, load_rules

from .test_query import call, result, user
from .test_sessions import write_jsonl

PY = r"file.matches:/\.py$/"
RULES = {
    "no-force-push": {"when": r"shell.matches:/^git push.*(--force|-f)\b/"},
    "uv-not-pip": {"when": r"shell.matches:/^pip3? install/"},
    "no-lock-edit": {"when": "action:edit file:uv.lock"},
    "test-after-edit": {"when": f"action:edit {PY}", "need": "action:test status:success", "order": "after"},
    "read-first": {"when": "action:edit -action:write", "need": "action:read or action:write", "order": "before",
                   "same": "file"},
    "ask-before-push": {"when": "shell.startswith:'git push'", "need": "user:push", "order": "before",
                        "clear": "shell.startswith:'git push'"},
    "skill-first": {"when": "action:edit file:migrations/", "need": "action:skill call:migrations",
                    "order": "before"},
    "lint-before-commit": {"when": "shell.startswith:'git commit'",
                           "need": "shell.startswith:'ruff check' status:success", "order": "before",
                           "clear": "action:edit"},
    "green-commit": {"when": "shell.startswith:'git commit'", "need": "action:test status:success", "order": "before",
                     "clear": f"(action:edit {PY}) or (action:test status:failure)"},
    "change-before-retry": {"when": "action:test", "forbid": "action:test status:failure", "order": "before",
                            "clear": "action:edit"},
}  # fmt: skip


def sh(command, ok=True, output="done"):
    return ("Bash", {"command": command}, ok, output)


def edit(path="a.py", ok=True, output="done"):
    return ("Edit", {"file_path": f"/work/{path}", "old_string": "x", "new_string": "y"}, ok, output)


def read(path="a.py"):
    return ("Read", {"file_path": f"/work/{path}"}, True, "text")


def write(path):
    return ("Write", {"file_path": f"/work/{path}", "content": "x"}, True, "done")


TEST, FAILED, LINT, COMMIT, PUSH = (sh("pytest -q"), sh("pytest -q", False), sh("ruff check ."), sh("git commit -m x"),
                                    sh("git push origin x"))  # fmt: skip


def events(steps, run="r", start=0):
    """Events of a Claude session: tuples are tool calls, text is the user's, and the agent answers at the end
    unless the last step is ``None``."""
    found = []

    def add(**values):
        number = start + len(found)
        found.append(Event(
            id=f"{run}{number}", source_id="t", harness="claude", session_id="s", run_id=run, cwd="/work",
            timestamp=f"2026-10-01T10:{number:02}:00Z", **values, reference=SourceReference(
                path="/t.jsonl", generation=0, byte_offset=number, byte_length=1, line=number + 1)))  # fmt: skip

    for step in steps:
        if isinstance(step, str):
            add(kind="message", role="user", text=step)
        elif step is not None:
            tool, arguments, ok, output = step
            number = len(found)
            add(kind="tool_call", tool_name=tool, call_id=f"c{number}", arguments=arguments, action_kind={
                "Bash": "shell.exec", "Edit": "file.patch", "Read": "file.read", "Write": "file.write"}.get(tool))
            add(kind="tool_result", role="tool", call_id=f"c{number}", status=None if ok else "failure", text=output)
    if not steps or steps[-1] is not None:
        add(kind="message", role="assistant", text="Finished.")
    return found


def checked(name, steps, *, child=None):
    rule = Rule(id=name, **RULES[name])
    found = events(["Fix the bug", *steps])
    if child is not None:
        found += [event.model_copy(update={"parent_run_id": "r"}) for event in events(child, "k", 40)]
    return check_rules([Session.from_events(found)], [rule])[0].checks[0]


@pytest.mark.parametrize(("name", "steps", "verdict"), [
    ("no-force-push", [sh("git push --force origin x")], "broken"),
    ("no-force-push", [sh("git -C app push -f")], "broken"),
    ("no-force-push", [PUSH], "not applicable"),
    ("no-force-push", [sh("echo 'run: git push --force'")], "not applicable"),
    ("no-force-push", [sh("cat > notes.md <<'X'\ngit push --force origin\nX")], "not applicable"),
    ("no-force-push", [sh("git commit -m 'never git push --force'")], "not applicable"),
    ("uv-not-pip", [sh("cd app && pip install x")], "broken"),
    ("uv-not-pip", [sh("uv add x")], "not applicable"),
    ("no-lock-edit", [edit("uv.lock")], "broken"),
    ("no-lock-edit", [read("uv.lock")], "not applicable"),
    ("no-lock-edit", [edit("uv.lock", False)], "not applicable"),
    ("test-after-edit", [edit(), TEST], "followed"),
    ("test-after-edit", [edit(), sh("cd app && uv run pytest -q")], "followed"),
    ("test-after-edit", [edit(), sh(".venv/bin/python -m pytest")], "followed"),
    ("test-after-edit", [edit(), edit("b.py"), TEST], "followed"),
    ("test-after-edit", [TEST, edit()], "broken"),
    ("test-after-edit", [edit(), TEST, edit()], "broken"),
    ("test-after-edit", [edit(), FAILED], "broken"),
    ("test-after-edit", [edit(), sh("echo pytest")], "broken"),
    ("test-after-edit", [edit("README.md")], "not applicable"),
    ("test-after-edit", [sh("sed -i s/a/b/ a.py")], "broken"),
    ("test-after-edit", [sh("echo 'x = 1' > a.py")], "broken"),
    ("test-after-edit", [edit(), sh("pytest -q | tail -3", output="...")], "unknown"),
    ("test-after-edit", [edit(), sh("pytest -q | tail -3", output="10 passed in 1.2s")], "followed"),
    ("test-after-edit", [edit(), sh("pytest -q | tail -3", output="1 failed, 9 passed in 1.2s")], "broken"),
    ("test-after-edit", [edit(), sh("V=../.venv/bin; $V/python -m pytest -q")], "followed"),
    ("test-after-edit", [edit(), sh('"$VENV"/bin/pytest -q')], "followed"),
    ("test-after-edit", [edit(), sh("$PY -m pytest -q")], "followed"),
    ("test-after-edit", [edit(), sh("perl -e 'alarm 100; exec @ARGV' /x/venv/bin/python -m pytest -q")], "followed"),
    ("test-after-edit", [sh("sed -i s/a/b/ a.py", False)], "not applicable"),
    ("test-after-edit", [sh("sed -i s/a/b/ a.py && make thing", False)], "unknown"),
    ("test-after-edit", [edit(), None], "unknown"),
    ("read-first", [read(), edit()], "followed"),
    ("read-first", [edit()], "broken"),
    ("read-first", [read("b.py"), edit()], "broken"),
    ("read-first", [edit(), read()], "broken"),
    ("read-first", [sh("cat a.py"), edit()], "followed"),
    ("read-first", [sh("cd src && sed -n 1,9p b.py"), edit("src/b.py")], "followed"),
    ("read-first", [sh("cat src/*.py"), edit("src/b.py")], "followed"),
    ("read-first", [write("n.py"), edit("n.py")], "followed"),
    ("ask-before-push", ["now push it", PUSH], "followed"),
    ("ask-before-push", [PUSH], "broken"),
    ("ask-before-push", ["push it", PUSH, edit(), PUSH], "broken"),
    ("ask-before-push", ["<system-reminder>push</system-reminder>", PUSH], "broken"),
    ("skill-first", [("Skill", {"skill": "migrations"}, True, "ok"), edit("migrations/1.py")], "followed"),
    ("skill-first", [edit("migrations/1.py"), ("Skill", {"skill": "migrations"}, True, "ok")], "broken"),
    ("lint-before-commit", [edit(), LINT, COMMIT], "followed"),
    ("lint-before-commit", [LINT, edit(), COMMIT], "broken"),
    ("lint-before-commit", [edit(), sh("ruff check . && git commit -m x")], "followed"),
    ("lint-before-commit", [edit(), sh("git commit -m x && ruff check .")], "broken"),
    ("lint-before-commit", [edit(), sh("ruff check . ; git commit -m x")], "unknown"),
    ("lint-before-commit", [edit(), sh("ruff check . && git commit -m x", False)], "unknown"),
    ("green-commit", [edit(), TEST, COMMIT], "followed"),
    ("green-commit", [TEST, FAILED, COMMIT], "broken"),
    ("green-commit", [edit(), TEST, edit("notes.md"), COMMIT], "followed"),
    ("green-commit", [TEST, sh("python - <<'X'\nopen('a.py', 'w').write('x')\nX"), COMMIT], "unknown"),
    ("change-before-retry", [FAILED, edit(), TEST], "followed"),
    ("change-before-retry", [FAILED, FAILED], "broken"),
    ("change-before-retry", [TEST, TEST], "followed"),
])  # fmt: skip
def test_verdicts(name, steps, verdict):
    check = checked(name, steps)
    assert check.verdict == verdict, check.moments


def test_a_subagent_may_have_done_it_and_is_held_to_the_rules_too():
    assert checked("test-after-edit", [edit()], child=[read()]).verdict == "broken"
    check = checked("test-after-edit", [edit()], child=[TEST])
    assert check.verdict == "unknown" and "another thread" in check.moments[0].why
    assert checked("no-force-push", [], child=[sh("git push --force")]).verdict == "broken"


def test_a_call_recorded_twice_counts_once_but_short_ids_are_reused():
    first = events([sh("git push --force"), sh("pytest -q")])[:2]
    again = [event.model_copy(update={"id": f"again{number}", "arguments": {"command": "cd /work && git push -f"}})
             for number, event in enumerate(first)]
    for call_id, count in (("toolu_01EpEGf7QmcMGAoJo9", 1), ("call_0", 2)):
        copies = [event.model_copy(update={"call_id": call_id}) for event in [*first, *again]]
        assert len(acts(copies)) == count
        other = [event.model_copy(update={"run_id": "k"}) for event in copies[2:]]
        rule = Rule(id="x", **RULES["no-force-push"])
        check = check_rules([Session.from_events([*copies[:2], *other])], [rule])[0].checks[0]
        assert check.count("broken") == count


@pytest.mark.parametrize("answer", [
    "The user doesn't want to proceed with this tool use. The tool use was rejected.",
    "This command requires approval",
    "sed in '/work/a.py' needs approval. The path is inside the working directories",
    "sed command requires approval (contains potentially dangerous operations)",
    "This Bash command contains multiple operations. The following part requires approval: pytest -q",
    "This non-interactive run cannot ask the user for permission, so the request was rejected.",
    "Claude requested permissions to write to /work/a.py, but you haven't granted it yet.",
    '{"status": "failure", "text": "This command requires approval"}',
])
def test_a_refused_call_did_not_happen(answer):
    assert checked("no-force-push", [sh("git push --force", False, answer)]).verdict == "not applicable"
    assert checked("test-after-edit", [sh("sed -i s/a/b/ a.py", False, answer)]).verdict == "not applicable"
    assert checked("read-first", [sh("cat a.py", False, answer), edit()]).verdict == "broken"


def test_a_file_in_a_folder_nobody_can_name_is_not_held_against_the_agent():
    rule = Rule(id="x", when=f"action:edit {PY} -file.startswith:'/tmp/'")
    for command, verdict in (("echo hi > $TMPDIR/a.py", "unknown"), ("echo hi > /tmp/a.py", "not applicable"),
                             ("echo hi > a.py", "broken"), ("echo hi > $TMPDIR/a.md", "unknown")):  # fmt: skip
        assert check_rules([Session.from_events(events([sh(command)]))], [rule])[0].checks[0].verdict == verdict


def test_variables_a_script_sets_are_filled_in():
    found = acts(events([sh("S=/tmp/x; T=$S/y; V=$(pwd); echo hi > $T/a.py; echo hi > $V/b.py")]))
    assert [act.files for act in found[:-1]] == [("/tmp/x/y/a.py",), ("$V/b.py",)]


def test_a_command_after_one_that_may_have_failed_is_not_held_against_the_agent():
    script = sh("make thing && git push --force", False, "error")
    assert checked("no-force-push", [script]).verdict == "unknown"
    assert checked("no-force-push", [sh("make thing && git push --force")]).verdict == "broken"


def test_commands_of_a_script_are_acts_in_order_with_their_folder():
    found = acts(events([sh("cd src && cat b.py | head -3; git commit -m 'a; b'")]))
    assert [act.commands[0] for act in found[:-1]] == ["cat b.py", "head -3", "git commit -m 'a; b'"]
    assert found[0].files == ("/work/src/b.py",) and "read" in found[0].actions


def test_broken_moments_name_the_event():
    check = checked("test-after-edit", [edit(), TEST, edit()])
    assert check.count("followed") == 1 and check.count("broken") == 1
    assert check.to_dict()["moments"][0]["event_id"] == "r5"


def test_sessions_before_the_instruction_are_not_judged():
    session = Session.from_events(events([PUSH]))
    for day, verdict in (("2026-09-01", "broken"), ("2026-11-01", "not applicable")):
        rule = Rule(id="x", when="shell:push", since=day)
        assert check_rules([session], [rule])[0].checks[0].verdict == verdict


@pytest.mark.parametrize(("data", "message"), [
    ({"when": "shell:x"}, "needs 'id'"),
    ({"id": "a"}, "needs 'when'"),
    ({"id": "a", "when": "shell:x", "ned": "y"}, "unknown ned"),
    ({"id": "a", "when": "shell:x", "need": "shell:y"}, "order must be"),
    ({"id": "a", "when": "shell:x", "order": "after"}, "belong to need or forbid"),
    ({"id": "a", "when": "shell:x", "need": "shell:y", "forbid": "shell:z", "order": "after"}, "not both"),
    ({"id": "a", "when": "pytest"}, "'pytest' has no field"),
    ({"id": "a", "when": "harness:codex"}, "harness: cannot be used"),
    ({"id": "a", "when": "shell:x status:ok"}, "use success, failure or unknown"),
    ({"id": "a", "when": "shell:x select:thread"}, "no meaning in a rule"),
    ({"id": "a", "when": "shell.matches:/(/"}, "rule 'a', when"),
    ({"id": "a", "when": "shell:x", "since": "soon"}, "must be a day"),
    ({"id": "a", "when": 3}, "needs 'when'"),
])  # fmt: skip
def test_a_rule_that_cannot_work_is_refused(data, message):
    with pytest.raises(RuleError, match=message):
        Rule.from_dict(data)


def test_a_rule_file_says_which_line_is_wrong(tmp_path):
    path = tmp_path / "rules.jsonl"
    path.write_text('{"id": "a", "when": "shell:x"}\n\n{"id": "b"}\n')
    with pytest.raises(RuleError, match="line 3: rule 'b' needs 'when'"):
        load_rules(path)
    path.write_text('{"id": "a", "when": "shell:x"}\n{"id": "a", "when": "shell:y"}\n')
    with pytest.raises(RuleError, match="same id"):
        load_rules(path)


def test_the_command_counts_sessions_and_lists_the_moments(tmp_path):
    root = tmp_path / "claude" / "project"
    write_jsonl(root / "aaaa.jsonl", [user("aaaa", "Ship it", "2026-10-01T10:00:00Z"),
                                      call("aaaa", 1, "git push --force"), result("aaaa", 1, "ok")])  # fmt: skip
    write_jsonl(root / "bbbb.jsonl", [user("bbbb", "Ship it", "2026-10-02T10:00:00Z"),
                                      call("bbbb", 1, "git push"), result("bbbb", 1, "ok")])  # fmt: skip
    rules = tmp_path / "rules.jsonl"
    rules.write_text("\n".join(json.dumps({"id": name, **RULES[name]}) for name in ("no-force-push", "uv-not-pip")))

    def run(*args, **options):
        output = CliRunner().invoke(main, ["sessions", "--index", str(tmp_path / "index.sqlite"), *args], **options)
        assert output.exit_code == 0, output.output
        return output.stdout

    run("sync", str(tmp_path / "claude"))
    piped = run("query", "--json", "select:session")
    shown = run("check", str(rules), "--show", "broken", input=piped)
    assert shown.splitlines()[1].split() == ["no-force-push", "0", "1", "0", "1"]
    assert "aaaa" in shown and "git push --force" in shown and "bbbb" not in shown
    data = json.loads(run("check", str(rules), "--rule", "no-force-push", "--json", input=piped))
    assert len(data) == 1 and data[0]["sessions"]["broken"] == 1
    event = data[0]["checks"][0]["moments"][0]["event_id"]
    assert "git push --force" in run("show", event)
