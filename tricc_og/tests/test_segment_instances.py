"""Segment-level instances and reuse inside a segment (migration/19)."""

import networkx as nx
import pandas as pd

from tricc_og.models.operation import TriccOperation, TriccOperator
from tricc_og.strategies.export.xls_form import XLSFormStrategy
from tricc_og.strategies.input.yaml import YamlStrategy
from tricc_og.strategies.transform.unlooped import UnlooopStrategy
from tricc_og.tests.helpers import get_container, get_node_by_code, load_yaml_project


def _project():
    project = load_yaml_project("og_segment_instances.yaml")
    UnlooopStrategy(project).execute()
    return project


def _measures(project):
    return sorted(
        (c for c in project.implementations if c.code == "measure"),
        key=lambda c: c.instance or 1,
    )


def test_activity_shared_by_two_segments_gets_one_instance_per_segment():
    project = _project()
    first, second = _measures(project)
    assert (first.instance, second.instance) == (None, 2)
    registration = get_container(project, "registration")
    consult = get_container(project, "consult")
    assert first.scv() in registration.graph and second.scv() not in registration.graph
    assert second.scv() in consult.graph and first.scv() not in consult.graph
    # the question inside follows its container's instance
    assert get_node_by_code(second, "weight").instance == 2
    assert get_node_by_code(first, "weight").instance is None


def test_reuse_inside_a_segment_one_node_two_entries():
    project = _project()
    consult = get_container(project, "consult")
    _, second = _measures(project)
    assert consult.graph.in_degree(second.scv()) == 2
    assert len([c for c in project.implementations if c.code == "measure"]) == 2


def test_concept_in_two_segments_is_asked_once_and_inherited():
    project = _project()
    consult = get_container(project, "consult")
    fever = get_node_by_code(consult, "fever")
    assert fever.instance == 2
    assert fever.attributes["skip_if_captured"] == ["fever"]
    # a read in the second segment takes the newest instance with a value
    hot = get_node_by_code(consult, "hot")
    coalesces = []

    def walk(op):
        if isinstance(op, TriccOperation):
            if op.operator == TriccOperator.COALESCE:
                coalesces.append([r.value for r in op.reference])
            for r in op.reference:
                walk(r)

    walk(hot.expression)
    assert ["weight::2", "weight"] in coalesces
    assert ["fever::2", "fever"] in coalesces


def test_xlsform_display_skip_not_path_skip(tmp_path):
    project = _project()
    strategy = XLSFormStrategy(project, str(tmp_path), None)
    strategy.execute()
    survey = strategy.df_survey
    rows = {str(n): r for n, r in zip(survey["name"], survey.to_dict("records"))}
    assert {"fever", "fever_Ii_2", "weight", "weight_Ii_2", "measure", "measure_Ii_2"} <= set(rows)
    # the widget is hidden when already captured ...
    assert "${fever} = ''" in str(rows["fever_Ii_2"]["relevance"])
    assert "${weight} = ''" in str(rows["weight_Ii_2"]["relevance"])
    # ... but the path is not: what follows the question does not carry the skip
    assert "${fever} = ''" not in str(rows["age"]["relevance"])
    assert "coalesce(${weight_Ii_2}, ${weight})" in str(rows["hot"]["calculation"])


def test_single_segment_projects_are_untouched():
    project = load_yaml_project("goto_shared_activity_two_callers.yaml")
    before = {c.scv() for c in project.iter_graph_containers()}
    UnlooopStrategy(project).execute()
    assert not project.attributes.get("segment_instances")
    assert {c.scv() for c in project.implementations} <= before


LOOP = """
id: loop_page
title: Loop
process: main
nodes:
  - {id: s, type: start}
  - {id: li, type: link_in, name: again, label: Again}
  - {id: q, type: integer, name: q, label: Q}
  - {id: lo, type: link_out, name: back, label: Back, reference: again}
  - {id: e, type: end}
edges:
  - {source: s, target: li}
  - {source: li, target: q}
  - {source: q, target: lo, value: '"q" > 3'}
  - {source: q, target: e}
"""


def test_loop_inside_a_segment_is_unrolled_with_a_repeat(tmp_path):
    project = YamlStrategy(None, code="loop", display="Loop").execute([LOOP], str(tmp_path))
    page = get_container(project, "loop_page")
    assert not nx.is_directed_acyclic_graph(page.graph)
    UnlooopStrategy(project).execute()
    assert nx.is_directed_acyclic_graph(page.graph)
    copies = [d["data"] for _, d in page.graph.nodes(data=True) if d["data"].attributes.get("unloop_of")]
    assert copies and all(c.repeat >= 200 and not c.instance for c in copies)


VERSIONS = """
id: page
title: Page
process: main
nodes:
  - {id: s, type: start}
  - {id: age, type: integer, name: age, label: Age}
  - {id: v1, type: calculate, name: eligible, label: E1, calculate: '"age" >= 18'}
  - {id: g, type: goto, link: extra}
  - {id: v2, type: calculate, name: eligible, label: E2, calculate: '"age" >= 16'}
  - {id: dose, type: calculate, name: dose, label: D, calculate: '"age" * 2'}
  - {id: e, type: end}
edges:
  - {source: s, target: age}
  - {source: age, target: v1}
  - {source: v1, target: g}
  - {source: g, target: v2}
  - {source: v2, target: dose}
  - {source: dose, target: e}
---
id: extra
title: Extra
nodes:
  - {id: s, type: activity_start}
  - {id: v3, type: calculate, name: eligible, label: E3, calculate: '"age" >= 12'}
  - {id: d2, type: calculate, name: dose, label: D2, calculate: '"age" * 3'}
  - {id: e, type: activity_end}
edges:
  - {source: s, target: v3}
  - {source: v3, target: d2}
  - {source: d2, target: e}
"""


def test_versions_of_a_concept_merge_onto_the_reused_node(tmp_path):
    project = YamlStrategy(None, code="v", display="v").execute([VERSIONS], str(tmp_path))
    page = get_container(project, "page")
    # same name on one page: one node, the second formula kept as a version
    assert len(page.graph.nodes["eligible"]["data"].attributes["versions"]) == 1
    UnlooopStrategy(project).execute()
    eligible = page.graph.nodes["eligible"]["data"]
    assert eligible.attributes["version_count"] == 3
    assert eligible.expression.operator == TriccOperator.OR
    dose = page.graph.nodes["dose"]["data"]
    assert dose.expression.operator == TriccOperator.COALESCE
    # latest version first: the called page is walked after the calling page
    assert "3" in repr(dose.expression.reference[0])
    strategy = XLSFormStrategy(project, str(tmp_path), None)
    strategy.execute()
    rows = {str(n): r for n, r in zip(strategy.df_survey["name"], strategy.df_survey.to_dict("records"))}
    assert rows["eligible"]["calculation"] == "${age}>=12 or ${age}>=16 or ${age}>=18"
