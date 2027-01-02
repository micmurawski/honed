"""Curation without model calls: a scripted curator edits the clone and calls the real tools."""

import json
import subprocess
import urllib.request
from contextlib import contextmanager
from datetime import UTC, datetime

import pytest
from pydantic import BaseModel

from honed.curation import CurationError, Curator, ProceduralCurator
from honed.curation.procedural import apply_edit
from honed.reflection import Conversation, Reflector, Runtime
from honed.reflection import runtimes as runtime_module
from honed.reflection.runtimes import ToolEndpoint
from honed.resources import AgentConfig, CategoricalScale, Decay, Journal, NumericScale, Ref
from honed.resources.git import commit_journal
from honed.resources.journal import Used, load_journal_lines

from .test_reflection import GOOD, SCHEMA, Scripted, answer, usefulness


def call(url: str, name: str, **arguments) -> dict:
    body = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": name, "arguments": arguments}}
    request = urllib.request.Request(url, json.dumps(body).encode(), {
        "Content-Type": "application/json", "Accept": "application/json, text/event-stream"})
    with urllib.request.urlopen(request) as response:
        result = json.loads(response.read())["result"]
    return {"error": result["isError"], "text": result["content"][0]["text"]}


class ScriptedCurator(Runtime):
    """Runs ``script(workspace, tool)`` as the curator's turn and records what it was sent and told."""

    harness = "codex"

    def __init__(self, script, usage=None):
        super().__init__(model="scripted")
        self.script, self.sent, self.replies, self.edit, self.usage = script, [], [], None, usage

    @contextmanager
    def conversation(self, workspace, tool, *, fork=None, edit=False):
        runtime = self
        runtime.edit, runtime.tools = edit, tool.tools

        class Talk(Conversation):
            id = "curator-session-1"

            def send(self, message):
                runtime.sent.append(message)

                def tool_call(name, **arguments):
                    reply = call(tool.url, name, **arguments)
                    runtime.replies.append(reply)
                    return reply

                runtime.script(workspace, tool_call)
                if runtime.usage:
                    self.usage += runtime.usage
                return "done"

        yield Talk()


def head(root, ref="HEAD"):
    return subprocess.run(["git", "-C", str(root), "rev-parse", ref], check=True, capture_output=True,
                          text=True).stdout.strip()


def edit(workspace, old, new, path="skills/retry/SKILL.md"):
    file = workspace / path
    file.write_text(file.read_text().replace(old, new))


def test_a_curation_commits_each_change_on_its_own_branch_and_records_it(reviewed):
    workspace, reflection = reviewed

    def script(root, tool):
        edit(root, "max 3", "max 1, and never for permanent errors")
        assert tool("commit_change", message=f"Stop retrying permanent errors ({reflection.id}#0)")["error"] is False
        assert tool("finish", summary="Tightened the retry limit.")["error"] is False

    runtime = ScriptedCurator(script)
    curation = Curator(runtime=runtime).curate("Fix what the review found.", [reflection], workspace,
                                               scales=[usefulness])
    root = workspace.workspace
    assert runtime.edit is True and runtime.tools == ("commit_change", "finish")
    assert head(root, curation.branch) == curation.head and head(root) == curation.base  # Main branch untouched.
    (change,) = curation.commits
    assert change.changed == ("Modified skill:retry#Retry > Limits",) and "Stop retrying" in change.message
    (entry,) = curation.entries
    limits = {t.section: i for t, i in workspace.journal.ids().items()}["Retry > Limits"]
    assert entry.kind == "modified" and entry.reason.startswith("Stop retrying") and entry.touched == [limits]
    assert entry.extra["curation"] == curation.id and entry.extra["author"] == "curator (codex)"
    assert "never for permanent errors" in curation.candidate().skills["retry"].instructions
    on_branch = AgentConfig.from_workspace(root).journal  # The main branch's journal has no curation entries…
    assert not on_branch.changes()[-1].extra.get("curation")
    subprocess.run(["git", "-C", str(root), "checkout", "-q", curation.branch], check=True)
    assert AgentConfig.from_workspace(root).journal.changes()[-1] == entry  # …the candidate's does.


