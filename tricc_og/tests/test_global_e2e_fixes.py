"""Fixes found building Global ALMANACH end to end (migration/19, 22)."""

import networkx as nx

from tricc_og.builders.yaml_to_tricc import render_placeholders, yaml_expr_to_cql
from tricc_og.models.base import TriccReference, TriccStatic, TriccTask
from tricc_og.models.operation import TriccOperation, TriccOperator
from tricc_og.strategies.export.operation_serializers import FhirpathSerializer
from tricc_og.strategies.export.xls_form import XLSFormStrategy
from tricc_og.strategies.input.yaml import YamlStrategy
from tricc_og.strategies.transform.unlooped import UnlooopStrategy
from tricc_og.tests.helpers import get_container
from tricc_og.visitors.tricc_project import reference_to_scv, unroll_cycles

# two rhombus nodes with the generic name `r_`, oo style
GENERIC_NAMES = """
id: page
title: Page
process: main
nodes:
  - {id: s, type: start}
  - {id: a, type: select_yesno, name: a, label: A}
  - {id: b, type: select_yesno, name: b, label: B}
  - {id: r1, type: rhombus, name: r_, label: "A?", reference: '"a" is true'}
  - {id: r2, type: rhombus, name: r_, label: "B?", reference: '"b" is true'}
  - {id: m, type: note, name: m, label: M}
  - {id: e, type: end}
edges:
  - {source: s, target: a}
  - {source: a, target: r1}
  - {source: r1, target: b, value: "Yes"}
  - {source: b, target: r2}
  - {source: r2, target: m, value: "Yes"}
  - {source: m, target: e}
"""

DIAGNOSES = """
id: assess
title: Assess
process: history-and-physical
nodes:
  - {id: s, type: start}
  - {id: cough, type: select_yesno, name: cough, label: Cough}
  - {id: pd, type: proposed_diagnosis, name: CHE.pneumonia, label: Pneumonia, reference: '"cough" is true', severity: severe}
  - {id: e, type: end}
edges:
  - {source: s, target: cough}
  - {source: cough, target: pd}
  - {source: pd, target: e}
---
id: treat
title: Treat
process: dispense-medications
nodes:
  - {id: s, type: start}
  - {id: d, type: diagnosis, name: CHE.pneumonia, label: Pneumonia}
  - {id: amox, type: note, name: amox, label: Give amoxicillin}
  - {id: chk, type: calculate, name: treated, label: Treated, calculate: '"final.CHE.pneumonia" is true'}
  - {id: e, type: end}
edges:
  - {source: s, target: d}
  - {source: d, target: amox}
  - {source: amox, target: chk}
  - {source: chk, target: e}
"""

SAVES = """
id: page
title: Page
process: main
nodes:
  - {id: s, type: start}
  - {id: q0, type: select_yesno, name: CHE.rdt.0, label: "RDT done?", save: CHE.rdt}
  - {id: q1, type: select_yesno, name: CHE.rdt.1, label: "RDT again?", save: CHE.rdt}
  - {id: use, type: calculate, name: positive, label: P, calculate: '"CHE.rdt" is true'}
  - {id: e, type: end}
edges:
  - {source: s, target: q0}
  - {source: q0, target: q1}
  - {source: q1, target: use}
  - {source: use, target: e}
"""


def _load(text, tmp_path, code="t"):
    return YamlStrategy(None, code=code, display=code).execute([text], str(tmp_path))


def test_generic_flow_names_stay_distinct_nodes(tmp_path):
    page = get_container(_load(GENERIC_NAMES, tmp_path), "page")
    rhombi = [n for n in page.graph if str(n).startswith("r_")]
    assert sorted(rhombi) == ["r_r1", "r_r2"]
    assert nx.is_directed_acyclic_graph(page.graph)


def test_unroll_stops_when_the_graph_explodes():
    graph = nx.MultiDiGraph()
    nodes = {}
    for code in "abc":
        nodes[code] = TriccTask(code=code, system="default", display=code)
        graph.add_node(nodes[code].scv(), data=nodes[code])
    for src, dst in ("ab", "bc", "ca", "cb", "ba"):
        graph.add_edge(nodes[src].scv(), nodes[dst].scv())
    unroll_cycles(graph, nodes["a"], max_rounds=1000)
    assert graph.number_of_nodes() <= 400


def test_quoted_placeholder_is_not_quoted_twice():
    text = "'{{after}}' = 'yi_after_test'"
    assert render_placeholders(text, {"after": "yi_after_test"}, True) == "'yi_after_test' = 'yi_after_test'"
    assert render_placeholders("{{after}} = 'x'", {"after": "x"}, True) == "'x' = 'x'"


