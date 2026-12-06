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


# migration/04: instances are per (concept, repeat); a repeat never feeds another one.
REPEATS = """
id: reg
title: Reg
process: registration
nodes:
  - {id: s, type: start}
  - {id: w1, type: integer, name: weight, label: W1, repeat: 1}
  - {id: w2, type: integer, name: weight, label: W2, repeat: 2}
  - {id: e, type: end}
edges:
  - {source: s, target: w1}
  - {source: w1, target: w2}
  - {source: w2, target: e}
---
id: consult
title: Consult
process: main
nodes:
  - {id: s, type: start}
  - {id: w2, type: integer, name: weight, label: W2b, repeat: 2}
  - {id: w0, type: integer, name: weight, label: W0}
  - {id: c, type: calculate, name: heavy, label: H, calculate: '"weight" > 10'}
  - {id: d, type: calculate, name: delta, label: D, calculate: 'GetRepeatedValue("weight", 2) - "weight"'}
  - {id: e, type: end}
edges:
  - {source: s, target: w2}
  - {source: w2, target: w0}
  - {source: w0, target: c}
  - {source: c, target: d}
  - {source: d, target: e}
"""

ONLY_REPEAT_ONE_BEFORE = """
id: reg
title: Reg
process: registration
nodes:
  - {id: s, type: start}
  - {id: w1, type: integer, name: weight, label: W1, repeat: 1}
  - {id: e, type: end}
edges:
  - {source: s, target: w1}
  - {source: w1, target: e}
---
id: consult
title: Consult
process: main
nodes:
  - {id: s, type: start}
  - {id: w2, type: integer, name: weight, label: W2, repeat: 2}
  - {id: c, type: calculate, name: heavy, label: H, calculate: 'GetRepeatedValue("weight", 2) > 10'}
  - {id: e, type: end}
edges:
  - {source: s, target: w2}
  - {source: w2, target: c}
  - {source: c, target: e}
"""


def _references(op, out=None):
    out = [] if out is None else out
    if isinstance(op, TriccOperation):
        if op.operator == TriccOperator.COALESCE:
            out.append([r.value for r in op.reference])
        for r in op.reference:
            _references(r, out)
    return out


def test_repeat_one_never_feeds_repeat_two(tmp_path):
    project = YamlStrategy(None, code="r", display="r").execute([ONLY_REPEAT_ONE_BEFORE], str(tmp_path))
    UnlooopStrategy(project).execute()
    consult = get_container(project, "consult")
    w2 = consult.graph.nodes["weight#2"]["data"]
    # the first repeat-2 capture: no instance, no skip on the repeat-1 value
    assert not w2.instance and "skip_if_captured" not in w2.attributes
    heavy = get_node_by_code(consult, "heavy")
    assert _references(heavy.expression) == []
    assert heavy.expression.reference[0].operator == TriccOperator.GET_REPEATED_VALUE


def test_reads_and_skips_stay_inside_their_repeat(tmp_path):
    project = YamlStrategy(None, code="r", display="r").execute([REPEATS], str(tmp_path))
    UnlooopStrategy(project).execute()
    consult = get_container(project, "consult")
    nodes = {scv: d["data"] for scv, d in consult.graph.nodes(data=True)}
    # repeat 1 and no repeat are the base collection; repeat 2 is its own concept
    assert nodes["weight::2"].attributes["skip_if_captured"] == ["weight#1"]
    assert nodes["weight::2#2"].attributes["skip_if_captured"] == ["weight#2"]
    # a read with no repeat takes the base instances, never a repeat key
    assert _references(get_node_by_code(consult, "heavy").expression) == [["weight::2", "weight#1"]]
    # GetRepeatedValue keeps its concept as a plain reference
    delta = get_node_by_code(consult, "delta").expression
    assert delta.reference[0].operator == TriccOperator.GET_REPEATED_VALUE
    assert delta.reference[0].reference[0].value == "weight"
    assert _references(delta) == [["weight::2", "weight#1"]]

    strategy = XLSFormStrategy(project, str(tmp_path), None)
    strategy.execute()
    rows = {str(n): r for n, r in zip(strategy.df_survey["name"], strategy.df_survey.to_dict("records"))}
    assert {"weight", "weight_Rr_2", "weight_Ii_2", "weight_Ii_2_Rr_2"} <= set(rows)
    assert "${weight_Rr_2} = ''" in str(rows["weight_Ii_2_Rr_2"]["relevance"])
    assert "${weight} = ''" not in str(rows["weight_Ii_2_Rr_2"]["relevance"])
    assert "${weight} = ''" in str(rows["weight_Ii_2"]["relevance"])
    assert "Rr_2" not in str(rows["heavy"]["calculation"])
    assert "${weight_Rr_2} - coalesce(${weight_Ii_2}, ${weight})" == str(rows["delta"]["calculation"])


