import json
from datetime import UTC, datetime

import pytest
from pydantic import BaseModel, Field

from honed.resources import (
    CategoricalScale,
    Decay,
    Journal,
    LabelScale,
    ReflectionSchema,
    ResourceTarget,
    count_all,
    detect_changes,
    including_subsections,
    since_last_modification,
)
from honed.resources.journal import Decayed, Reflected, Used, load_journal, load_journal_lines, load_journal_records

usefulness = CategoricalScale("usefulness", ["harmful", "neutral", "helpful"], ordered=True)
EXAMPLES = ResourceTarget(kind="skill", name="retry", section="Retry > Examples")
LIMITS = ResourceTarget(kind="skill", name="retry", section="Retry > Limits")


def rate(agent, extra, *items, scale=usefulness, metadata=None):
    result = ReflectionSchema(scale, metadata).record(list(items), agent, **extra)
    agent.journal.record(*result.entries)
    return result


class Insight(BaseModel):
    insight: str
    root_cause_analysis: str = ""


def test_reflection_items_become_rated_entries(agent, human):
    result = rate(
        agent,
        human,
        {
            "ref": "skills/retry/SKILL.md#L13-L17",
            "rating": "harmful",
            "insight": "loops",
            "root_cause_analysis": "no backoff",
        },
        metadata=Insight,
    )
    assert [entry.target for entry in result.entries] == [EXAMPLES, LIMITS]
    first, second = result.entries
    assert first.item_id == second.item_id
    assert first.ref == "skills/retry/SKILL.md#L13-L17"
    assert first.revision == agent.revision and first.extra == human
    assert first.metadata == {"insight": "loops", "root_cause_analysis": "no backoff"}


def test_invalid_items_are_rejected_not_recorded(agent, human):
    result = rate(
        agent,
        human,
        {"ref": "skills/retry/SKILL.md#L13", "rating": "great", "insight": "x"},
        {"ref": "skills/retry/SKILL.md#L99", "rating": "helpful", "insight": "x"},
        {"ref": "skills/retry/SKILL.md#L13", "rating": "helpful"},
        {"ref": "skills/retry/SKILL.md#L13", "rating": "helpful", "insight": "ok"},
        metadata=Insight,
    )
    assert [rejection.index for rejection in result.rejected] == [0, 1, 2]
    assert len(result.entries) == len(agent.journal) == 1


def test_metadata_is_free_form_without_a_model(agent, human):
    result = rate(agent, human, {"ref": "skills/retry/SKILL.md#L13", "rating": "helpful", "anything": [1, 2]})
    assert result.entries[0].metadata == {"anything": [1, 2]}


def test_json_schema_combines_core_and_metadata():
    schema = ReflectionSchema(usefulness, Insight).json_schema()
    item = schema["items"]
    assert item["required"] == ["ref", "rating", "insight"]
    assert item["properties"]["rating"]["enum"] == ["harmful", "neutral", "helpful"]
    assert item["additionalProperties"] is False
    with pytest.raises(ValueError):
        ReflectionSchema(usefulness, type("Clash", (BaseModel,), {"__annotations__": {"ref": str}}))


def test_summaries_per_scale(agent, human):
    rate(
        agent,
        human,
        {"ref": "skills/retry/SKILL.md#L13", "rating": "helpful"},
        {"ref": "skills/retry/SKILL.md#L13-L17", "rating": "harmful"},
    )
    rate(agent, human, {"ref": "skills/retry/SKILL.md#L13", "rating": "Outdated"}, scale=LabelScale("tags"))
    summaries = agent.journal.summaries(usefulness)
    assert summaries[EXAMPLES].counts == {"harmful": 1, "neutral": 0, "helpful": 1}
    assert summaries[LIMITS].counts == {"harmful": 1, "neutral": 0, "helpful": 0}
    assert agent.journal.summaries(LabelScale("tags"))[EXAMPLES].counts == {"outdated": 1}