def test_the_prompt_lists_items_and_ratings_by_lineage_id(reviewed):
    workspace, reflection = reviewed
    seen = {}

    def script(root, tool):
        seen["skill"] = (root / "skills/retry/SKILL.md").read_text()
        tool("finish", summary="Nothing to change.")

    runtime = ScriptedCurator(script)
    Curator(runtime=runtime).curate("Fix it.", [reflection], workspace, scales=[usefulness])
    limits = {t.section: i for t, i in workspace.journal.ids().items()}["Retry > Limits"]
    prompt = runtime.sent[0]
    assert f"`{reflection.id}#/0` usefulness **harmful** (`skills/retry/SKILL.md#L17`): {limits} " \
           f"skill:retry#Retry > Limits" in prompt
    assert "| `skills/retry/SKILL.md#L17` | harmful | The limit looped. |" in prompt and "commit_change" in prompt
    assert "```json" not in prompt
    assert f"- Limits `skills/retry/SKILL.md#L15-L17` [{limits}] (harmful: 1, neutral: 0, helpful: 0)" in prompt
    assert f"## Limits <!-- {limits} -->" in seen["skill"]  # The files carry IDs only.


def test_a_new_section_gets_its_marker_so_a_later_rename_is_a_move(agent, tmp_path):
    candidate = agent.init_workspace(tmp_path / "ws").to_worktree(tmp_path / "c")
    folder = candidate.workspace
    skill = folder / "skills/retry/SKILL.md"
    replies = []

    def curate(change, message):
        def script(root, tool):
            change(root / "skills/retry/SKILL.md")
            replies.append(tool("commit_change", message=message)["text"])
            tool("finish", summary="Done.")
        return Curator(runtime=ScriptedCurator(script)).curate("Fix it.", [], AgentConfig.from_workspace(folder))

    curate(lambda file: file.write_text(file.read_text() + "\n## Backoff\n\nwait 2s\n"), "Add a backoff")
    added = {t.section: i for t, i in AgentConfig.from_workspace(folder).journal.ids().items()}
    backoff = added["Retry > Backoff"]
    assert f"## Backoff <!-- {backoff} -->" in skill.read_text()  # Committed with the section.
    assert f"Marked skill:retry#Retry > Backoff as {backoff}" in replies[0]
    assert "Committed" in replies[0] and "Added skill:retry#Retry > Backoff" in replies[0]

    curation = curate(lambda file: file.write_text(file.read_text().replace("## Backoff", "## Waiting")),
                      "Rename the backoff")
    (moved,) = curation.entries
    assert moved.kind == "moved" and moved.target.section == "Retry > Waiting"
    ids = {t.section: i for t, i in AgentConfig.from_workspace(folder).journal.ids().items()}
    assert ids["Retry > Waiting"] == backoff and "Retry > Backoff" not in ids  # One history, across the rename.
    assert "Marked" not in replies[1]


def test_frozen_files_are_restored_and_frozen_sections_refused(agent, tmp_path):
    frozen = agent.model_copy(update={"frozen": ["skill:retry", "context:AGENTS.md#Rules"]})
    workspace = frozen.init_workspace(tmp_path / "ws")
    replies = []

    def script(root, tool):
        edit(root, "max 3", "max 9")
        (root / "skills/retry/extra.md").write_text("# Extra\n")
        edit(root, "No emoji.", "No emoji, ever.", path="rules/style.md")
        replies.append(tool("commit_change", message="Tighten the style rule"))
        edit(root, "Be brief.", "Be verbose.", path="context/AGENTS.md")
        replies.append(tool("commit_change", message="Change the rules"))
        edit(root, "Be verbose.", "Be brief.", path="context/AGENTS.md")
        replies.append(tool("finish", summary="Done."))

    runtime = ScriptedCurator(script)
    curation = Curator(runtime=runtime).curate("Fix it.", [], workspace)
    committed, refused, finished = replies
    assert not committed["error"] and "skills/retry/SKILL.md" in committed["text"]
    assert "skills/retry/extra.md" in committed["text"] and "Modified rule:style.md" in committed["text"]
    assert refused["error"] and "context:AGENTS.md#Rules" in refused["text"] and not finished["error"]
    candidate = curation.candidate()
    assert "max 3" in candidate.skills["retry"].instructions and "extra.md" not in candidate.skills["retry"].files
    assert "`skill:retry`" in runtime.sent[0]


