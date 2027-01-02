"""A Codex command can span several response items and index checkpoints."""

import json

import pytest

from honed.sessions import Sessions
from honed.sessions.analysis import create_representation
from honed.sessions.analysis.representations import step_cases
from honed.sessions.rules import acts

HEADER = "Chunk ID: a1b2c3\nWall time: 0.1234 seconds\n"
SUCCESS = HEADER + "Process exited with code 0\nOutput:\nok"
FAILURE = HEADER + "Process exited with code 1\nOriginal token count: 2\nOutput:\nfailed"


def running(pid):
    return HEADER + f"Process running with session ID {pid}\nOriginal token count: 0\nOutput:\n"


def call(key, *, pid=None, command="python -m pytest -q"):
    name = "exec_command" if pid is None else "write_stdin"
    args = {"cmd": command} if pid is None else {"session_id": pid, "chars": ""}
    return {"type": "function_call", "name": name, "call_id": key, "arguments": json.dumps(args)}


def result(key, output):
    return {"type": "function_call_output", "call_id": key, "output": output}


def append(root, *items, session="test"):
    path = root / f"rollout-{session}.jsonl"
    initial = not path.exists()
    with path.open("a") as out:
        if initial:
            print(json.dumps({"type": "session_meta", "payload": {"id": session}}), file=out)
        for item in items:
            print(json.dumps({"type": "response_item", "payload": item}), file=out)


def test_polls_preserve_evidence_and_resolve_once_across_syncs(tmp_path):
    logs = tmp_path / "logs"
    logs.mkdir()
    context = {"type": "message", "role": "developer", "content": "<command_sessions>running 77</command_sessions>"}
    append(logs, call("exec"), result("exec", running(77)), context, call("poll1", pid=77))
    with Sessions(tmp_path / "index.sqlite") as db:
        db.add(logs, harness="codex")
        pending = db.get("test")
        assert "TEST:unknown" in create_representation([pending], "aeg").query("variants").rows[0]["variant"]
        assert step_cases([pending])[0].steps[0].unclear
        append(logs, result("poll1", running(77)), call("poll2", pid=77), result("poll2", FAILURE))
        db.sync()
        final = db.get("test")
        events = [e for e in final.events if e.kind.startswith("tool_")]
        assert [e.kind for e in events] == ["tool_call"] + ["tool_progress"] * 4 + ["tool_result"]
        assert events[-1].call_id == "exec" and events[-1].raw["payload"]["call_id"] == "poll2"
        assert [e.status for e in events if e.status] == ["failure"]
        assert len(pending.events) < len(final.events)
        assert [act.status for act in acts(events)] == ["failure"]
        assert [(step.error, step.unclear) for step in step_cases([final])[0].steps] == [(True, False)]
        aeg = create_representation([final], "aeg")
        assert "TEST:fail" in aeg.query("variants").rows[0]["variant"]
        work = create_representation([final], "workgraph")
        assert len(work.query("events", kind="tool_progress").rows) == 4
        (action,) = create_representation([final], "decision-trace").query("actions").rows
        assert action["status"] == "failure"
        assert action["event_ids"] == [e.id for e in events]
        assert aeg.sequences[0].actions[0].event_ids == action["event_ids"]
        (edge,) = create_representation([final], "weighted").query("transitions").rows
        assert (edge["source"], edge["target"]) == ("action:shell.exec", "result:failure")
        assert edge["examples"][0]["event_ids"] == (events[0].id, events[-1].id)


def test_transcripts_replay_the_native_poll_pairs_and_reindex_the_final_exit(tmp_path):
    logs = tmp_path / "logs"
    logs.mkdir()
    append(logs, call("exec"), result("exec", running(77)), call("poll", pid=77), result("poll", FAILURE))
    with Sessions(tmp_path / "index.sqlite") as db:
        db.add(logs, harness="codex")
        original = db.get("test")
        codex = original.export("codex")
        claude = original.export("claude")
        pairs = ["exec", "exec", "poll", "poll"]
        rows = [json.loads(line) for line in codex.text.splitlines()]
        assert [row["payload"]["call_id"] for row in rows if row["type"] == "response_item"] == pairs
        blocks = [json.loads(line)["message"]["content"][0] for line in claude.text.splitlines()]
        assert [block.get("id") or block["tool_use_id"] for block in blocks] == pairs
        assert blocks[-1]["is_error"]

        (logs / "rollout-copy.jsonl").write_text(codex.text)
        db.sync()
        copy = db.get(codex.session_id)
        assert [(e.call_id, e.status) for e in copy.events if e.kind == "tool_result"] == [("exec", "failure")]
        assert [a.status for a in acts(copy.events)] == ["failure"]


def test_polling_processes_are_scoped_and_can_finish_out_of_order(tmp_path):
    logs = tmp_path / "logs"
    logs.mkdir()
    append(logs, call("a"), result("a", running(11)), call("b"), result("b", running(22)),
           call("wait-a", pid=11), call("wait-b", pid=22), result("wait-b", SUCCESS), result("wait-a", FAILURE),
           call("c"), result("c", running(11)), call("wait-c", pid=11), result("wait-c", SUCCESS))
    append(logs, call("other", pid=11), result("other", FAILURE), session="unrelated")
    with Sessions(tmp_path / "index.sqlite") as db:
        db.add(logs, harness="codex")
        actions = create_representation([db.get("test")], "decision-trace").query("actions").rows
        assert [a["status"] for a in actions] == ["failure", "success", "success"]
        assert db.get("unrelated").events[-1].call_id == "other"


def test_a_late_poll_cannot_complete_a_reused_process_id(tmp_path):
    logs = tmp_path / "logs"
    logs.mkdir()
    append(logs, call("first"), result("first", running(77)), call("slow", pid=77), call("quick", pid=77),
           result("quick", SUCCESS), call("second"), result("second", running(77)), result("slow", FAILURE),
           call("cancel", pid=77), result("cancel", "aborted by user"))
    with Sessions(tmp_path / "index.sqlite") as db:
        db.add(logs, harness="codex")
        h = db.get("test")
        assert [(e.call_id, e.status) for e in h.events if e.kind == "tool_result"] == [("first", "success")]
        assert [(step.error, step.unclear) for step in step_cases([h])[0].steps] == [(False, False), (False, True)]


@pytest.mark.parametrize("output", [
    [{"type": "input_text", "text": '{"exit_code":0,"output":"example"}'},
     {"type": "input_text", "text": '{"exit_code":null}'}],
    [{"type": "input_text", "text": FAILURE}],
])
def test_flattening_content_blocks_cannot_invent_an_exit(tmp_path, output):
    logs = tmp_path / "logs"
    logs.mkdir()
    append(logs, call("a"), result("a", output))
    with Sessions(tmp_path / "index.sqlite") as db:
        db.add(logs, harness="codex")
        h = db.get("test")
        assert h.events[-1].status is None
        assert "TEST:unknown" in create_representation([h], "aeg").query("variants").rows[0]["variant"]
        assert step_cases([h])[0].steps[0].unclear