def test_initial_import_adds_every_target(agent, human):
    entries = detect_changes(None, agent, **human)
    assert {entry.kind for entry in entries} == {"added"}
    assert {entry.target for entry in entries} == set(agent.files().targets)


def test_modified_section_only(agent, human):
    edited = agent.model_copy(deep=True)
    edited.skills["retry"].instructions = edited.skills["retry"].instructions.replace("max 3", "max 5")
    entries = detect_changes(agent, edited, **human, commit="abc123")
    assert [(entry.kind, entry.target) for entry in entries] == [("modified", LIMITS)]
    assert entries[0].commit == "abc123" and entries[0].revision == edited.revision


def test_renamed_section_is_moved_and_keeps_its_ratings(agent, human):
    rate(agent, human, {"ref": "skills/retry/SKILL.md#L17", "rating": "helpful"})
    edited = agent.model_copy(deep=True)
    edited.skills["retry"].instructions = edited.skills["retry"].instructions.replace("## Limits", "## Bounds")
    entries = detect_changes(agent, edited, **human)
    bounds = LIMITS.model_copy(update={"section": "Retry > Bounds"})
    assert [(entry.kind, entry.target) for entry in entries] == [("moved", bounds)]
    agent.journal.record(*entries)
    assert agent.journal.summaries(usefulness)[bounds].counts["helpful"] == 1
    assert [entry.kind for entry in agent.journal.history(bounds)] == ["rated", "moved"]


def test_renamed_skill_moves_its_sections_and_files(agent, human):
    edited = agent.model_copy(deep=True)
    skill = edited.skills.pop("retry")
    edited.skills = {**edited.skills, "backoff": skill.model_copy(update={"name": "backoff"})}
    entries = detect_changes(agent, edited, **human)
    assert {entry.kind for entry in entries} == {"moved"}
    assert {(entry.previous.name, entry.target.name) for entry in entries} == {
        ("retry", "backoff"),
        ("retry/notes.md", "backoff/notes.md"),
        ("retry/run.sh", "backoff/run.sh"),
    }


def test_ambiguous_move_is_removed_plus_added(agent, human):
    edited = agent.model_copy(deep=True)
    edited.skills["retry"].instructions = edited.skills["retry"].instructions.replace(
        "## Limits\n\nmax 3", "## Bounds\n\nmax 4"
    )
    kinds = sorted(entry.kind for entry in detect_changes(agent, edited, **human))
    assert kinds == ["added", "removed"]


def test_removed_targets_have_no_summary(agent, human):
    rate(agent, human, {"ref": "skills/retry/SKILL.md#L17", "rating": "helpful"})
    edited = agent.model_copy(deep=True)
    edited.skills["retry"].instructions = "# Retry\n\nUse retries.\n"
    agent.journal.record(*detect_changes(agent, edited, **human))
    assert LIMITS not in agent.journal.summaries(usefulness)


def test_policy_can_drop_ratings_given_before_an_edit(agent, human):
    rate(agent, human, {"ref": "skills/retry/SKILL.md#L17", "rating": "harmful"})
    edited = agent.model_copy(deep=True)
    edited.skills["retry"].instructions = edited.skills["retry"].instructions.replace("max 3", "max 5")
    edited.journal.record(*detect_changes(agent, edited, **human))
    rate(edited, human, {"ref": "skills/retry/SKILL.md#L17", "rating": "helpful"})
    assert edited.journal.summaries(usefulness)[LIMITS].counts == {"harmful": 1, "neutral": 0, "helpful": 1}
    recent = edited.journal.summaries(usefulness, since_last_modification)[LIMITS]
    assert recent.counts == {"harmful": 0, "neutral": 0, "helpful": 1}


def test_journal_is_append_only(agent, human):
    result = rate(agent, human, {"ref": "skills/retry/SKILL.md#L17", "rating": "helpful"})
    with pytest.raises(ValueError, match="duplicate"):
        agent.journal.record(*result.entries)