def verified(workspace, *splits):
    """``verifications.jsonl`` with one run per split; "test" is held out. Returns its text."""
    from honed.verification import Benchmark, record_verification, verification_record

    for split in splits:
        record_verification(workspace, verification_record(
            Benchmark(f"lab-{split}", []), workspace, None, harness="claude", model=None, sandbox="docker:img",
            isolated=True, runs=1, suite={"name": "lab", "split": split, "held_out": split == "test"}))
    return (workspace.workspace / "verifications.jsonl").read_text()


def test_a_curator_reads_no_held_out_result_and_the_branch_keeps_it(reviewed):
    workspace, reflection = reviewed
    text = verified(workspace, "dev", "test")
    seen = []

    def script(root, tool):
        file = root / "verifications.jsonl"
        seen.append(file.read_text())
        file.write_text("")  # Undone, like any edit to the readable view.
        edit(root, "max 3", "max 2")
        assert not tool("commit_change", message="Fewer retries")["error"]
        seen.append(file.read_text())
        tool("finish", summary="Done.")

    curation = Curator(runtime=ScriptedCurator(script)).curate("Fix it.", [reflection], workspace)
    assert seen[0] == seen[1] == text.splitlines(keepends=True)[0] and "lab-dev" in seen[0]
    assert show(workspace.workspace, curation.head, "verifications.jsonl") == text


def test_only_held_out_runs_are_left_out_of_the_verifications():
    from honed.verification import without_held_out

    held = json.dumps({"id": "ver_1", "benchmark": {"held_out": True}, "note": "a\u2028b"}, ensure_ascii=False)
    kept = ['{"id": "ver_2", "benchmark": {"held_out": false}}', '{"id": "ver_3"}', "not json", '{"benchmark": 1}',
            "[]"]
    assert without_held_out("\n".join([held, *kept, held]) + "\n") == "\n".join(kept) + "\n"
    assert without_held_out("") == ""


def refusal(number, **fields):
    from honed.resources.rejections import rejection

    change = {"target": "skill:retry#Retry > Limits", "kind": "modified", "reason": f"Idea {number}"}
    return rejection(**{"revision": f"1.0.0@rev_{number}", "base": "1.0.0", "reason": f"Verdict {number}",
                        "changes": [change], "at": datetime(2026, 1, 1 + number, tzinfo=UTC), **fields})


def test_a_curator_is_shown_the_newest_refusals_each_change_once():
    from honed.resources.rejections import load_rejections, rejections_outline

    records = [refusal(n) for n in range(25)]
    shown = rejections_outline(records)
    assert shown.count("REJECTED") == 20 and shown.index("Idea 24") < shown.index("Idea 5") and "Idea 4\n" not in shown
    again = refusal(26, revision="1.0.7@rev_3", score=(0.78, 0.8), reason="Verdict again")
    twice = rejections_outline([refusal(3), again])
    assert twice.count("REJECTED") == 1 and "(score 0.7800, the release's 0.8000: -0.0200): Verdict again" in twice
    assert rejections_outline([refusal(3)], current="2.0.0@rev_3") == ""  # In use now, so not refused.
    assert "…" in rejections_outline([refusal(1, reason="word " * 200)])
    text = json.dumps(records[0]) + "\nnot json\n[]\n" + json.dumps(records[0]) + "\n"
    assert load_rejections(text) == [records[0]]


def test_a_curator_cannot_change_the_refusals(reviewed):
    from honed.resources.rejections import read_rejections, record_rejections

    workspace, reflection = reviewed
    assert record_rejections(workspace.workspace, [refusal(1)]) and not record_rejections(
        workspace.workspace, [refusal(1)])

    def script(root, tool):
        (root / "rejections.jsonl").write_text("")
        edit(root, "max 3", "max 2")
        assert "rejections.jsonl may not be edited" in tool("commit_change", message="Fewer")["text"]
        tool("finish", summary="Done.")

    runtime = ScriptedCurator(script)
    curation = Curator(runtime=runtime).curate("Fix it.", [reflection], workspace)
    assert "Idea 1" in runtime.sent[0]
    assert "Idea 1" in show(workspace.workspace, curation.head, "rejections.jsonl")
    assert read_rejections(workspace.workspace) == [refusal(1)]


