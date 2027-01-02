import pytest

from honed.resources import CategoricalScale, CountSummary, Decay, LabelScale, NumericScale, NumericSummary

usefulness = CategoricalScale("usefulness", ["harmful", "neutral", "helpful"], ordered=True)


def test_categorical():
    summary = usefulness.summarize([("helpful", 1), ("helpful", 1), ("harmful", 1)])
    assert summary == CountSummary({"harmful": 1, "neutral": 0, "helpful": 2})
    assert usefulness.render(summary) == "(harmful: 1, neutral: 0, helpful: 2)"
    with pytest.raises(ValueError):
        usefulness.validate("great")


def test_no_ratings_means_no_summary():
    assert usefulness.summarize([]) is None


def test_labels_are_normalised_and_counted():
    tags = LabelScale("tags")
    summary = tags.summarize([("Outdated", 1), (" outdated ", 1), ("too  verbose", 1)])
    assert summary.counts == {"outdated": 2, "too verbose": 1}
    assert tags.render(summary) == "(outdated: 2, too verbose: 1)"
    with pytest.raises(ValueError):
        tags.validate("   ")


def test_numeric():
    quality = NumericScale("quality", minimum=0, maximum=1)
    summary = quality.summarize([(0.5, 1), (1, 1)])
    assert summary == NumericSummary(count=2, total=1.5, minimum=0.5, maximum=1.0)
    assert summary.mean == 0.75
    for invalid in (True, 1.5, float("nan"), "0.5"):
        with pytest.raises(ValueError):
            quality.validate(invalid)


@pytest.mark.parametrize(
    ("scale", "values"),
    [
        (usefulness, ["helpful", "harmful", "neutral", "helpful"]),
        (LabelScale("tags"), ["a", "b", "a", "c"]),
        (NumericScale("q"), [0.1, 0.9, 0.4, 0.3]),
    ],
)
def test_summaries_are_mergeable(scale, values):
    left = scale.summarize((value, 1) for value in values[:2])
    right = scale.summarize((value, 1) for value in values[2:])
    assert left.merge(right) == scale.summarize((value, 1) for value in values)


def test_scales_describe_themselves_in_json_schema():
    scale = CategoricalScale("usefulness", {"harmful": "made it worse", "neutral": "", "helpful": "made it better"},
                             ordered=True, description="Effect on the session.")
    assert scale.labels == ("harmful", "neutral", "helpful")
    assert scale.json_schema()["description"] == (
        "Effect on the session.\nOrdered: harmful < neutral < helpful.\n"
        "- harmful: made it worse\n- helpful: made it better")
    assert "description" not in CategoricalScale("plain", ["a", "b"]).json_schema()
    assert NumericScale("score", maximum=5, description="Higher is better.").json_schema()["description"] == (
        "Higher is better.")
    assert LabelScale("tags", description="Free-form tags.").json_schema()["description"] == "Free-form tags."


def test_a_scale_gives_its_labels_values_and_colours():
    importance = CategoricalScale("importance", ["meaningless", "significant", "critical"],
                                  values={"meaningless": 0, "significant": 1, "critical": 4},
                                  colors={"critical": "red"})
    assert importance.ordered and importance.positions == {"meaningless": 0.0, "significant": 1.0, "critical": 4.0}
    assert importance.colors == {"critical": "red"}
    assert usefulness.positions == {"harmful": -1.0, "neutral": 0.0, "helpful": 1.0}  # Evenly around zero.
    assert CategoricalScale("tags", ["a", "b"]).positions is None
    with pytest.raises(ValueError, match="rise with the label order"):
        CategoricalScale("s", ["low", "high"], values={"low": 2, "high": 1})
    with pytest.raises(ValueError, match="a number for each label"):
        CategoricalScale("s", ["low", "high"], values={"low": 0})
    with pytest.raises(ValueError, match="does not have"):
        CategoricalScale("s", ["low", "high"], colors={"mid": "red"})
    with pytest.raises(ValueError, match="colour names"):
        CategoricalScale("s", ["low", "high"], colors={"low": "red;background:url(x)"})


def test_a_decay_rule_weighs_a_rating_by_the_uses_since():
    after = Decay(after=3)
    assert [after.weight(uses) for uses in (0, 2, 3, 4)] == [1.0, 1.0, 0.0, 0.0]
    half_life = Decay(half_life=10)
    assert [half_life.weight(uses) for uses in (0, 10, 20)] == [1.0, 0.5, 0.25]
    assert Decay(lambda uses: 3 - uses).weight(1) == 2.0


