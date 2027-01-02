"""Public factory calls checked against the installed distribution in CI."""

from typing import assert_type

from honed.sessions import Session
from honed.sessions.analysis import (
    Answer,
    DecisionTraceView,
    Representation,
    WeightedPatternView,
    WorkGraphView,
    create_representation,
)
from honed.sessions.analysis.aeg import ExecutionGraphView
from honed.sessions.analysis.representations.deviance import Deviance
from honed.sessions.analysis.representations.divergent_paths import Divergent
from honed.sessions.analysis.representations.global_cot import GlobalCoT


def check_factory(histories: list[Session], method: str) -> None:
    weighted = create_representation(histories, "weighted", pattern_lengths=(2, 3))
    assert_type(weighted, WeightedPatternView)
    assert_type(weighted.patterns(length=3), Answer)
    assert_type(weighted.pattern_counts[0].cases, int)

    work = create_representation(histories, "workgraph")
    assert_type(work, WorkGraphView)
    assert_type(len(work.graphs), int)
    assert_type(create_representation(histories, "decision-trace"), DecisionTraceView)
    graph = create_representation(histories, "aeg")
    assert_type(graph, ExecutionGraphView)
    assert_type(graph.transitions(), Answer)
    assert_type(create_representation(histories, "global_cot"), GlobalCoT)
    assert_type(create_representation(histories, "divergent_paths"), Divergent)
    assert_type(create_representation(histories, "deviance"), Deviance)
    assert_type(create_representation(histories, method), Representation)