def test_without_refusals_the_prompt_does_not_mention_them(reviewed):
    workspace, reflection = reviewed
    runtime = ScriptedCurator(lambda root, tool: tool("finish", summary="Nothing."))
    Curator(runtime=runtime).curate("Fix it.", [reflection], workspace)
    assert "rejected before" not in runtime.sent[0]


def test_nothing_changed_is_recorded_as_kept(reviewed):
    workspace, reflection = reviewed
    curation = Curator(runtime=ScriptedCurator(lambda root, tool: tool("finish", summary="One loop is not enough."))
                       ).curate("Fix it.", [reflection], workspace)
    (kept,) = curation.entries
    assert not curation.changed and kept.kind == "kept" and kept.target.section == "Retry > Limits"
    assert kept.reason == "One loop is not enough." and kept.extra["curation"] == curation.id
    assert curation.head != curation.base  # The Kept entry is committed on the candidate branch.


def test_protected_files_unparseable_edits_and_unfinished_work_are_refused(reviewed):
    workspace, reflection = reviewed

    def script(root, tool):
        (root / "journal.jsonl").write_text("")
        reply = tool("commit_change", message="Wipe the history")
        assert reply["error"] and "journal.jsonl may not be edited" in reply["text"] and "no edits" in reply["text"]
        assert (root / "journal.jsonl").read_text()  # Restored.
        text = (root / "skills/retry/SKILL.md").read_text()
        examples = next(line for line in text.splitlines() if line.startswith("## Examples"))
        marker = text.split("## Limits ")[1].split("\n")[0]
        edit(root, examples, f"## Examples {marker}")
        reply = tool("commit_change", message="Copy a marker")
        assert reply["error"] and "appears on both" in reply["text"]
        edit(root, f"## Examples {marker}", f"{examples} {marker}")
        reply = tool("commit_change", message="Two markers")
        assert reply["error"] and "two markers on one line" in reply["text"]
        edit(root, f"{examples} {marker}", examples)
        edit(root, "max 3", "max 2")
        reply = tool("finish", summary="Done.")
        assert reply["error"] and "skills/retry/SKILL.md" in reply["text"]
        assert not tool("commit_change", message="Lower the limit")["error"]
        assert not tool("finish", summary="Lowered the limit.")["error"]

    curation = Curator(runtime=ScriptedCurator(script)).curate("Fix it.", [reflection], workspace)
    assert len(curation.commits) == 1


decaying = CategoricalScale("usefulness", ["harmful", "neutral", "helpful"], decay={"harmful": Decay(after=1)})


@pytest.fixture
def decayed(reviewed):
    """``reviewed`` released with its ``RATINGS.md``, then used once more: on ``decaying`` its rating is dropped."""
    workspace, reflection = reviewed
    root = workspace.release(include_scales=True).workspace
    (rating,) = workspace.journal.ratings()
    identifier = workspace.journal.ids()[rating.target]
    Journal.append(root / "journal.jsonl", [Used(session="codex:later", revision=None, uses={identifier: ["read"]},
                                                 ended_at=datetime(2100, 1, 1, tzinfo=UTC))])
    commit_journal(root, "Record uses")
    return AgentConfig.from_workspace(root), reflection, rating


def show(root, ref, path):
    return subprocess.run(["git", "-C", str(root), "show", f"{ref}:{path}"], check=True, capture_output=True,
                          text=True).stdout


def files(root):
    return {path.relative_to(root).as_posix(): path.read_text() for path in root.rglob("*")
            if path.is_file() and ".git" not in path.relative_to(root).parts}