def test_extra_must_be_json(agent):
    with pytest.raises(ValueError, match="JSON"):
        detect_changes(None, agent, when=object())


def test_json_schema_exposes_every_description():
    class Described(BaseModel):
        """One judgment."""

        insight: str = Field(description="What to change.")

    scale = CategoricalScale("usefulness", {"harmful": "made it worse", "helpful": "made it better"})
    item = ReflectionSchema(scale, Described).json_schema()["items"]
    assert item["description"] == "One judgment."
    assert item["properties"]["insight"]["description"] == "What to change."
    assert item["properties"]["rating"]["description"] == (
        "Rating on the 'usefulness' scale.\n- harmful: made it worse\n- helpful: made it better")


# --- recorded uses ------------------------------------------------------------------------------------------------


def used(day=1, session="claude:a", **uses):
    return Used(session=session, revision="1.0.0@rev_1", ended_at=datetime(2026, 1, day, tzinfo=UTC),
                uses=uses or {"skill:retry": ["skill", "read"]})


def test_a_use_line_has_exactly_its_fields_and_is_recorded_once(tmp_path):
    path = tmp_path / "journal.jsonl"
    line = used()
    Journal.append(path, [line])
    assert json.loads(path.read_text()) == {
        "kind": "used",
        "session": "claude:a",
        "revision": "1.0.0@rev_1",
        "ended_at": "2026-01-01T00:00:00Z",
        "uses": {"skill:retry": ["read", "skill"]},
    }
    before = path.read_bytes()
    journal = Journal.load(path)
    assert journal.uses == [line]
    other_detectors = used(retry=["run"])  # The session and its end are recorded, whatever is found now.
    new = journal.record_uses(line, other_detectors)
    assert new == ()
    Journal.append(path, new)
    journal.dump(path)
    assert path.read_bytes() == before
    fresh = Journal()
    assert fresh.record_uses(line, line) == (line,) and fresh.uses == [line]


def test_a_resumed_session_has_one_current_line_the_latest(tmp_path):
    path = tmp_path / "journal.jsonl"
    first, later, other = used(day=1), used(day=3, retry=["read"]), used(day=2, session="claude:b")
    journal = Journal()
    assert journal.record_uses(later, first, other) == (later, first, other)
    assert journal.current_uses() == {"claude:a": later, "claude:b": other}
    Journal.append(path, [later, first, other])
    assert Journal.load(path).current_uses() == {"claude:a": later, "claude:b": other}


def test_two_lines_for_one_end_give_the_same_current_line_in_every_order(tmp_path):
    one, two = used(retry=["read"]), used(retry=["skill"])  # As after merging two clones.
    current = []
    for name, lines in (("a", [one, two]), ("b", [two, one])):
        Journal.append(tmp_path / name, lines)
        journal = Journal.load(tmp_path / name)
        assert len(journal.uses) == 2
        current.append(journal.current_uses())
    assert current[0] == current[1] and len(current[0]) == 1
    # The order of a journal built by hand does not matter either.
    assert Journal(uses=[one, two]).current_uses() == Journal(uses=[two, one]).current_uses() == current[0]


def test_the_other_loaders_leave_use_lines_out(agent, tmp_path):
    entries = detect_changes(None, agent)
    path = tmp_path / "journal.jsonl"
    Journal.append(path, [used(), *entries])
    text = path.read_text()
    assert load_journal(text) == list(entries)
    assert load_journal_records(text) == (list(entries), [])
    assert load_journal_lines(text) == (list(entries), [], [used()])


# --- decayed ratings ----------------------------------------------------------------------------------------------


decaying = CategoricalScale("usefulness", ["harmful", "neutral", "helpful"], ordered=True,
                            decay={"harmful": Decay(after=3)})


