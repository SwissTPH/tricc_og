"""YAML input features ported from tricc_oo develop (migration/16)."""

import logging

from tricc_og.models.base import TriccActivity, TriccSegment, TriccSequence
from tricc_og.models.operation import TriccOperation
from tricc_og.models.tricc import TriccNodeType
from tricc_og.strategies.transform.unlooped import UnlooopStrategy
from tricc_og.tests.helpers import (
    get_container,
    get_node_by_authored_id,
    get_node_by_code,
    load_yaml_project,
)


def _sequences(container, type_):
    return [
        d["data"] for _, d in container.graph.nodes(data=True)
        if isinstance(d["data"], TriccSequence) and d["data"].type == type_
    ]


def test_flow_node_types_kept_with_their_edges(caplog):
    caplog.set_level(logging.WARNING)
    project = load_yaml_project("flow_node_types.yaml")
    page = get_container(project, "flow_page")
    assert _sequences(page, TriccNodeType.wait)
    assert _sequences(page, TriccNodeType.bridge)
    # create_task is read as a bridge (pass-through) with a warning
    cw = get_node_by_authored_id(page, "cw")
    assert isinstance(cw, TriccSequence) and cw.type == TriccNodeType.bridge
    assert cw.attributes["intervention"] == "later"
    assert "W_CREATE_TASK" in caplog.text
    assert "after_continue" in [t for _, t in page.graph.out_edges(cw.scv())]
    # link_out jumps to its link_in: an edge on the og graph
    link_out = _sequences(page, TriccNodeType.link_out)[0]
    link_in = _sequences(page, TriccNodeType.link_in)[0]
    assert page.graph.has_edge(link_out.scv(), link_in.scv())


def test_unknown_node_type_is_reported(caplog):
    caplog.set_level(logging.ERROR)
    load_yaml_project_text = """
id: p
title: P
process: main
nodes:
  - {id: s, type: start}
  - {id: x, type: nonsense}
edges: []
"""
    from tricc_og.strategies.input.yaml import YamlStrategy

    YamlStrategy(None, code="t", display="t").execute([load_yaml_project_text], "/tmp")
    assert "E_YAML_NODE_TYPE" in caplog.text


def test_called_activity_listed_first_is_not_main():
    project = load_yaml_project("called_activity_listed_first.yaml")
    module = get_container(project, "module_m")
    assert not isinstance(module, TriccSegment)
    assert module.trigger is None
    assert "process" not in module.attributes
    assert "main" not in project.segments
    assert [s.code for s in project.segments["registration"]] == ["registration_page"]


def test_activity_title_names_the_activity():
    project = load_yaml_project("called_activity_listed_first.yaml")
    assert get_container(project, "module_m").display == "Module M"


def test_not_available_with_title_and_reasons():
    project = load_yaml_project("not_available_titled.yaml")
    page = get_container(project, "not_available_titled")
    na = get_node_by_code(page, "weight_na")
    assert na.display == "Weight estimation"
    codes = [c["code"] for c in na.attributes["value_set"]["compose"]["include"][0]["concept"]]
    assert codes == ["unstable", "noscale"]


def test_groups_and_membership_recorded():
    project = load_yaml_project("xlsform_no_pages.yaml")
    container = next(c for c in project.iter_graph_containers() if c.attributes.get("groups"))
    groups = container.attributes["groups"]
    member = [
        d["data"] for _, d in container.graph.nodes(data=True)
        if d["data"] is not container and d["data"].attributes.get("group")
    ]
    assert member
    assert all(m.attributes["group"] in groups for m in member)


def test_as_group_goto_value_wins_over_start():
    project = load_yaml_project("as_group_blocks.yaml")
    UnlooopStrategy(project).execute()
    by_template = {
        c.attributes.get("block_template"): c
        for c in project.implementations if c.attributes.get("block_template")
    }
    assert by_template["blk_a"].attributes["as_group"] is True   # goto true, start unset
    assert by_template["blk_b"].attributes["as_group"] is False  # goto false beats start true
    assert by_template["blk_c"].attributes["as_group"] is True   # goto unset, start true
    # templates are never exported themselves
    assert not any(c.attributes.get("block") for c in project.implementations)


def test_block_copy_per_distinct_arguments_reused_inside_the_segment():
    project = load_yaml_project("og_block_args_reuse.yaml")
    UnlooopStrategy(project).execute()
    main = get_container(project, "og_block_main")
    copies = [c for c in project.implementations if c.attributes.get("block_template")]
    assert len(copies) == 2, [c.scv() for c in copies]
    malaria = next(c for c in copies if c.attributes["block_args"]["test"] == "malaria")
    urine = next(c for c in copies if c.attributes["block_args"]["test"] == "urine")
    # both malaria calls are one node in the segment graph, with two entries
    assert malaria.scv() in main.graph and urine.scv() in main.graph
    assert main.graph.in_degree(malaria.scv()) == 2
    # placeholders rendered: text raw, expression quoted and parsed
    ordered = get_node_by_code(malaria, "test_ordered")
    assert ordered.display == "Test ordered: malaria"
    which = next(
        d["data"] for _, d in malaria.graph.nodes(data=True)
        if getattr(d["data"], "code", "").startswith("which_test")
    )
    assert isinstance(which.expression, TriccOperation)
    # `outputs` keeps test_ordered's name; the private field is suffixed per copy
    assert which.code != "which_test"
    assert get_node_by_code(urine, "test_ordered") is not None


def _edge_condition(container, source_code, target_code):
    for s, t, d in container.graph.edges(data=True):
        if s.endswith(source_code) and t.endswith(target_code):
            return d.get("condition")
    raise AssertionError(f"no edge {source_code} -> {target_code}")


def test_answer_edge_labels():
    """oo fix 20261012-yaml-edge-labels: Answer("code") routes on the selected option."""
    from tricc_og.models.operation import TriccOperator

    project = load_yaml_project("edge_labels.yaml")
    page = get_container(project, "triage")
    # yes/no question: Answer("yes") is the Yes path, not an option code
    assert _edge_condition(page, "fever", "temperature").operator == TriccOperator.ISTRUE
    assert _edge_condition(page, "fever", "age").operator == TriccOperator.ISFALSE
    rash = _edge_condition(page, "signs", "rash_size")
    assert rash.operator == TriccOperator.SELECTED
    assert str(rash.reference[1]) == "rash"


def test_follow_label_on_yes_no_question(caplog):
    caplog.set_level(logging.ERROR)
    text = """
id: p
title: P
process: main
nodes:
  - {id: s, type: start}
  - {id: q, type: select_yesno, name: q, label: Q}
  - {id: n, type: note, name: n, label: N}
  - {id: e, type: end}
edges:
  - {source: s, target: q}
  - {source: q, target: n, value: follow}
  - {source: n, target: e}
"""
    from tricc_og.strategies.input.yaml import YamlStrategy

    YamlStrategy(None, code="t", display="t").execute([text], "/tmp")
    assert "unsuported edge" not in caplog.text