def assert_history_is_whole(root, curation):
    """Every commit of the branch has each journal line of its base, and the base's ``RATINGS.md``."""
    base = set(show(root, curation.base, "journal.jsonl").splitlines())
    commits = subprocess.run(["git", "-C", str(root), "rev-list", f"{curation.base}..{curation.branch}"], check=True,
                             capture_output=True, text=True).stdout.split()
    assert commits
    for sha in commits:
        assert base <= set(show(root, sha, "journal.jsonl").splitlines())
        assert show(root, sha, "RATINGS.md") == show(root, curation.base, "RATINGS.md")


def test_a_curator_finds_a_dropped_rating_in_no_file_and_the_branch_keeps_it(decayed):
    workspace, reflection, rating = decayed
    seen = {}

    def script(root, tool):
        seen.update(files(root))
        edit(root, "max 3", "max 2")
        assert not tool("commit_change", message="Lower the limit")["error"]
        assert files(root)["journal.jsonl"] == seen["journal.jsonl"] and not (root / "RATINGS.md").exists()
        assert not tool("finish", summary="Lowered the limit.")["error"]

    curation = Curator(runtime=ScriptedCurator(script)).curate("Fix it.", [], workspace, scales=[decaying])
    text = "\n".join(seen.values())
    assert '"added"' in seen["journal.jsonl"] and "RATINGS.md" not in seen
    assert not [trace for trace in (rating.id, reflection.id, "harmful", "codex:later") if trace in text]

    root = workspace.workspace
    (change,) = curation.commits
    assert change.changed == ("Modified skill:retry#Retry > Limits",)
    assert_history_is_whole(root, curation)
    entries, reflections, uses = load_journal_lines(show(root, curation.branch, "journal.jsonl"))
    assert rating in entries and curation.entries[0] in entries
    assert [kept.id for kept in reflections] == [reflection.id] and uses == workspace.journal.uses


def test_edits_to_the_readable_view_are_undone_to_the_view(decayed):
    workspace, reflection, rating = decayed

    def script(root, tool):
        view = (root / "journal.jsonl").read_text()

        def spoil():
            (root / "journal.jsonl").write_text("")
            (root / "RATINGS.md").write_text("Mine.\n")

        def assert_viewed():
            assert (root / "journal.jsonl").read_text() == view and not (root / "RATINGS.md").exists()

        spoil()
        reply = tool("commit_change", message="Wipe the history")
        assert reply["error"] and "journal.jsonl, RATINGS.md may not be edited" in reply["text"]
        assert "no edits" in reply["text"]
        assert_viewed()
        (root / "journal.jsonl").unlink()
        edit(root, "max 3", "max 2")
        reply = tool("commit_change", message="Lower the limit")
        assert not reply["error"] and "journal.jsonl may not be edited" in reply["text"]
        assert_viewed()
        spoil()
        assert not tool("finish", summary="Lowered the limit.")["error"]
        assert_viewed()
        spoil()  # After finishing, nothing undoes it before the run is recorded.

    curation = Curator(runtime=ScriptedCurator(script)).curate("Fix it.", [], workspace, scales=[decaying])
    assert len(curation.commits) == 1
    assert_history_is_whole(workspace.workspace, curation)


def test_without_a_decaying_scale_only_use_lines_are_left_out(decayed):
    workspace, reflection, rating = decayed
    seen = {}

    def script(root, tool):
        seen.update(files(root))
        tool("finish", summary="Nothing to change.")

    curation = Curator(runtime=ScriptedCurator(script)).curate("Fix it.", [reflection], workspace, scales=usefulness)
    root = workspace.workspace
    entries, reflections, uses = load_journal_lines(seen["journal.jsonl"])
    assert rating in entries and [kept.id for kept in reflections] == [reflection.id] and uses == []
    assert seen["RATINGS.md"] == show(root, curation.base, "RATINGS.md")
    assert_history_is_whole(root, curation)


def test_without_decay_or_use_lines_the_clone_has_the_files_of_its_base(reviewed):
    workspace, reflection = reviewed
    released = workspace.release(include_scales=True)
    seen = {}

    def script(root, tool):
        seen.update(files(root))
        (root / "RATINGS.md").write_text("Mine.\n")
        assert not tool("commit_change", message="Note the ratings")["error"]
        tool("finish", summary="Noted.")

    curation = Curator(runtime=ScriptedCurator(script)).curate("Fix it.", [reflection], released, scales=[usefulness])
    assert seen == files(released.workspace)
    assert show(released.workspace, curation.branch, "RATINGS.md") == "Mine.\n"