def test_typographic_minus_reads_as_minus():
    assert yaml_expr_to_cql('"WFL" <= (−3)') == '"WFL" <= (-3)'


def test_diagnosis_prefixes_wrap_the_concept():
    assert reference_to_scv("final.CHE.B23.DE101") == "CHE|final.B23.DE101"
    assert reference_to_scv("pre_final.CHE.B23.DE101") == "CHE|pre_final.B23.DE101"
    assert reference_to_scv("final.fever") == "final.fever"


def test_proposed_diagnoses_get_a_determine_diagnosis_segment(tmp_path):
    project = _load(DIAGNOSES, tmp_path)
    order = project.order
    assert order.index("history-and-physical") < order.index("determine-diagnosis") < order.index(
        "dispense-medications"
    )
    segment = project.segments["determine-diagnosis"][0]
    assert {"CHE|pre_final.pneumonia", "CHE|final.pneumonia", "tricc|tricc.manual.diag"} <= set(segment.graph)
    # the authored diagnosis is a gate on the confirmed one
    treat = get_container(project, "treat")
    anchor = treat.graph.nodes["CHE|anchor.pneumonia"]["data"]
    assert str(anchor.type) == "rhombus"


def test_diagnosis_flow_exports_a_valid_xlsform(tmp_path):
    project = _load(DIAGNOSES, tmp_path)
    UnlooopStrategy(project).execute()
    strategy = XLSFormStrategy(project, str(tmp_path), None)
    strategy.execute()  # raises when pyxform rejects the form
    rows = {str(n): r for n, r in zip(strategy.df_survey["name"], strategy.df_survey.to_dict("records"))}
    assert rows["pre_final_pneumonia"]["type"].startswith("select_one")
    assert "${pre_final_pneumonia}" in str(rows["final_pneumonia"]["calculation"])
    assert "${final_pneumonia}" in str(rows["treated"]["calculation"])


def test_save_makes_one_calculate_for_all_savers(tmp_path):
    project = _load(SAVES, tmp_path)
    UnlooopStrategy(project).execute()
    page = get_container(project, "page")
    calc = page.graph.nodes["CHE|rdt"]["data"]
    assert calc.expression.operator == TriccOperator.OR
    assert [r.reference[0].value for r in calc.expression.reference] == ["CHE|rdt.0", "CHE|rdt.1"]
    strategy = XLSFormStrategy(project, str(tmp_path), None)
    strategy.execute()
    assert "rdt" in set(strategy.df_survey["name"])


def test_fhirpath_math_case_and_coalesce():
    ser = FhirpathSerializer()
    w = TriccReference("weight")
    assert ser.serialize(TriccOperation(TriccOperator.DIVIDED, [w, TriccStatic(2)])).endswith("/ 2.0)")
    assert " * " in ser.serialize(TriccOperation(TriccOperator.MULTIPLIED, [w, TriccStatic(3)]))
    case = TriccOperation(TriccOperator.CASE, [[TriccOperation(TriccOperator.ISTRUE, [w]), TriccStatic(1)], TriccStatic(0)])
    assert ser.serialize(case).startswith("iif(")



AUTHORED_DIAGNOSIS = DIAGNOSES + """---
id: classify
title: Classify
process: determine-diagnosis
nodes:
  - {id: s, type: start}
  - {id: ok, type: select_yesno, name: classified, label: Classified by hand}
  - {id: e, type: end}
edges:
  - {source: s, target: ok}
  - {source: ok, target: e}
"""


def test_authored_determine_diagnosis_segment_is_used(tmp_path):
    """Q4 (migration/15): the generated segment is a default, as in oo execute_linked_process."""
    project = _load(AUTHORED_DIAGNOSIS, tmp_path)
    segments = project.segments["determine-diagnosis"]
    assert [s.code for s in segments] == ["classify"]
    assert not any("final.pneumonia" in scv for s in project.activities.values() for scv in s.graph)


