"""The same recorded events as weighted counts, individual events and linked actions."""

import json
import sqlite3
from contextlib import closing

import pytest
from click.testing import CliRunner

from honed.cli import main
from honed.sessions import Session, Sessions
from honed.sessions.analysis import (
    DecisionTraceView,
    GraphRepresentation,
    WeightedPatternView,
    WorkGraphView,
    create_representation,
)
from honed.sessions.analysis.representation import CATALOG, methods
from honed.sessions.analysis.representations import NotEnoughData, StepCase, UnsupportedQuery, ask, step_cases, tools
from honed.sessions.redact import Redaction

from . import test_graph_cli
from .test_round_trip import ev
from .test_sessions import write_jsonl

index = test_graph_cli.index


@pytest.fixture
def histories(index):
    with Sessions(index) as store:
        yield [store.get(r["data"]["id"]) for r in json.loads(test_graph_cli.queried(index))["results"]]


def represent(index, *args, query="select:session"):
    return CliRunner().invoke(main, ["s", "--index", index, "rp", *args], input=test_graph_cli.queried(index, query))


def test_native_codex_exit_headers_agree_across_all_four_graphs(tmp_path):
    root = tmp_path / "codex"
    records = [{"type": "session_meta", "payload": {"id": "sample"}}]
    for code in (1, 0):
        call = {
            "type": "function_call",
            "name": "exec_command",
            "call_id": f"call_{code}",
            "arguments": json.dumps({"cmd": "python -m unittest"}),
        }
        output = (
            f"Chunk ID: ff{code}\nWall time: 0.0300 seconds\nProcess exited with code {code}\n"
            f"Original token count: 6\nOutput:\nProcess exited with code {1 - code}"
        )
        result = {"type": "function_call_output", "call_id": call["call_id"], "output": output}
        records.extend({"type": "response_item", "payload": item} for item in (call, result))
    write_jsonl(root / "rollout-sample.jsonl", records)
    with Sessions(tmp_path / "codex.sqlite") as store:
        store.add(root, harness="codex")
        histories = [store.get("sample")]
        aeg = create_representation(histories, "aeg")
        assert aeg.query("transitions", state="TEST:fail").rows[0]["target"] == "TEST:ok"
        weighted = create_representation(histories, "weighted")
        transitions = weighted.query("transitions", source="action:shell.exec").rows
        assert {t["target"] for t in transitions} == {"result:failure", "result:success"}
        work = create_representation(histories, "workgraph")
        trace = create_representation(histories, "decision-trace")
        for status in ("failure", "success"):
            (action,) = trace.query("actions", status=status).rows
            (result,) = work.query("events", kind="tool_result", status=status).rows
            assert action["event_ids"][1:] == result["event_ids"]


def test_weighted_questions_keep_the_original_counts_and_examples(histories, index):
    view = create_representation(iter(histories), "weighted", pattern_lengths=(3, 2))
    assert isinstance(view, WeightedPatternView)
    assert view.query("activities", top="1").rows == [{"key": "action:shell.exec", "occurrences": 4, "cases": 2}]
    assert view.activities() == view.query("activities")
    assert view.patterns(length=2) == view.query("patterns", length=2)
    assert view.transitions() == view.query("transitions")
    assert len(view.transition_counts) == sum(len(p.activities) == 2 for p in view.pattern_counts)
    pairs = view.query("patterns", length=2).rows
    legacy = json.loads(test_graph_cli.graph(index, "weighted", "-o", "json").stdout)
    assert json.loads(json.dumps(pairs)) == legacy["patterns"]
    after_shell = view.query("transitions", source="action:shell.exec").rows
    assert {p["source"] for p in after_shell} == {"action:shell.exec"}
    assert {p["target"] for p in after_shell} == {"result:failure", "result:unreported"}
    assert all(len(e["event_ids"]) == 2 for p in after_shell for e in p["examples"])
    with pytest.raises(LookupError, match="unknown source"):
        view.query("transitions", source="missing")
    with pytest.raises(ValueError, match="not counted"):
        view.query("patterns", length=4)
    with pytest.raises(TypeError, match="abstraction"):
        create_representation(histories, "weighted", abstraction="phase")
    triples = create_representation(histories, "weighted", pattern_lengths=(3,))
    with pytest.raises(ValueError, match="pairs"):
        triples.query("transitions")
    assert {q.name for q in triples.queries()} == {"patterns", "activities"}
    schemas = {tool["name"]: tool["input_schema"] for tool in tools([triples])}
    assert "weighted__transitions" not in schemas
    assert schemas["weighted__patterns"]["properties"]["length"]["enum"] == [3]
    listing = represent(index, "weighted", "--pattern-length", "3")
    assert listing.exit_code == 0 and "length=3" in listing.output and "transitions" not in listing.output
    for length in (0, 1, -1):
        error = represent(index, "weighted", "patterns", f"length={length}")
        assert error.exit_code != 0 and "at least 2" in error.output
        assert f"--pattern-length {length}" not in error.output