def test_a_procedural_curator_whose_edit_is_refused_still_has_the_view(decayed):
    workspace, reflection, rating = decayed
    seen = []

    def procedure(context):
        seen.append(files(context.clone))
        assert apply_edit(context, {"path": "agent.json", "old": '"name"', "new": '"nom"', "reason": "Rename."})
        seen.append(files(context.clone))
        edit(context.clone, "max 3", "max 2")
        context.tools.commit_change("Lower the limit")
        return "Lowered the limit."

    curation = ProceduralCurator(procedure).curate("Fix it.", [reflection], workspace, scales=[decaying])
    assert seen[0] == seen[1] and rating.id not in seen[1]["journal.jsonl"] and "RATINGS.md" not in seen[1]
    assert_history_is_whole(workspace.workspace, curation)


class Judged(BaseModel):
    ref: Ref
    usefulness: usefulness.field()
    sure: NumericScale("sure", minimum=0, maximum=1).field() | None = None
    why: str


class Review(BaseModel):
    analysis: str
    ratings: list[Judged]


LIMITS, STYLE = "skills/retry/SKILL.md#L17", "rules/style.md#L3"


def judged(ref, usefulness, why, **fields):
    return {"ref": ref, "usefulness": usefulness, "why": why, **fields}


def review(workspace, output, schema=Review):
    reflection = Reflector(runtime=Scripted([output])).reflect("Review.", workspace, schema)
    workspace.add_reflection(reflection)
    return reflection


def use(workspace, *sections):
    """Record a later session that used ``sections``; returns the workspace as it is then."""
    ids = {target.section: identifier for target, identifier in workspace.journal.ids().items()}
    Journal.append(workspace.workspace / "journal.jsonl", [
        Used(session="codex:later", revision=None, uses={ids[section]: ["read"] for section in sections},
             ended_at=datetime(2100, 1, 1, tzinfo=UTC))])
    commit_journal(workspace.workspace, "Record uses")
    return AgentConfig.from_workspace(workspace.workspace)


def curate_unchanged(workspace, reflections, scale):
    """The prompt of a curator that changes nothing, and its curation."""
    runtime = ScriptedCurator(lambda root, tool: tool("finish", summary="Nothing to change."))
    curation = Curator(runtime=runtime).curate("Fix it.", reflections, workspace, scales=scale)
    return runtime.sent[0], curation


def reflections_in(prompt):
    return prompt.split("## Reflections\n")[1].split("## The configuration\n")[0]


def test_the_prompt_shows_a_reflection_without_its_dropped_ratings(agent, tmp_path):
    workspace = agent.init_workspace(tmp_path / "ws")
    mixed = review(workspace, {"analysis": "It retried forever.", "ratings": [
        judged(LIMITS, "harmful", "The limit looped."), judged(STYLE, "helpful", "Plain text.")]})
    gone = review(workspace, {"analysis": "It ran again.", "ratings": [judged(LIMITS, "harmful", "Still looping.")]})
    unrated = review(workspace, {"analysis": "Nothing to rate.", "ratings": []})
    workspace = use(workspace, "Retry > Limits")

    prompt, curation = curate_unchanged(workspace, [mixed, gone, unrated], [decaying])
    style = {target.section: i for target, i in workspace.journal.ids().items()}["Style"]
    shown = reflections_in(prompt)
    assert "It retried forever." in shown and "Nothing to rate." in shown
    assert f"- `{mixed.id}#/ratings/1` usefulness **helpful** (`{STYLE}`): {style} rule:style.md#Style" in shown
    assert f"| `{STYLE}` | helpful | — | Plain text. |" in shown
    for trace in ("harmful", LIMITS, "looped", "looping", f"{mixed.id}#/ratings/0", gone.id, "It ran again."):
        assert trace not in shown
    assert "harmful: 1" not in prompt and "dropped" not in prompt
    assert [entry.target.section for entry in curation.entries] == ["Style"]  # Kept: only what was shown.


