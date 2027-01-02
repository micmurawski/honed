"""Following a citation, and a whole reflection, to a revision with other sections edited."""

from pydantic import BaseModel

from honed.curation.curator import reviews
from honed.reflection import Reflector
from honed.reflection.carry import carry
from honed.resources.reflection import Ref

from .test_reflection import Scripted

SKILL = "skills/retry/SKILL.md"


def edited(agent, old, new):
    skill = agent.skills["retry"]
    assert old in skill.instructions
    changed = skill.model_copy(update={"instructions": skill.instructions.replace(old, new)})
    return agent.model_copy(update={"skills": {"retry": changed}})


def test_a_citation_follows_its_lines_or_is_lost(agent):
    files = agent.files()
    longer = edited(agent, "ex1", "ex1\n\nex2").files()
    assert str(files.follow(f"{SKILL}#L17", longer)) == f"{SKILL}#L19"
    assert str(files.follow(f"{SKILL}#L14-L17", longer)) == f"{SKILL}#L17-L19"  # A blank line above does not count.
    assert files.follow(f"{SKILL}#L13", longer) is None  # Its section changed.
    assert files.follow(f"{SKILL}#L13-L17", longer) is None  # One of its sections did.
    assert files.follow(f"{SKILL}#L17", edited(agent, "## Limits", "## Bounds").files()) is None  # Gone.
    assert files.follow("nowhere.md#L1", longer) is None and files.follow(f"{SKILL}#L99", longer) is None
    apart = edited(agent, "## Limits", "## New\n\nnew\n\n## Limits").files()
    assert files.follow(f"{SKILL}#L13-L17", apart) is None  # A section nobody cited is between them now.
    assert files.follow(f"{SKILL}#L17", files) == files.follow(f"{SKILL}#L17", agent.files())


class Point(BaseModel):
    text: str
    seen: list[Ref]


class Answer(BaseModel):
    main: Ref
    points: list[Point]


def test_only_what_cites_a_changed_section_is_left_out(agent):
    later = edited(agent, "ex1", "ex1\n\nex2")

    def made(main, *seen):
        output = {"main": main, "points": [{"text": "a", "seen": list(seen)}]}
        return Reflector(runtime=Scripted([output])).reflect("Look.", agent, Answer)

    limits, examples = f"{SKILL}#L17", f"{SKILL}#L13"
    reflection = made(limits, examples, limits, examples)
    carried = carry(reflection, agent.files(), later, Answer)
    assert carried.output == {"main": f"{SKILL}#L19", "points": [{"text": "a", "seen": [f"{SKILL}#L19"]}]}
    assert carried.id == reflection.id and carried.revision == later.revision
    assert reflection.output["main"] == limits  # The original is left alone.
    assert carry(made(examples, limits), agent.files(), later, Answer) is None  # It cannot do without ``main``.
    listed, _ = reviews([carried], [])
    assert "edited by hand" in listed and "2 citation(s)" in listed
    assert "edited by hand" not in reviews([reflection], [])[0]