def test_graph_filter_guidance_distinguishes_typos_from_no_results(index, histories):
    for args, suggestion in [
        (("workgraph", "events", "kind=tool-result"), "kind=tool_result"),
        (("decision-trace", "actions", "status=failed"), "status=failure"),
    ]:
        result = represent(index, *args, "--json")
        assert result.exit_code != 0 and suggestion in result.output
        assert suggestion in represent(index, args[0]).output
    view = create_representation(histories, "decision-trace")
    assert len(view.query("actions", status="failure").rows) == 2
    empty = view.query("actions", status="success")
    assert not empty.rows and "No matching actions" in empty.text
    spec = next(t for t in tools([view]) if t["name"] == "decision-trace__actions")
    assert "failure" in spec["input_schema"]["properties"]["status"]["examples"]
    for value in (True, 1.7, None):
        with pytest.raises(TypeError, match="whole number"):
            view.query("actions", top=value)


def test_recorded_filter_extensions_are_queryable_but_private():
    item = ev(1, "tool_result", "tool", status="custom-state")
    view = create_representation([Session.from_events([item])], "workgraph")
    assert view.query("events", status="custom-state").rows[0]["event_ids"] == [item.id]
    assert "custom-state" not in json.dumps(tools([view]))


def test_same_named_tools_are_rejected_before_model_selection(histories):
    views = [create_representation([h], "decision-trace") for h in histories]
    with pytest.raises(ValueError, match="duplicate analysis tool"):
        tools(views)
    with pytest.raises(ValueError, match="duplicate analysis tool"):
        ask(reversed(views), "What failed?", lambda prompt: pytest.fail("Ambiguous prompt"))


def test_deriving_a_view_cannot_replace_the_builtin(histories):
    class Child(WeightedPatternView):
        pass

    assert all(spec.load().method == name for name, spec in CATALOG.items())
    with pytest.raises(TypeError):
        methods()["weighted"] = Child
    assert type(create_representation(histories, "weighted")) is WeightedPatternView


def test_calls_and_results_stay_traceable_across_views(histories, index):
    events = create_representation(histories, "workgraph")
    decisions = create_representation(histories, "decision-trace")
    assert isinstance(events, WorkGraphView) and isinstance(decisions, DecisionTraceView)
    for view in (events, decisions):
        exported = json.loads(test_graph_cli.graph(index, view.method, "-o", "json").stdout)["graphs"]
        assert json.loads(json.dumps([g.to_dict() for g in view.graphs])) == [row["graph"] for row in exported]
        assert [row["session_id"] for row in view.query("overview").rows] == [h.id for h in histories]
        assert len(view.query("signals", session="aaaa").rows) == 1
        assert view.query("overview", top=1).caveats and not view.query("overview", top=2).caveats
        with pytest.raises(LookupError, match="no selected"):
            view.query("overview", session="elsewhere")
    assert events.query("signals").rows == decisions.query("signals").rows
    results = events.query("events", kind="tool_result", status="failure").rows
    actions = decisions.query("actions", status="failure").rows
    assert len(results) == len(actions) == 2
    for result, action in zip(results, actions, strict=True):
        assert result["session_id"] == action["session_id"]
        assert len(action["event_ids"]) == 2 and result["event_ids"] == action["event_ids"][1:]
    with pytest.raises(UnsupportedQuery, match="use decision-trace"):
        events.query("actions")
    choice = json.dumps({"tool": "decision-trace__actions", "input": {"status": "failure"}})
    assert ask([events, decisions], "Which actions failed?", lambda _: choice).rows == actions