def test_a_rating_dropped_on_some_of_its_sections_is_shown_with_the_others(agent, tmp_path):
    workspace = agent.init_workspace(tmp_path / "ws")
    both = review(workspace, {"analysis": "It retried forever.", "ratings": [
        judged("skills/retry/SKILL.md#L13-L17", "harmful", "Both misled it.")]})
    workspace = use(workspace, "Retry > Limits")
    prompt, curation = curate_unchanged(workspace, [both], decaying)
    examples = {target.section: i for target, i in workspace.journal.ids().items()}["Retry > Examples"]
    assert (f"- `{both.id}#/ratings/0` usefulness **harmful** (`skills/retry/SKILL.md#L13-L17`): "
            f"{examples} skill:retry#Retry > Examples\n") in prompt
    assert [entry.target.section for entry in curation.entries] == ["Retry > Examples"]


def test_an_object_with_another_rating_loses_only_the_dropped_value(agent, tmp_path):
    workspace = agent.init_workspace(tmp_path / "ws")
    reflection = review(workspace, {"analysis": "It retried forever.", "ratings": [
        judged(STYLE, "helpful", "Plain text."), judged(LIMITS, "harmful", "The limit looped.", sure=0.5)]})
    prompt, _ = curate_unchanged(use(workspace, "Retry > Limits"), [reflection], decaying)
    shown = reflections_in(prompt)
    assert "harmful" not in shown and "The limit looped." in shown
    assert f"- `{reflection.id}#/ratings/1` sure **0.5** (`{LIMITS}`)" in shown


class Outer(BaseModel):
    ref: Ref
    usefulness: usefulness.field()
    analysis: str
    main: Judged
    others: list[Judged]


@pytest.mark.parametrize("used", ["Style", "Retry > Limits"])
def test_a_dropped_rating_leaves_the_ratings_inside_and_around_its_object(agent, tmp_path, used):
    workspace = agent.init_workspace(tmp_path / "ws")
    limits, style = judged(LIMITS, "harmful", "The limit looped."), judged(STYLE, "harmful", "Too plain.")
    reflection = review(workspace, {"ref": STYLE, "usefulness": "harmful", "analysis": "It retried forever.",
                                    "main": limits, "others": [style, limits]}, Outer)
    contexts, journals = [], []

    def procedure(context):
        contexts.append(context)
        journals.append((context.clone / "journal.jsonl").read_text())
        return "Nothing to change."

    workspace = use(workspace, used)
    curation = ProceduralCurator(procedure).curate("Fix it.", [reflection], workspace, scales=[decaying])
    (given,), items = contexts[0].reflections, contexts[0].items
    limits, style = {**limits, "sure": None}, {**style, "sure": None}
    in_clone = {entry.item_id.partition("#")[2]: entry.metadata
                for entry in load_journal_lines(journals[0])[0] if entry.kind == "rated"}
    if used == "Style":
        assert in_clone == {"/main": {"why": limits["why"]}, "/others/1": {"why": limits["why"]}}
    else:  # The rating around them no longer holds the dropped ones.
        assert in_clone == {"": {"analysis": "It retried forever.", "others": [style]},
                            "/others/0": {"why": style["why"]}}
        assert limits["why"] not in journals[0]
    base = show(workspace.workspace, curation.base, "journal.jsonl").splitlines()
    assert set(base) <= set(show(workspace.workspace, curation.branch, "journal.jsonl").splitlines())
    if used == "Style":
        assert given.output == {"analysis": "It retried forever.", "main": limits, "others": [limits]}
        assert [entry.item.path for entry in items] == ["/main", "/others/1"]
    else:
        assert given.output == {"ref": STYLE, "usefulness": "harmful", "analysis": "It retried forever.",
                                "others": [style]}
        assert [entry.item.path for entry in items] == ["/others/0", ""]
        assert items[1].item.metadata == {"analysis": "It retried forever.", "others": [style]}
    assert [entry.item for entry in items] == list(given) and all(entry.reflection is given for entry in items)
    assert reflection.output["main"] == limits  # The caller's reflection is as it was.


