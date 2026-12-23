"""Which targets a session used, and by which signal."""

from pathlib import Path

import pytest

from honed.resources import AgentConfig, ResourceTarget, Skill
from honed.sessions import Activity, Call, Event, Sessions, SkillDetector, Use, UseFinder

from .conftest import event
from .test_sessions import write_jsonl

PROJECT = "/Users/alice/project"
SKILL = ResourceTarget(kind="skill", name="graphify")
SECTIONS = [SKILL.model_copy(update={"section": section}) for section in ("Usage", "Usage > Examples", "Limits")]


@pytest.fixture
def config():
    instructions = "Query first.\n\n# Usage\n\nAsk.\n\n## Examples\n\nOne.\n\n# Limits\n\nNone.\n"
    return AgentConfig(name="test", skills=[
        Skill(name="graphify", instructions=instructions, files={"references/query.md": "# Query\n\nHelp.\n"}),
        Skill(name="other", instructions="# Usage\n\nOther skill.\n"),
    ])


def activity(agent, *events, ids=None):
    results = {item.call_id: item for item in events if item.kind == "tool_result"}
    calls = tuple(Call(item, results.get(item.call_id), item.cwd) for item in events if item.kind == "tool_call")
    return Activity(events=events, calls=calls, harness="claude", project=Path(PROJECT), agent=agent, ids=ids or {},
                    resolve=lambda path, cwd: None)


def skill_call(name="graphify"):
    return event(0, kind="tool_call", tool_name="Skill", arguments={"skill": name}, cwd=PROJECT, call_id="c0")


def typed(name):
    """A typed command, as Claude Code records it."""
    return event(0, role="user", text=f"<command-message>{name}</command-message>\n"
                                      f"<command-name>/{name}</command-name>\n"
                                      "<command-args>how does it work</command-args>")


def test_the_skill_tool_uses_the_skill_and_its_sections_but_not_its_files(config):
    result = event(1, kind="tool_result", role="tool", call_id="c0", text="Launching skill: graphify")
    assert UseFinder().find(activity(config, skill_call(), result)) == {
        target: {"skill"} for target in [SKILL, *SECTIONS]}


def test_a_typed_command_uses_the_skill_and_its_sections(config):
    assert UseFinder().find(activity(config, typed("graphify"))) == {
        target: {"skill"} for target in [SKILL, *SECTIONS]}


def test_a_name_that_is_not_a_skill_a_quoted_command_and_an_unknown_version_give_nothing(config):
    quoted = event(0, role="user", text="What does <command-name>/graphify</command-name> mean?")
    for item in (typed("clear"), typed("vendor:graphify"), skill_call("missing"), quoted):
        assert UseFinder().find(activity(config, item)) == {}
    assert UseFinder().find(activity(None, typed("graphify"), skill_call())) == {}


def test_a_skill_tool_call_recorded_as_failed_gives_nothing(config):
    result = event(1, kind="tool_result", role="tool", call_id="c0", status="failure", text="Permission denied")
    assert UseFinder().find(activity(config, skill_call(), result)) == {}


def test_reading_a_skill_file_is_not_the_skill_signal(config):
    read = event(0, kind="tool_call", tool_name="Read", arguments={"file_path": ".claude/skills/graphify/SKILL.md"},
                 cwd=PROJECT, call_id="c0")
    assert UseFinder().find(activity(config, read)) == {}


def test_uses_are_keyed_by_lineage_id_where_the_target_has_one(config):
    found = UseFinder().find(activity(config, skill_call(), ids={SKILL: "res_a", SECTIONS[0]: "res_b"}))
    assert found == {"res_a": {"skill"}, "res_b": {"skill"}, SECTIONS[1]: {"skill"}, SECTIONS[2]: {"skill"}}


class Fixed:
    """A custom detector that always sees the same uses."""

    def __init__(self, name, *uses):
        self.name, self.uses = name, uses

    def find(self, activity):
        return self.uses


def test_custom_detectors_give_their_own_signal_and_replace_the_built_in_ones(config):
    session = activity(config, skill_call())
    custom = Fixed("mentioned", Use(SECTIONS[0]))
    assert UseFinder(detectors=[custom]).find(session) == {target: {"mentioned"} for target in SECTIONS[:2]}
    assert UseFinder(detectors=[]).find(session) == {}
    assert UseFinder(detectors=[SkillDetector(), custom]).find(session) == {
        SKILL: {"skill"}, SECTIONS[0]: {"skill", "mentioned"}, SECTIONS[1]: {"skill", "mentioned"},
        SECTIONS[2]: {"skill"}}


def test_a_use_of_lines_is_an_error_for_now(config):
    with pytest.raises(ValueError, match="lines"):
        UseFinder(detectors=[Fixed("ranged", Use(SKILL, lines=(1, 2)))]).find(activity(config, skill_call()))


@pytest.mark.parametrize(("names", "problem"), [(["a", "b", "a"], "'a'"), ([""], "blank"), ([" "], "blank")])
def test_detector_names_are_distinct_and_not_blank(names, problem):
    with pytest.raises(ValueError, match=problem):
        UseFinder(detectors=[Fixed(name) for name in names])


def test_a_claude_transcript_read_through_the_index(config, tmp_path):
    def line(role, content):
        return {"type": role, "sessionId": "s1", "cwd": PROJECT, "message": {"role": role, "content": content}}

    write_jsonl(tmp_path / "claude" / "project" / "s1.jsonl", [
        line("user", "<command-message>graphify</command-message>\n<command-name>/graphify</command-name>"),
        line("assistant", [{"type": "tool_use", "id": "t1", "name": "Skill", "input": {"skill": "other"}}]),
        line("user", [{"type": "tool_result", "tool_use_id": "t1", "content": "Launching skill: other"}]),
    ])
    with Sessions(tmp_path / "index.sqlite") as sessions:
        sessions.add(tmp_path / "claude")
        events = [Event.model_validate(item.model_dump()) for item in sessions.get("s1").events]
    other = ResourceTarget(kind="skill", name="other")
    assert UseFinder().find(activity(config, *events)) == {
        target: {"skill"} for target in [SKILL, *SECTIONS, other, other.model_copy(update={"section": "Usage"})]}