def _fhir_items(tmp_path, project):
    import json
    import os

    from tricc_og.strategies.export.opensrp import OpenSRPStrategy

    out = tmp_path / "fhir"
    os.makedirs(out, exist_ok=True)
    OpenSRPStrategy(project, str(out), None).execute()
    items = {}

    def collect(entries):
        for item in entries or []:
            items[item["linkId"]] = item
            collect(item.get("item"))

    for root, _, files in os.walk(out):
        for name in files:
            if name.startswith("Questionnaire") and name.endswith(".json"):
                collect(json.load(open(os.path.join(root, name))).get("item"))
    return items


def _fhirpath(expression):
    from tricc_og.strategies.export.opensrp import OpenSRPStrategy

    return OpenSRPStrategy(None, ".", None).get_tricc_operation_expression(expression)


def _extension(item, suffix):
    return " ".join(
        e["valueExpression"]["expression"] for e in item.get("extension", []) if e["url"].endswith(suffix)
    )


def test_cht_and_fhir_honour_the_display_skip(tmp_path):
    from tricc_og.strategies.export.xlsform_cht import XLSFormCHTStrategy

    project = _project()
    cht = XLSFormCHTStrategy(project, str(tmp_path), None)
    cht.execute()
    rows = {str(n): r for n, r in zip(cht.df_survey["name"], cht.df_survey.to_dict("records"))}
    assert "${fever} = ''" in str(rows["fever_Ii_2"]["relevance"])
    assert "${fever} = ''" not in str(rows["age"]["relevance"])

    items = _fhir_items(tmp_path, _project())
    enable = _extension(items["fever_Ii_2"], "enableWhenExpression")
    assert "where(linkId='fever').answer.empty()" in enable and "${" not in enable
    assert "where(linkId='weight').answer.empty()" in _extension(items["weight_Ii_2"], "enableWhenExpression")
    # display skip, not path skip
    assert "answer.empty()" not in _extension(items["age"], "enableWhenExpression")
    # each segment instance of an activity is its own questionnaire
    assert {"weight", "weight_Ii_2"} <= set(items)
    # the inherited read names both instances (it used to read 'weight' twice)
    hot = _fhirpath(get_node_by_code(get_container(_project(), "consult"), "hot").expression)
    assert "linkId='weight_Ii_2'" in hot and "linkId='weight'" in hot


def test_fhir_reads_a_repeat_by_its_own_item(tmp_path):
    project = YamlStrategy(None, code="r", display="r").execute([REPEATS], str(tmp_path))
    UnlooopStrategy(project).execute()
    items = _fhir_items(tmp_path, project)
    assert {"weight", "weight_Rr_2", "weight_Ii_2", "weight_Ii_2_Rr_2"} <= set(items)
    enable = _extension(items["weight_Ii_2_Rr_2"], "enableWhenExpression")
    assert "linkId='weight_Rr_2').answer.empty()" in enable
    assert "linkId='weight').answer.empty()" not in enable
    delta = _fhirpath(get_node_by_code(get_container(project, "consult"), "delta").expression)
    assert "linkId='weight_Rr_2'" in delta and "linkId='weight_Ii_2'" in delta
