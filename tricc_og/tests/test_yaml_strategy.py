"""Load-level YAML tests. These must not depend on the NetworkX walk / unloop.

Fixtures that only need node/edge construction should pass here.
Goto injection, inheritance merge, and repeat skip/merge are out of scope
(see migration/03-yaml-tests.md).
"""

import pytest

from tricc_og.models.base import (
    TriccIntervention,
    TriccSegment,
    TriccSequence,
    TriccTask,
)
from tricc_og.models.operation import TriccOperator
from tricc_og.models.tricc import TriccNodeType
from tricc_og.visitors.tricc_project import get_graph_or_option, set_attach_attr
from tricc_og.tests.helpers import (
    DATA_YAML,
    get_container,
    get_node_by_authored_id,
    get_node_by_code,
    graph_successors,
    load_yaml_project,
)


def test_basic_flow_hierarchy_and_calculate():
    project = load_yaml_project("basic_flow_with_calc.yaml")

    assert project.interventions, "expected a default intervention"
    intervention = next(iter(project.interventions.values()))
    assert isinstance(intervention, TriccIntervention)

    assert "main" in project.segments
    segment = project.segments["main"][0]
    assert isinstance(segment, TriccSegment)
    assert segment.attributes.get("id") == "basic_flow"
    assert segment.scv() in intervention.graph

    age = get_node_by_code(segment, "age")
    assert isinstance(age, TriccTask)
    assert age.display == "Age in years"
    assert age.display_type.code == TriccNodeType.integer

    is_adult = get_node_by_code(segment, "is_adult")
    assert isinstance(is_adult, TriccTask)
    assert is_adult.expression is not None
    assert not isinstance(is_adult.expression, str), (
        f"calculate should parse to an operation, got {is_adult.expression!r}"
    )

    successors = [n.code for n, _ in graph_successors(segment, segment)]
    assert "age" in successors
    age_next = [n.code for n, _ in graph_successors(segment, age)]
    assert "is_adult" in age_next


def test_select_with_options_valueset():
    project = load_yaml_project("select_with_options.yaml")
    segment = get_container(project, "select_example")
    fever = get_node_by_code(segment, "fever")
    assert isinstance(fever, TriccTask)
    vs = fever.attributes.get("value_set")
    assert vs, "select_one should have a value_set"
    concepts = vs["compose"]["include"][0]["concept"]
    codes = {c["code"] for c in concepts}
    assert "yes" in codes and "no" in codes

    assert get_graph_or_option(segment.graph, fever.scv()) is fever
    yes_opt = get_graph_or_option(segment.graph, "yes")
    if yes_opt is None:
        yes_opt = get_graph_or_option(segment.graph, f"{fever.system}|yes")
    assert yes_opt is not None and yes_opt.get("code") == "yes"
    set_attach_attr(yes_opt, "image", "img-yes")
    assert yes_opt.get("image") == "img-yes"


def test_minimal_decision_rhombus_edges():
    project = load_yaml_project("minimal_decision.yaml")
    segment = get_container(project, "decision_example")

    has_symptom = get_node_by_code(segment, "has_symptom")
    assert isinstance(has_symptom, TriccTask)
    assert has_symptom.display_type.code == TriccNodeType.select_yesno

    rhombus = None
    for _, data in segment.graph.nodes(data=True):
        node = data.get("data")
        if isinstance(node, TriccSequence) and node.type == TriccNodeType.rhombus:
            rhombus = node
            break
    assert rhombus is not None
    assert rhombus.expression is not None

    note_pos = get_node_by_code(segment, "note_positive")
    note_neg = get_node_by_code(segment, "note_negative")
    assert note_pos is not None and note_neg is not None

    out_codes = {n.code for n, _ in graph_successors(segment, rhombus)}
    assert note_pos.code in out_codes
    assert note_neg.code in out_codes

    yes_edges = [
        data for n, data in graph_successors(segment, rhombus) if n.code == note_pos.code
    ]
    no_edges = [
        data for n, data in graph_successors(segment, rhombus) if n.code == note_neg.code
    ]
    assert yes_edges
    assert no_edges
    yes_cond = yes_edges[0].get("condition")
    no_cond = no_edges[0].get("condition")
    assert yes_cond is not None
    assert getattr(yes_cond, "operator", None) != TriccOperator.ISFALSE
    assert no_cond is not None
    assert no_cond.operator in (TriccOperator.NOT, TriccOperator.ISFALSE)