def test_a_reduced_weight_is_counted_in_the_ratings_list_without_a_note(reviewed):
    workspace, reflection = reviewed
    before, _ = curate_unchanged(workspace, [reflection], usefulness)
    halved = CategoricalScale("usefulness", ["harmful", "neutral", "helpful"], decay={"harmful": Decay(half_life=1)})
    prompt, curation = curate_unchanged(use(workspace, "Retry > Limits"), [reflection], halved)
    assert "(harmful: 0.5, neutral: 0, helpful: 0)" in prompt
    assert reflections_in(prompt) == reflections_in(before)
    assert [entry.target.section for entry in curation.entries] == ["Retry > Limits"]


def test_without_a_decaying_scale_uses_change_nothing_in_the_prompt(reviewed):
    workspace, reflection = reviewed
    prompts = []

    def procedure(context):
        prompts.append(context.message().replace(str(context.clone), "CLONE"))
        assert context.reflections[0] is reflection
        return "Nothing to change."

    for current in (workspace, use(workspace, "Retry > Limits")):
        ProceduralCurator(procedure).curate("Fix it.", [reflection], current, scales=[usefulness])
    assert prompts[0] == prompts[1] and "**harmful**" in prompts[0]


def test_a_curator_that_never_finishes_fails(reviewed):
    workspace, reflection = reviewed
    with pytest.raises(CurationError, match="without calling finish") as error:
        Curator(runtime=ScriptedCurator(lambda root, tool: None)).curate("Fix it.", [reflection], workspace)
    assert error.value.code == "no_finish"


def test_reflections_must_be_in_the_journal_first(agent, tmp_path):
    workspace = agent.init_workspace(tmp_path / "ws")
    reflection = Reflector(runtime=Scripted(answer(GOOD))).reflect("Review.", workspace, SCHEMA)
    with pytest.raises(ValueError, match="add_reflection first"):
        Curator(runtime=ScriptedCurator(lambda root, tool: None)).curate("Fix it.", [reflection], workspace)


def test_cli_runtimes_can_edit_when_asked(monkeypatch, tmp_path):
    calls = []
    outputs = [json.dumps({"subtype": "success", "is_error": False, "result": "ok", "session_id": "s"}),
               json.dumps({"type": "message_end", "message": {"role": "assistant", "content": []}})]
    monkeypatch.setattr(runtime_module, "_run", lambda command, **kw: calls.append(command) or outputs.pop(0))
    tools = ToolEndpoint("http://127.0.0.1:1/x/mcp", ("commit_change", "finish"))
    with runtime_module.ClaudeRuntime().conversation(tmp_path, tools, edit=True) as talk:
        talk.send("curate")
    with runtime_module.PiRuntime().conversation(tmp_path, tools, edit=True) as talk:
        talk.send("curate")
    claude, pi = calls
    assert claude[claude.index("--tools") + 1] == "Read,Grep,Glob,Edit,Write"
    assert claude[claude.index("--allowedTools") + 1] == (
        "Read,Grep,Glob,mcp__honed__commit_change,mcp__honed__finish,Edit,Write")
    assert pi[pi.index("--tools") + 1] == (
        "read,grep,find,ls,edit,write,mcp__honed__commit_change,mcp__honed__finish")


def test_a_runtime_started_inside_a_harness_session_is_not_nested(monkeypatch, tmp_path):
    seen = {}

    def run(command, **kwargs):
        seen.update(kwargs)
        return subprocess.CompletedProcess(command, 0, stdout="ok", stderr="")

    monkeypatch.setenv("CLAUDECODE", "1")
    monkeypatch.setenv("KEEP_ME", "yes")
    monkeypatch.setattr(runtime_module.shutil, "which", lambda name: f"/bin/{name}")
    monkeypatch.setattr(runtime_module.subprocess, "run", run)
    assert runtime_module._run(["claude", "-p"], cwd=tmp_path, timeout=5) == "ok"
    assert "CLAUDECODE" not in seen["env"] and seen["env"]["KEEP_ME"] == "yes"
