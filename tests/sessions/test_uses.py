"""Which targets a session used, and by which signal."""

from pathlib import Path

import pytest

from honed.resources import AgentConfig, ResourceTarget, Skill
from honed.sessions import Activity, Call, Event, Sessions, SkillDetector, Use, UseFinder
from honed.sessions.uses import installed_target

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
                    resolve=lambda path, cwd: installed_target(path, cwd, project=Path(PROJECT), harness="claude",
                                                               agent=agent))


def skill_call(name="graphify"):
    return event(0, kind="tool_call", tool_name="Skill", arguments={"skill": name}, cwd=PROJECT, call_id="c0")


def read_call(path, cwd=PROJECT, **arguments):
    return event(0, kind="tool_call", tool_name="Read", arguments={"file_path": path, **arguments}, cwd=cwd,
                 call_id="c0")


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


@pytest.mark.parametrize(("path", "cwd"), [
    (".claude/skills/graphify/SKILL.md", PROJECT),
    ("../.claude/skills/graphify/SKILL.md", f"{PROJECT}/src"),
    (f"{PROJECT}/.claude/skills/graphify/SKILL.md", "/Users/alice/elsewhere"),
    (f"{PROJECT}/.claude/skills/graphify/SKILL.md", None),
])
def test_a_relative_and_an_absolute_path_to_a_skill_read_the_file_and_its_sections(config, path, cwd):
    assert UseFinder().find(activity(config, read_call(path, cwd))) == {
        target: {"read"} for target in [SKILL, *SECTIONS]}


def test_reading_a_skills_other_file_or_a_context_document_uses_only_that_file(config):
    config.context = {name: {"content": "# Rules\n\nBe kind.\n"} for name in ("CLAUDE.md", "AGENTS.md")}
    for path, target, section in [
        (".claude/skills/graphify/references/query.md",
         ResourceTarget(kind="skill_file", name="graphify/references/query.md"), "Query"),
        ("CLAUDE.md", ResourceTarget(kind="context", name="CLAUDE.md"), "Rules"),
    ]:
        assert UseFinder().find(activity(config, read_call(path))) == {
            target: {"read"}, target.model_copy(update={"section": section}): {"read"}}


@pytest.mark.parametrize(("path", "cwd"), [
    ("/Users/alice/other/.claude/skills/graphify/SKILL.md", PROJECT),
    (".claude/skills/graphify/SKILL.md", "/Users/alice/other"),
    (f"{PROJECT}-copy/.claude/skills/graphify/SKILL.md", PROJECT),
    ("/Users/alice/.claude/skills/graphify/SKILL.md", PROJECT),
    ("vendor/.claude/skills/graphify/SKILL.md", PROJECT),
    ("graphify/SKILL.md", PROJECT),
    (".codex/skills/graphify/SKILL.md", PROJECT),
    (".claude/skills/graphify/SKILL.md", None),
    (".claude/skills/graphify/missing.md", PROJECT),
    (".claude/skills/graphify", PROJECT),
    ("AGENTS.md", PROJECT),
    ("CLAUDE.md", PROJECT),
    ("src/CLAUDE.md", PROJECT),
])
def test_a_path_that_is_not_the_harness_s_configuration_in_the_project_gives_nothing(config, path, cwd):
    config.context = {"AGENTS.md": {"content": "# Rules\n"}}
    assert UseFinder().find(activity(config, read_call(path, cwd))) == {}


@pytest.mark.parametrize("path", [
    "$DIR/SKILL.md", "~/SKILL.md", "$(pwd)/SKILL.md", "`pwd`/SKILL.md", "*/SKILL.md", "graphif?/SKILL.md",
    "[g]raphify/SKILL.md",
    # normalizing alone would make these the skill's file
    "$DIR/../graphify/SKILL.md", "~/../graphify/SKILL.md", "$(pwd)/../graphify/SKILL.md", "`pwd`/../graphify/SKILL.md",
    "*/../graphify/SKILL.md", "graphif?/../graphify/SKILL.md", "[g]raphify/../graphify/SKILL.md",
])
def test_a_path_that_is_not_literal_is_missed(config, path):
    assert UseFinder().find(activity(config, read_call(path, f"{PROJECT}/.claude/skills"))) == {}


def test_a_project_folder_may_have_special_characters_in_its_name(config):
    for folder in ("/Users/alice/com~apple~CloudDocs/app", "/Users/alice/app[1]"):
        for path in (".claude/skills/graphify/SKILL.md", f"{folder}/.claude/skills/graphify/SKILL.md"):
            assert installed_target(path, folder, project=Path(folder), harness="claude", agent=config) == SKILL


@pytest.mark.parametrize("lines", [{"offset": 1}, {"offset": 0}, {"limit": 20}, {"offset": 5, "limit": 20}])
def test_a_read_of_some_lines_gives_nothing_yet(config, lines):
    assert UseFinder().find(activity(config, read_call(".claude/skills/graphify/SKILL.md", **lines))) == {}


def test_only_a_read_recorded_as_failed_gives_nothing(config):
    read = read_call(".claude/skills/graphify/SKILL.md")
    for status, used in [("failure", False), ("error", False), (None, True), ("success", True)]:
        result = event(1, kind="tool_result", role="tool", call_id="c0", status=status, text="output")
        assert bool(UseFinder().find(activity(config, read, result))) is used


def test_a_read_with_an_unknown_version_gives_nothing():
    assert UseFinder().find(activity(None, read_call(".claude/skills/graphify/SKILL.md"))) == {}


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
        line("assistant", [
            {"type": "tool_use", "id": "t2", "name": "Read",
             "input": {"file_path": f"{PROJECT}/.claude/skills/other/SKILL.md"}},
            {"type": "tool_use", "id": "t3", "name": "Read",
             "input": {"file_path": f"{PROJECT}/.claude/skills/graphify/SKILL.md"}},
        ]),
        line("user", [
            {"type": "tool_result", "tool_use_id": "t2", "content": "1\t---"},
            {"type": "tool_result", "tool_use_id": "t3", "content": "Permission denied", "is_error": True},
        ]),
    ])
    with Sessions(tmp_path / "index.sqlite") as sessions:
        sessions.add(tmp_path / "claude")
        events = [Event.model_validate(item.model_dump()) for item in sessions.get("s1").events]
    other = ResourceTarget(kind="skill", name="other")
    assert UseFinder().find(activity(config, *events)) == {
        **{target: {"skill"} for target in [SKILL, *SECTIONS]},
        **{target: {"skill", "read"} for target in [other, other.model_copy(update={"section": "Usage"})]}}