def test_explicit_threads_and_multi_stream_sessions_keep_their_boundaries():
    root = ev(0, role="user", text="Run tests")
    child = ev(1, text="Worker result").model_copy(update={"run_id": "worker", "parent_run_id": root.run_id})
    history = Session.from_events([root, child])
    worker = next(t for t in history.threads if t.parent_id)
    weighted = create_representation([history], "weighted")
    assert weighted.case_count == 1 and len(weighted.walks) == 2
    assert not weighted.query("patterns").rows  # No pair crosses the stream boundary.
    threads = create_representation([history], "weighted", case_scope="thread")
    assert threads.case_count == 2 and threads.case_scope == "thread"
    assert create_representation([worker], "weighted").case_scope == "thread"
    overlap = create_representation([history, worker], "weighted")
    assert overlap.walks == threads.walks and overlap.activity_counts == threads.activity_counts
    root_thread = history.root_threads[0]
    assert len(create_representation([history, root_thread], "aeg").cases) == 1
    assert len(create_representation([history, worker], "aeg").cases) == 2
    for method in ("workgraph", "decision-trace"):
        view = create_representation([history, worker], method)
        whole, single = view.query("overview").rows
        assert whole["streams"] == 2 and whole["thread_id"] is None
        assert single["streams"] == 1 and single["thread_id"] == worker.id
        assert view.query("overview", session=worker.id).rows == [single]
        assert view.query("overview", session=history.metadata.native_id).rows == [whole, single]


@pytest.mark.parametrize("method", ["aeg", "weighted"])
def test_piping_both_sessions_and_their_threads_counts_each_stream_once(index, method):
    runner = CliRunner()
    sessions = json.loads(test_graph_cli.queried(index))
    threads = json.loads(test_graph_cli.queried(index, "select:thread"))
    mixed = json.dumps({"results": sessions["results"] + threads["results"]})
    for args in (["g", method, "-o", "json"], ["rp", method, "overview" if method == "aeg" else "patterns", "--json"]):
        cmd = ["s", "--index", index, *args]
        single = runner.invoke(main, cmd, input=json.dumps(threads))
        combined = runner.invoke(main, cmd, input=mixed)
        assert single.exit_code == combined.exit_code == 0, combined.output
        assert json.loads(single.stdout) == json.loads(combined.stdout)


def _session_with_run(sid, run, source="local", harness="pi"):
    return Session.from_events([
        event.model_copy(update={"id": f"{sid}-{event.id}", "session_id": sid, "session_native_id": sid,
                                 "source_id": source, "run_id": run, "harness": harness})
        for event in [ev(0, role="user", text="Run tests"), ev(1, text="Done")]
    ])


@pytest.mark.parametrize(("sids", "runs", "harnesses"), [
    (("first", "second"), ("main", "main"), ("pi", "pi")),
    (("first", "second"), ("matching-prefix-a", "matching-prefix-b"), ("pi", "pi")),
    (("same", "same"), ("main", "main"), ("pi", "codex")),
])
def test_case_support_and_saved_walks_use_full_stream_identity(tmp_path, sids, runs, harnesses):
    from honed.sessions.analysis import graphquery, graphstore

    inputs = [
        _session_with_run(sid, run, harness=harness).root_thread
        for sid, run, harness in zip(sids, runs, harnesses, strict=True)
    ]
    assert len(step_cases(inputs)) == 2
    aeg = create_representation(inputs, "aeg")
    assert aeg.query("transitions", state="START").rows[0]["branches"] == 2
    weighted = create_representation(inputs, "weighted")
    (pair,) = weighted.query("transitions").rows
    assert pair["cases"] == len(pair["examples"]) == weighted.case_count == 2
    assert len({e["case_id"] for e in pair["examples"]}) == 2
    graphstore.save(tmp_path, "weighted", graphstore.from_weighted(weighted, inputs), histories=inputs)
    graphstore.save(tmp_path, "aeg", graphstore.from_aeg(aeg), histories=inputs)
    for kind in ("workgraph", "decision-trace"):
        view = create_representation(inputs, kind)
        graphs = [graphstore.from_session_graph(kind, h, g) for h, g in zip(inputs, view.graphs, strict=True)]
        graphstore.save(tmp_path, kind, graphs, histories=inputs)
    threads = graphquery.execute([tmp_path], "select:thread")
    assert len(threads) == 2 and {t.data["session_id"] for t in threads} == set(sids)
    assert all(t.data["walks"] == 4 for t in threads)
    for entry in graphstore.read_manifest(tmp_path)["exports"].values():
        assert len(entry["input"]["sessions"]) == len(set(entry["input"]["threads"])) == 2