def test_sibling_order_preserves_authored_edges():
    project = load_yaml_project("sibling_order.yaml")
    segment = get_container(project, "sibling_order")
    first = get_node_by_code(segment, "first_question")
    second = get_node_by_code(segment, "later_question")
    from_start = [n.code for n, _ in graph_successors(segment, segment)]
    assert from_start == ["first_question", "later_question"]
    assert first is not None and second is not None


def test_help_hint_stored_on_task():
    project = load_yaml_project("help_hint_itemcontrol.yaml")
    segment = get_container(project, "help_hint")
    weight = get_node_by_code(segment, "weight")
    assert weight is not None
    assert weight.attributes.get("help") == "Enter the weight in kilograms"
    assert weight.attributes.get("hint") == "e.g. 12.5"


def test_note_label_kept():
    project = load_yaml_project("note_text_injection.yaml")
    segment = get_container(project, "note_injection")
    note = get_node_by_code(segment, "note_age")
    assert note is not None
    assert "age" in str(note.display)


def test_activity_start_is_activity_not_segment():
    project = load_yaml_project("concept_repeat_activity_inherit.yaml")
    container = get_container(project, "activity_repeat_override")
    assert not isinstance(container, TriccSegment)
    weight = get_node_by_code(container, "weight")
    assert weight is not None
    assert weight.attributes.get("repeat") == 1
    assert container.attributes.get("repeat") == 3


def test_goto_link_recorded_at_load_resolved_by_transform():
    """A goto is a reference: the import records its target, the transform resolves it
    (migration/05, 13; drawio does the same in ``process_activities``)."""
    from tricc_og.strategies.transform.unlooped import UnlooopStrategy

    project = load_yaml_project("goto_snippet_injection.yaml")
    parent = get_container(project, "parent_main")
    module = get_container(project, "module_activity")
    assert isinstance(parent, TriccSegment)
    gotos = [
        d["data"] for _, d in parent.graph.nodes(data=True)
        if isinstance(d["data"], TriccSequence) and d["data"].type == TriccNodeType.goto
    ]
    assert gotos and all(g.attributes["activity"] == module.scv() for g in gotos)
    assert module.scv() not in parent.graph

    UnlooopStrategy(project).execute()
    assert module.scv() in parent.graph
    assert parent.graph.nodes[module.scv()]["data"] is module


def test_repeat_disambiguates_same_code_instances():
    project = load_yaml_project("repeat_value_reference.yaml")
    segment = get_container(project, "repeat_value_reference")
    weights = [
        data["data"]
        for _, data in segment.graph.nodes(data=True)
        if getattr(data.get("data"), "code", None) == "weight"
    ]
    assert len(weights) == 2
    # a repeat is a re-ask: it lives in `repeat`, the instance slot means segment (13/19)
    assert {w.repeat for w in weights} == {1, 2}
    assert {w.instance for w in weights} == {None}


def test_two_documents_same_process_both_loaded():
    project = load_yaml_project("inheritance_versioning_basic.yaml")
    base = get_container(project, "inheritance_base")
    override = get_container(project, "inheritance_override")
    assert base is not override
    assert get_node_by_code(base, "is_eligible") is not None
    assert get_node_by_code(override, "is_eligible") is not None
    assert get_node_by_code(override, "extra_check") is not None


@pytest.mark.parametrize(
    "filename",
    [p.name for p in DATA_YAML.glob("*.yaml")],
)
def test_all_yaml_fixtures_load(filename):
    project = load_yaml_project(filename)
    assert project.activities or project.segments
    for container in project.iter_graph_containers():
        assert container.graph.number_of_nodes() >= 1
        assert list(container.starts)