def judge(agent, session, *lines, day=20):
    """A reflection made on ``day`` rates each of the retry skill's ``lines`` harmful, for what ``session`` did."""
    at = datetime(2026, 1, day, tzinfo=UTC)
    identifier = f"reflection-{session}"
    agent.journal.record_reflection(
        Reflected(id=identifier, revision=agent.revision, at=at, evidence={"session": session}))
    items = [{"ref": f"skills/retry/SKILL.md#L{line}", "rating": "harmful"} for line in lines]
    return rate(agent, {"at": at, "reflection": identifier}, *items).entries


def test_a_rating_is_dropped_after_enough_uses_of_its_section(agent):
    journal = agent.journal
    journal.record_uses(used(1, "e1", **{LIMITS.id: ["read"]}))
    (rated,) = judge(agent, "e1", 17, day=1)
    journal.record_uses(*(used(day, f"e{day}", **{EXAMPLES.id: ["read"]}) for day in (2, 3, 4)))
    assert journal.decayed(decaying) == {rated.id: Decayed(uses=0, weight=1.0)}
    journal.record_uses(*(used(day, f"e{day}", **{LIMITS.id: ["read"]}) for day in (5, 6)))
    assert journal.decayed(decaying) == {rated.id: Decayed(uses=2, weight=1.0)}
    assert journal.summaries(decaying)[LIMITS].counts == {"harmful": 1, "neutral": 0, "helpful": 0}
    assert journal.dropped([decaying]) == set()
    journal.record_uses(used(7, "e7", **{LIMITS.id: ["read"]}))
    assert journal.decayed(decaying) == {rated.id: Decayed(uses=3, weight=0.0)}
    assert journal.summaries(decaying) == {}
    assert journal.dropped([usefulness, decaying]) == {rated.id}
    assert journal.ratings() == [rated]  # The journal keeps it, and a scale without rules still counts it.
    assert journal.summaries(usefulness)[LIMITS].counts["harmful"] == 1


def test_the_readable_journal_lacks_dropped_ratings_their_reflections_and_all_uses(agent):
    journal = agent.journal
    dropped, live = judge(agent, "a", 13, 17)
    (other,) = judge(agent, "b", 17)
    journal.record_uses(*(used(day, f"e{day}", **{EXAMPLES.id: ["read"]}) for day in (21, 22, 23)))
    complete = journal.model_copy(deep=True)

    readable = journal.readable([decaying])
    assert {rating.id for rating in readable.ratings()} == {live.id, other.id}  # A live one outlives its reflection.
    assert [reflection.id for reflection in readable.reflections] == ["reflection-b"]
    assert readable.uses == [] and readable.changes() == journal.changes()

    undecayed = journal.readable()
    assert {rating.id for rating in undecayed.ratings()} == {dropped.id, live.id, other.id}
    assert undecayed.reflections == journal.reflections and undecayed.uses == []
    assert journal == complete


def test_uses_count_from_the_judged_sessions_end_not_from_the_reflection(agent):
    journal = agent.journal
    journal.record_uses(*(used(day, name, **{LIMITS.id: ["read"]}) for day, name in enumerate("abcd", start=1)))
    (rated,) = judge(agent, "a", 17, day=10)
    assert journal.decayed(decaying) == {rated.id: Decayed(uses=3, weight=0.0)}
    journal.record_uses(used(3, "a", **{LIMITS.id: ["read"]}))  # Resumed: only d ended after its new end.
    assert journal.decayed(decaying) == {rated.id: Decayed(uses=1, weight=1.0)}


def test_uses_count_from_the_ratings_time_when_the_judged_sessions_end_is_unknown(agent):
    journal = agent.journal
    journal.record_uses(*(used(day, f"s{day}", **{LIMITS.id: ["read"]}) for day in (1, 11, 12)))
    (no_line,) = judge(agent, "unrecorded", 17, day=10)
    (no_session,) = rate(agent, {"at": datetime(2026, 1, 11, tzinfo=UTC)},
                         {"ref": "skills/retry/SKILL.md#L17", "rating": "harmful"}).entries
    assert journal.decayed(decaying) == {no_line.id: Decayed(2, 1.0), no_session.id: Decayed(1, 1.0)}