def test_steps_refuse_different_revisions_of_the_same_session_in_either_order():
    original = _session_with_run("shared", "main")
    updated = Session.from_events([{**e.model_dump(), "text": "Updated"} for e in original.events])
    for histories in ([original, updated.root_thread], [updated.root_thread, original]):
        with pytest.raises(ValueError, match="ambiguous session"):
            step_cases(histories)


@pytest.mark.parametrize("method", ["aeg", "weighted", "workgraph", "decision-trace"])
def test_repeated_input_is_idempotent_but_conflicting_copies_are_ambiguous(method):
    h = _session_with_run("shared", "main")
    query = "patterns" if method == "weighted" else "overview"
    assert create_representation([h, h], method).query(query) == create_representation([h], method).query(query)
    with pytest.raises(ValueError, match="ambiguous session"):
        create_representation([h, _session_with_run("shared", "main", "another source")], method)


def test_saved_graphs_never_recover_unmasked_commands_paths_or_titles(tmp_path):
    from honed.sessions.analysis import graphstore
    from honed.sessions.analysis.export import export_workgraphs

    marker = "fictional-private-project"
    path = f"/home/fictional/{marker}"
    args = {"cmd": f"python -m pytest {path}/test_app.py", "path": path}
    call = ev(1, "tool_call", harness="codex", tool_name="exec_command", call_id="c", arguments=args)
    call = call.model_copy(update={"cwd": path})
    result = ev(2, "tool_result", "tool", harness="codex", call_id="c", status="failure", text=f"Failed {marker}")
    session = Session.from_events([call, result])
    metadata = {**session.metadata.model_dump(), "title": marker, "cwd": path}
    history = Session.from_events(session.events, metadata=metadata)
    policy = Redaction(literals=(marker,))
    for kind in ("aeg", "weighted", "workgraph", "decision-trace"):
        view = create_representation([history], kind, redaction=policy)
        if kind == "aeg":
            assert marker not in str(view.cases)
            assert "TEST:fail" in view.query("variants").rows[0]["variant"]
            graphs = graphstore.from_aeg(view)
        elif kind == "weighted":
            graphs = graphstore.from_weighted(view, [history])
        else:
            graphs = [graphstore.from_session_graph(kind, history, view.graphs[0])]
            export_workgraphs(None, tmp_path / kind, histories=[history], graphs=view.graphs, representation=kind)
        assert marker not in str(graphs) and "[REDACTED:literal]" in str(graphs)
        database = graphstore.save(tmp_path, kind, graphs, histories=[history])
    with closing(sqlite3.connect(database)) as db:
        dump = "\n".join(db.iterdump())
        assert marker not in dump and call.id in dump
    for file in tmp_path.rglob("*.html"):
        assert marker not in file.read_text()
    assert history.metadata.title == marker