def test_a_decay_rule_counts_every_signal_but_context_unless_it_names_them():
    rule = Decay(after=1)
    assert rule.counts(["read"]) and rule.counts({"context", "custom"})
    assert not rule.counts(["context"]) and not rule.counts([])
    named = Decay(after=1, signals=(signal for signal in ["context", "skill"]))
    assert named.counts(["context"]) and named.counts(["skill", "read"]) and not named.counts(["read"])


@pytest.mark.parametrize(
    ("make", "problem"),
    [
        (lambda: Decay(), "exactly one of .*, not none"),
        (lambda: Decay(signals=["read"]), "exactly one of .*, not none"),
        (lambda: Decay(after=3, half_life=10), "exactly one of .*, not after and half_life"),
        (lambda: Decay(lambda uses: 1.0, after=3), "exactly one of .*, not function and after"),
        (lambda: Decay(after=0), "after must be .* above 0, not 0"),
        (lambda: Decay(after=2.5), "after must be a whole number"),
        (lambda: Decay(half_life=0), "half_life must be .* above 0, not 0"),
        (lambda: Decay(half_life=-1.5), "half_life must be .* above 0, not -1.5"),
        (lambda: Decay(half_life=float("nan")), "half_life must be .* above 0, not nan"),
        (lambda: Decay(3), "function must be callable, not 3"),
        (lambda: Decay(lambda uses: -1), "finite weight of 0 or more for 0 uses, not -1"),
        (lambda: Decay(lambda uses: float("inf")), "finite weight of 0 or more for 0 uses, not inf"),
        (lambda: Decay(lambda uses: None), "finite weight of 0 or more for 0 uses, not None"),
        (lambda: Decay(after=3, signals="read"), "signals must be a collection of names, not 'read'"),
    ],
)
def test_a_wrong_decay_rule_is_refused(make, problem):
    with pytest.raises(ValueError, match=problem):
        make()


def test_a_decay_function_is_checked_on_every_call():
    rule = Decay(lambda uses: 1 - uses)
    assert rule.weight(1) == 0.0
    with pytest.raises(ValueError, match="finite weight of 0 or more for 2 uses, not -1"):
        rule.weight(2)
    with pytest.raises(ValueError, match="for 1 uses, not nan"):
        Decay(lambda uses: float("nan") if uses else 1.0).weight(1)


def test_a_scale_gives_the_decay_rule_of_a_rating():
    rule = Decay(after=3)
    scale = CategoricalScale("usefulness", ["harmful", "helpful"], decay={"harmful": rule})
    assert scale.decays and scale.decay_of("harmful") is rule and scale.decay_of("helpful") is None
    tags = LabelScale("tags", decay={" Too  Verbose": rule})
    assert tags.decays and tags.decay_of("too verbose") is rule and tags.decay_of("Too verbose") is rule
    assert tags.decay_of("outdated") is None
    quality = NumericScale("quality", decay=rule)
    assert quality.decays and quality.decay_of(0.0) is rule and quality.decay_of(0.5) is rule


@pytest.mark.parametrize("scale", [
    usefulness, LabelScale("tags"), NumericScale("quality"),
    CategoricalScale("s", ["low", "high"], decay={}), LabelScale("s", decay={}),
])
def test_a_scale_without_rules_does_not_decay(scale):
    assert not scale.decays and scale.decay_of("harmful") is None


def test_a_wrong_decay_on_a_scale_is_refused():
    rule = Decay(after=3)
    with pytest.raises(ValueError, match=r"decay names labels the scale does not have: \['harmfull'\]"):
        CategoricalScale("s", ["harmful", "helpful"], decay={"harmfull": rule})
    with pytest.raises(ValueError, match="invalid label"):
        LabelScale("tags", decay={"  ": rule})
    with pytest.raises(ValueError, match="decay has several rules for the label 'outdated'"):
        LabelScale("tags", decay={"outdated": rule, "Outdated": Decay(after=5)})
    with pytest.raises(ValueError, match="decay must map labels to Decay rules"):
        CategoricalScale("s", ["harmful", "helpful"], decay=rule)
    with pytest.raises(ValueError, match="decay must map labels to Decay rules"):
        LabelScale("tags", decay={"outdated": 3})
    with pytest.raises(ValueError, match="decay must be one Decay rule"):
        NumericScale("quality", decay={"0": rule})


@pytest.mark.parametrize(
    ("make", "decay"),
    [
        (lambda **decay: CategoricalScale("s", {"low": "bad", "high": "good"}, ordered=True, description="d", **decay),
         {"low": Decay(after=3)}),
        (lambda **decay: LabelScale("s", description="d", **decay), {"low": Decay(after=3)}),
        (lambda **decay: NumericScale("s", minimum=0, maximum=1, description="d", **decay), Decay(after=3)),
    ],
)
def test_decay_does_not_change_the_json_schema(make, decay):
    assert make(decay=decay).json_schema() == make().json_schema()