OPTION_IDENTIFIERS = """
id: page
title: Page
process: main
nodes:
  - {id: s, type: start}
  - id: q
    type: select_multiple
    name: CHE.symptoms
    label: Symptoms
    options:
      - {id: o1, name: CHE.fever}
      - {id: o2, name: CHE.cough}
  - {id: k, type: select_one, name: CHE.kind, label: Kind, options: [{id: k1, name: CHE.dry}, {id: k2, name: wet}]}
  - {id: a, type: calculate, name: dry_cough, label: A, calculate: '"CHE.kind" = "CHE.dry" and "CHE.cough" in "CHE.symptoms"'}
  - {id: b, type: calculate, name: has_fever, label: B, calculate: '"CHE.fever" is true'}
  - {id: c, type: calculate, name: not_wet, label: C, calculate: '"CHE.kind" != "wet"'}
  - {id: e, type: end}
edges:
  - {source: s, target: q}
  - {source: q, target: k}
  - {source: k, target: a}
  - {source: a, target: b}
  - {source: b, target: c}
  - {source: c, target: e}
"""


def test_option_codes_written_as_identifiers(tmp_path):
    """Global 7e60c2d writes "Q" = "OPT" and "OPT" is true (oo process_reference step 3)."""
    project = _load(OPTION_IDENTIFIERS, tmp_path)
    UnlooopStrategy(project).execute()
    strategy = XLSFormStrategy(project, str(tmp_path), None)
    strategy.execute()  # raises when pyxform rejects ${dry} / ${fever}
    rows = dict(zip(strategy.df_survey["name"], strategy.df_survey["calculation"]))
    assert "'dry'" in rows["dry_cough"] and "selected(${symptoms}, 'cough')" in rows["dry_cough"]
    assert rows["has_fever"].startswith("selected(${symptoms}, 'fever')")
    assert "'wet'" in rows["not_wet"]


def test_page_never_shares_its_scv_with_a_node(tmp_path):
    """Q5 (migration/15): a calculate named like its page keeps its name; the page gets _page."""
    import os

    here = os.path.dirname(__file__)
    project = YamlStrategy(None, code="cv", display="cv").execute(
        [os.path.join(here, "data", "yaml", "content_version.yaml")], str(tmp_path)
    )
    page = next(iter(project.activities.values()))
    assert page.code == "content_version_page" and page.attributes["id"] == "content_version"
    calc = page.graph.nodes["content_version"]["data"]
    assert calc is not page and calc.expression is not None
    UnlooopStrategy(project).execute()
    strategy = XLSFormStrategy(project, str(tmp_path), None)
    strategy.execute()
    rows = dict(zip(strategy.df_survey["name"], strategy.df_survey["type"]))
    assert rows["content_version"] == "calculate"


def test_page_code_unchanged_without_clash(tmp_path):
    project = _load(SAVES, tmp_path)
    assert get_container(project, "page").code == "page"


SAVE_CALCULATES = """
id: page
title: Page
process: main
nodes:
  - {id: s, type: start}
  - {id: q, type: select_yesno, name: IN.cornea, label: "Cornea treated?"}
  - {id: c, type: calculate, name: CHE.cornea, label: Saved, calculate: '"IN.cornea" is true'}
  - {id: d, type: calculate, name: CHE.other, label: Other, calculate: '"CHE.cornea" is true'}
  - {id: e, type: end}
edges:
  - {source: s, target: q}
  - {source: q, target: c, value: continue}
  - {source: c, target: d}
  - {source: d, target: e}
"""


def test_one_code_in_two_systems_gets_two_export_names(tmp_path):
    """Global 7e60c2d save calculates: IN.X (question) and CHE.X (saved) were one field."""
    from tricc_og.builders.tricc_to_xls_form import PREFIXED_SYSTEMS

    project = _load(SAVE_CALCULATES, tmp_path)
    UnlooopStrategy(project).execute()
    assert PREFIXED_SYSTEMS == {"cornea": {"IN"}}
    strategy = XLSFormStrategy(project, str(tmp_path), None)
    strategy.execute()  # ODK Validate: no self-reading field
    rows = {r["name"]: r for r in strategy.df_survey.to_dict("records")}
    assert rows["IN_cornea"]["type"].startswith("select_one")
    assert "${IN_cornea}" in rows["cornea"]["calculation"]
    assert "${cornea}" in rows["other"]["calculation"]


def test_diagnosis_list_reads_through_a_coalesce():
    strategy = XLSFormStrategy.__new__(XLSFormStrategy)
    ref = TriccOperation(TriccOperator.COALESCE, [TriccReference("final.CHE.d1"), TriccReference("CHE|enc_final.d1")])
    out = strategy.tricc_operation_diagnosis_list(["coalesce(${final_d1}, ${enc_final_d1})"], [ref])
    assert out == "concat(if(coalesce(${final_d1}, ${enc_final_d1}) = 1, 'final.CHE.d1,', ''))"