def test_redacting_event_content_preserves_links_even_when_text_matches_an_id():
    call = ev(1, "tool_call", harness="codex", tool_name="exec_command", call_id="c", arguments={"id": "e1"})
    result = ev(2, "tool_result", "tool", text="private", harness="codex", call_id="c", status="failure")
    history = Session.from_events([call, result])
    policy = Redaction(literals=("e1", "codex", "tool_call", "private", "failure"))
    work = create_representation([history], "workgraph", redaction=policy)
    trace = create_representation([history], "decision-trace", redaction=policy)
    (action,) = trace.query("actions", status="failure").rows
    assert action["event_ids"] == [call.id, result.id]
    assert "private" not in action["summary"] and "[REDACTED:literal]" in action["summary"]
    for source in (work.graphs[0], trace.graphs[0].source_graph):
        expanded = source.expand_source_events([call.id, result.id])
        assert "private" not in expanded and expanded.count("[REDACTED:literal]") >= 2
        assert expanded.count(call.id) == 1  # The top-level ID remains, the nested argument is masked.


@pytest.mark.parametrize(("method", "question"), [("workgraph", "events"), ("decision-trace", "actions")])
@pytest.mark.parametrize("policy", [None, Redaction(), Redaction(literals=("/home/example/private",))])
def test_graph_content_has_no_replay_exemptions(method, question, policy):
    marker = "/home/example/private"
    call = ev(1, "tool_call", tool_name="exec_command", call_id="c",
              arguments={"cwd": marker, "nested": [{"cwd": marker}]})
    view = create_representation([Session.from_events([call])], method, redaction=policy)
    (row,) = view.query(question).rows
    assert row["event_ids"] == [call.id]
    assert marker not in row["summary"]
    assert marker not in view.graphs[0].expand_source_events([call.id])


@pytest.mark.parametrize(
    ("method", "question"), [("workgraph", "events"), ("decision-trace", "actions"), ("weighted", "patterns")]
)
def test_one_history_is_enough_and_queries_respect_redaction(histories, method, question):
    policy = Redaction(literals=("pytest", "1 failed", "shell.exec"))
    view = create_representation(histories[:1], method, redaction=policy)
    assert isinstance(view, GraphRepresentation)
    answer = str(view.query(question))
    assert "[REDACTED:literal]" in answer
    assert "pytest" not in answer and "1 failed" not in answer and "shell.exec" not in answer
    assert f"{method}__{question}" in {tool["name"] for tool in tools([view])}
    with pytest.raises(NotEnoughData):
        create_representation([], method)
    with pytest.raises(TypeError, match="Session or a Thread"):
        create_representation([StepCase("id", [])], method)
    with pytest.raises(ValueError, match="labels"):
        create_representation(histories, method, outcomes={})
    with pytest.raises(ValueError, match="positive"):
        view.query(question, top=0)


@pytest.mark.parametrize(
    ("method", "question"), [("weighted", "patterns"), ("workgraph", "events"), ("decision-trace", "actions")]
)
def test_cli_discovery_answers_and_figures(index, tmp_path, method, question):
    listing = CliRunner().invoke(main, ["s", "represent", method])
    assert listing.exit_code == 0 and question in listing.stdout
    html, png = tmp_path / "plot.html", tmp_path / "plot.png"
    output = represent(
        index, method, question, "top=1", "--json", "--html", str(html), "--png", str(png), query="shell:pytest"
    )
    assert output.exit_code == 0, output.output
    answer = json.loads(output.stdout)
    assert answer["method"] == method and len(answer["rows"]) == 1
    assert "<svg" in html.read_text() and png.read_bytes().startswith(b"\x89PNG")
    if method != "weighted":
        assert answer["rows"][0]["thread_id"]
        assert "Increase top" in answer["caveats"][0]
    assert "cannot use --outcomes" in represent(index, method, question, "--runs", str(tmp_path)).output


def test_cli_weighted_options_only_apply_to_weighted(index):
    output = represent(
        index,
        "weighted",
        "patterns",
        "--case-scope",
        "trajectory",
        "--pattern-length",
        "2",
        "--pattern-length",
        "3",
        "length=3",
        "--json",
    )
    assert output.exit_code == 0, output.output
    rows = json.loads(output.stdout)["rows"]
    assert rows and all(len(r["activities"]) == 3 for r in rows) and "trajectory" in output.stderr
    assert "are for weighted" in represent(index, "workgraph", "overview", "--case-scope", "thread").output
    assert "are for weighted" in represent(index, "aeg", "loops", "--pattern-length", "3").output
    assert "is for aeg" in represent(index, "weighted", "patterns", "--abstraction", "phase").output