def test_only_the_rules_signals_and_labels_decay(agent, human):
    journal = agent.journal
    journal.record_uses(used(1, "a"), used(2, "b", **{LIMITS.id: ["context"]}),
                        used(3, "c", **{LIMITS.id: ["context", "read"]}))
    (rated,) = judge(agent, "a", 17)
    rate(agent, human, {"ref": "skills/retry/SKILL.md#L17", "rating": "helpful"})
    assert journal.decayed(decaying) == {rated.id: Decayed(uses=1, weight=1.0)}
    context = CategoricalScale("usefulness", ["harmful", "neutral", "helpful"],
                               decay={"harmful": Decay(half_life=1, signals={"context"})})
    assert journal.decayed(context) == {rated.id: Decayed(uses=2, weight=0.25)}
    assert journal.summaries(context)[LIMITS].counts == {"harmful": 0.25, "neutral": 0, "helpful": 1}
    assert journal.decayed(usefulness) == {} and journal.dropped([usefulness]) == set()


def test_after_an_edit_only_later_ratings_count_each_with_its_own_uses(agent, human):
    halving = CategoricalScale("usefulness", ["harmful", "neutral", "helpful"], decay={"harmful": Decay(half_life=1)})
    agent.journal.record_uses(*(used(day, name, **{LIMITS.id: ["read"]}) for day, name in enumerate("abcd", start=1)))
    (before,) = judge(agent, "a", 17)
    edited = agent.model_copy(deep=True)
    edited.skills["retry"].instructions = edited.skills["retry"].instructions.replace("max 3", "max 5")
    edited.journal.record(*detect_changes(agent, edited, **human))
    (second,), (third,) = judge(edited, "b", 17), judge(edited, "c", 17)
    assert edited.journal.decayed(halving) == {
        before.id: Decayed(3, 0.125), second.id: Decayed(2, 0.25), third.id: Decayed(1, 0.5)}
    recent = edited.journal.summaries(halving, since_last_modification)[LIMITS]
    assert recent.counts == {"harmful": 0.75, "neutral": 0, "helpful": 0}


def test_a_renamed_section_keeps_its_uses(agent, human):
    agent.journal.record_uses(*(used(day, name, **{LIMITS.id: ["read"]}) for day, name in enumerate("abc", start=1)))
    (rated,) = judge(agent, "a", 17)
    edited = agent.model_copy(deep=True)
    edited.skills["retry"].instructions = edited.skills["retry"].instructions.replace("## Limits", "## Bounds")
    edited.journal.record(*detect_changes(agent, edited, **human))
    assert edited.journal.decayed(decaying) == {rated.id: Decayed(uses=2, weight=1.0)}
    edited.journal.record_uses(used(4, "d", **{LIMITS.id: ["read"]}))
    assert edited.journal.summaries(decaying) == {}


def test_a_policys_weight_is_multiplied_and_rolled_up_ratings_keep_their_own_uses(agent):
    halving = CategoricalScale("usefulness", ["harmful", "neutral", "helpful"], decay={"harmful": Decay(half_life=1)})
    agent.journal.record_uses(used(1, "a"), used(2, "b", **{LIMITS.id: ["read"]}))
    judge(agent, "a", 13, 17)

    def twice(lineage, journal):
        return ((rated, 2.0) for rated, _ in count_all(lineage, journal))

    summaries = agent.journal.summaries(halving, including_subsections(twice))
    assert summaries[EXAMPLES].counts["harmful"] == 2 and summaries[LIMITS].counts["harmful"] == 1
    assert summaries[LIMITS.model_copy(update={"section": "Retry"})].counts["harmful"] == 3
