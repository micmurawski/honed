import json

import pytest

from honed.sessions import Sessions, SourceConfig
from honed.sessions.adapters import CodexAdapter

HEADER = "Chunk ID: 8a1a4b\nWall time: 0.0000 seconds\n"
FAILED = HEADER + "Process exited with code 1\nOriginal token count: 133\nOutput:\nfailed"


@pytest.mark.parametrize(
    "output,expected",
    [
        ({"exit_code": 0, "output": "Example: error"}, "success"),
        ('{"exit_code": 2, "output": "failed"}', "failure"),
        (
            [
                {"type": "input_text", "text": "Script completed"},
                {"type": "input_text", "text": '{"exit_code":1,"output":"bad query"}'},
            ],
            "failure",
        ),
        ([{"exit_code": 0}, {"exit_code": None}], None),
        ({"exit_code": False}, None),
        ({"output": '{"exit_code":1}'}, None),
        ("The docs show an error and exit_code=1", None),
        (FAILED, "failure"),
        (HEADER + "Process exited with code 0\nOutput:\nProcess exited with code 1", "success"),
        ("Exit code: -2\r\nWall time: 1 seconds\r\nOutput:\r\n", "failure"),
        (HEADER + "Process running with session ID 7\nOutput:\nExit code: 1", None),
        ("Output:\n" + FAILED, None),
        ("Process exited with code 1", None),
        (HEADER + "Process exited with code 1.5\nOutput:\n", None),
        (HEADER + "Process exited with code 1\n", None),
        ([{"type": "input_text", "text": FAILED}, {"exit_code": 0}], "success"),
    ],
)
def test_only_explicit_codex_exit_status_is_indexed(output, expected):
    assert CodexAdapter.result_status(output) == expected


@pytest.mark.parametrize(
    ("version", "output"),
    [("native-1", '{"exit_code":1,"output":"bad query"}'), ("codex-3", FAILED), ("codex-4", FAILED)],
)
def test_sync_reindexes_old_codex_parser_without_changing_captured_history(tmp_path, monkeypatch, version, output):
    source = tmp_path / "logs"
    source.mkdir()
    records = [
        {"type": "session_meta", "payload": {"id": "s"}},
        {
            "type": "response_item",
            "payload": {
                "type": "function_call_output",
                "call_id": "call",
                "output": output,
            },
        },
    ]
    path = source / "rollout-s.jsonl"
    text = "\n".join(map(json.dumps, records)) + "\n"
    path.write_text(text)
    with Sessions(tmp_path / "index.sqlite") as store:
        with monkeypatch.context() as patch:
            patch.setattr(CodexAdapter, "version", version)
            patch.setattr(CodexAdapter, "result_status", staticmethod(lambda _: None))
            store.ingest(SourceConfig(id="codex", harness="codex", root=source))
        old_session = next(iter(store.search(kind="tool_result"))).session
        assert old_session.events[-1].status is None
        store.sync()
        failure = next(iter(store.search(status="failure")))
        assert failure.event.reference.generation == 1
        assert old_session.events[-1].status is None
    assert path.read_text() == text
