"""Calls bound in walk order: functions, decision tables, retrievals (migration/20).

Ported from tricc_oo ``tests/test_calculate_functions.py`` (binding steps, carry-over,
free-standing calculates, library functions) with the oo fixtures and the oo
``calculate_functions`` project. og binds in the transform, so the checks read the
transformed graph and ``project.attributes["data_needs"]``.
"""

import glob
import os

import pytest

from tricc_og.builders.decision_table import load_decision_tables
from tricc_og.builders.terminology import load_terminology
from tricc_og.models.base import TriccReference, TriccStatic
from tricc_og.models.operation import TriccOperation, TriccOperator
from tricc_og.models.project_config import TriccProjectConfig
from tricc_og.strategies.input.yaml import YamlStrategy
from tricc_og.strategies.transform.calls import load_libraries, parse_library, retrieval_read
from tricc_og.strategies.transform.unlooped import UnlooopStrategy

HERE = os.path.dirname(__file__)
PROJECT = os.path.join(HERE, "data", "projects", "calculate_functions")
YAML = os.path.join(HERE, "data", "yaml")


def load(*fixtures, tmp_path, libraries=True):
    config = TriccProjectConfig(retrieve_code_system="demo-retrieve")
    strategy = YamlStrategy(None, code="calls", display="calls")
    project = strategy.new_project(str(tmp_path))
    project.config = config
    load_terminology(project, sorted(glob.glob(os.path.join(PROJECT, "terminology", "*.json"))), None)
    load_decision_tables(project, sorted(glob.glob(os.path.join(PROJECT, "tables", "*.yaml"))), config)
    if libraries:
        load_libraries(project, sorted(glob.glob(os.path.join(PROJECT, "libraries", "*.cql"))))
    files = [f if os.path.isabs(f) else os.path.join(YAML, f) for f in fixtures]
    project = strategy.execute(files, str(tmp_path), project=project)
    UnlooopStrategy(project).execute()
    return project


def steps(project, calculate):
    return [
        (r["parameter"], r["step"], r["source"])
        for r in project.attributes["data_needs"]
        if r["calculate"] == calculate
    ]


def node(project, code):
    for container in project.implementations:
        for scv, data in container.graph.nodes(data=True):
            if getattr(data.get("data"), "code", None) == code:
                return data["data"]
    raise AssertionError(code)


def refs(expr):
    out = []
    if isinstance(expr, TriccReference):
        out.append(str(expr.value))
    elif isinstance(expr, TriccOperation):
        for r in expr.reference:
            out += refs(r)
    elif isinstance(expr, list):
        for r in expr:
            out += refs(r)
    return out


@pytest.fixture(scope="module")
def binding(tmp_path_factory):
    return load("call_binding_steps.yaml", tmp_path=tmp_path_factory.mktemp("binding"))


def test_passed_argument(binding):
    assert steps(binding, "a_passed") == [("x", "passed", "w_measured")]


def test_left_out_takes_the_earlier_call(binding):
    assert steps(binding, "b_earlier") == [("x", "earlier_call", "w_measured")]


def test_null_is_no_value_even_with_an_earlier_call(binding):
    assert steps(binding, "c_null") == [("x", "null", "TriccOperation:null()")]
    assert "w_measured" not in refs(node(binding, "c_null").expression)


def test_left_out_before_its_concept_takes_the_listed_retrieval(binding):
    assert steps(binding, "e_retrieval") == [("w", "retrieval", "#prev_weight")]
    assert "r_prev_weight" in refs(node(binding, "e_retrieval").expression)
    read = node(binding, "r_prev_weight")
    assert read.attributes["retrieval"]["code"] == "prev_weight"


def test_nothing_gives_no_value(binding):
    assert steps(binding, "f_none") == [("age", "none", None)]


def test_the_collected_concept_wins_over_an_earlier_call(binding):
    assert steps(binding, "g_passed") == [("w", "passed", "w_measured")]
    assert steps(binding, "h_form") == [("w", "form", "weight")]
    assert refs(node(binding, "h_form").expression) == ["weight", "weight"]


def test_calls_are_expanded(binding):
    for name in ("a_passed", "b_earlier", "e_retrieval", "h_form"):
        assert node(binding, name).expression.operator == TriccOperator.IFS, name


def test_carry_over_bare_concept_and_expression(tmp_path):
    project = load("call_carry_over.yaml", tmp_path=tmp_path)
    assert steps(project, "b_bare") == [("x", "earlier_call", "v")]
    # og: one node per concept in a segment, so the carried `v` reads that node (task 19)
    assert set(refs(node(project, "b_bare").expression)) == {"v"}
    assert steps(project, "d_expr")[0][:2] == ("age", "earlier_call")
    assert set(refs(node(project, "d_expr").expression)) == {"q"}


def test_free_standing_bound_at_first_reader_and_dropped_when_unread(tmp_path):
    project = load("call_free_standing.yaml", tmp_path=tmp_path)
    # read by the note after weight: weight is the form value
    assert steps(project, "fs_read") == [("w", "form", "weight")]
    # unread but recorded (a terminology concept): bound at the end
    assert steps(project, "fs_saved") == [("age", "none", None)]
    # unread and not recorded: dropped
    assert not steps(project, "fs_dropped")
    with pytest.raises(AssertionError):
        node(project, "fs_dropped")


def test_library_function_with_param_tags():
    text = open(os.path.join(PROJECT, "libraries", "functions.cql"), encoding="utf-8").read()
    (sig,) = parse_library(text).values()
    assert sig.name == "IsAdult" and sig.returns == "Boolean"
    assert sig.body.operator == TriccOperator.COALESCE
    age = sig.params[0]
    assert (age.name, age.fallback, age.retrievals) == ("age", "age_years", ["#age_years"])
    assert sig.params[1].fallback is None


def test_function_call_inlined_with_bound_parameters(tmp_path):
    activity = tmp_path / "fn.yaml"
    activity.write_text(
        "id: fn\ntitle: Fn\nprocess: main\nnodes:\n"
        "  - {id: s, type: start}\n"
        "  - {id: age, type: integer, name: age_estimated, label: Age}\n"
        "  - {id: a, type: calculate, name: is_adult, label: A, calculate: 'IsAdult(\"age_estimated\")'}\n"
        "  - {id: d, type: select_yesno, name: declared, label: D}\n"
        "  - {id: b, type: calculate, name: is_adult_2, label: B, calculate: 'IsAdult(Tuple{ declared: \"declared\" })'}\n"
        "  - {id: e, type: end}\n"
        "edges:\n  - {source: s, target: age}\n  - {source: age, target: a}\n"
        "  - {source: a, target: d}\n  - {source: d, target: b}\n  - {source: b, target: e}\n",
        encoding="utf-8",
    )
    project = load(str(activity), tmp_path=tmp_path)
    first = node(project, "is_adult").expression
    assert first.operator == TriccOperator.PARENTHESIS
    assert first.reference[0].operator == TriccOperator.COALESCE
    assert steps(project, "is_adult") == [("age", "passed", "age_estimated"), ("declared", "none", None)]
    # age left out in the second call: no age_years in the form → the earlier call's argument
    assert steps(project, "is_adult_2") == [
        ("age", "earlier_call", "age_estimated"), ("declared", "passed", "declared")
    ]
    assert set(refs(node(project, "is_adult_2").expression)) == {"age_estimated", "declared"}


def test_retrieve_forms():
    assert retrieval_read(TriccReference("#prev_weight")) == ("prev_weight", None, None, "dictionary")
    call = TriccOperation(TriccOperator.NATIVE, ["Retrieve", TriccStatic("weight"), TriccStatic("P3M")])
    assert retrieval_read(call) == ("weight", "P3M", None, "history")
    call = TriccOperation(TriccOperator.NATIVE, ["Retrieve", TriccStatic("w"), TriccStatic("encounter"), TriccStatic("date")])
    assert retrieval_read(call) == ("w", "encounter", "date", "encounter")


# ---------------------------------------------------------------- requires (#104)

REQUIRES = os.path.join(HERE, "data", "projects", "requires")


def test_requires_reads_the_encounter_first(tmp_path):
    from tricc_og.runner import build_project, find_config, load_project_config

    config = load_project_config(REQUIRES)
    consult = next(i for i in config.interventions if i.id == "consult")
    project = build_project(REQUIRES, config, consult, str(tmp_path))
    assert "weight" in project.attributes["required_concepts"]
    UnlooopStrategy(project).execute()
    low = node(project, "low_weight_note")
    # weight is measured again in consult: the encounter value until then
    assert low.applicability.reference[0].operator == TriccOperator.COALESCE
    assert refs(low.applicability) == ["weight", "enc_weight"]
    # muac (an activity prerequisite) is never collected: read from the encounter
    assert refs(node(project, "muac_note").applicability) == ["enc_muac"]
    assert node(project, "enc_weight").attributes["context"] == "encounter"


def test_requires_question_asked_again_inherits_the_encounter_value(tmp_path):
    """Q3 (migration/15): the re-asked question is a later version, pre-filled (oo inheritance)."""
    from tricc_og.runner import build_project, load_project_config
    from tricc_og.strategies.export.opensrp import OpenSRPStrategy
    from tricc_og.strategies.export.xlsform_cht import XLSFormCHTStrategy

    config = load_project_config(REQUIRES)
    consult = next(i for i in config.interventions if i.id == "consult")
    project = build_project(REQUIRES, config, consult, str(tmp_path))
    UnlooopStrategy(project).execute()
    weight = node(project, "weight")
    assert weight.attributes["inherit"] == [node(project, "enc_weight").scv()]
    strategy = XLSFormCHTStrategy(project, str(tmp_path), None)
    strategy.execute()
    rows = dict(zip(strategy.df_survey["name"], strategy.df_survey["calculation"]))
    assert rows["weight"] == "coalesce(., ${enc_weight})"
    fhir = OpenSRPStrategy(project, str(tmp_path / "fhir"), None)
    os.makedirs(tmp_path / "fhir", exist_ok=True)
    fhir.execute()
    text = "".join(
        open(os.path.join(root, f)).read()
        for root, _, files in os.walk(tmp_path / "fhir") for f in files if f.endswith(".json")
    )
    assert "sdc-questionnaire-initialExpression" in text and "enc_weight" in text


def test_requires_repeat_is_not_prefilled(tmp_path):
    """A repeat keeps reading COALESCE in expressions; the widget is not pre-filled."""
    from tricc_og.runner import build_project, load_project_config

    config = load_project_config(REQUIRES)
    consult = next(i for i in config.interventions if i.id == "consult")
    project = build_project(REQUIRES, config, consult, str(tmp_path))
    consult_page = next(a for a in project.activities.values() if "CHE|weight" in a.graph or any(
        getattr(d["data"], "code", None) == "weight" for _, d in a.graph.nodes(data=True)))
    weight = next(d["data"] for _, d in consult_page.graph.nodes(data=True) if getattr(d["data"], "code", None) == "weight")
    weight.attributes["repeat"] = 1
    UnlooopStrategy(project).execute()
    assert not node(project, "weight").attributes.get("inherit")
    assert refs(node(project, "low_weight_note").applicability) == ["weight", "enc_weight"]


def test_required_intervention_provides_final_diagnoses_and_options(tmp_path):
    from tricc_og.strategies.transform.requires import concepts_of_files, options_of_files

    path = tmp_path / "a.activity.yaml"
    path.write_text(
        "id: a\nprocess: main\nnodes:\n"
        "  - {id: q, type: select_one, name: CHE.fever_for, options: [{id: o1, name: CHE.more_7d}, {id: o2, name: less_7d}]}\n"
        "  - {id: d, type: proposed_diagnosis, name: CHE.B23.DE94}\n"
    )
    concepts = concepts_of_files([str(path)])
    assert {"CHE|fever_for", "CHE|B23.DE94", "CHE|final.B23.DE94"} <= concepts
    assert options_of_files([str(path)]) == {"CHE|fever_for": {"more_7d", "less_7d"}}


def test_requires_unknown_intervention_is_reported(caplog):
    from tricc_og.models.project_config import TriccInterventionConfig
    from tricc_og.runner import load_project_config
    from tricc_og.strategies.transform.requires import required_concepts

    config = load_project_config(REQUIRES)
    iv = TriccInterventionConfig(id="x", requires=["nope"])
    assert required_concepts(REQUIRES, config, iv) == set()
    assert "E_REQUIRES_UNKNOWN" in caplog.text


def test_project_functions_dictionary_and_library_linked(tmp_path):
    from tricc_og.runner import load_project_config, run_project

    folder = PROJECT
    result = run_project(folder, str(tmp_path), ["XLSFormCHTStrategy", "OpenSRPStrategy"])
    assert set(result.values()) == {"ok"}, result


def test_dictionary_function_body_and_linked_parameters(tmp_path):
    project = load("call_free_standing.yaml", tmp_path=tmp_path)
    functions = project.attributes["functions"]
    bmi, adult = functions["BMI"], functions["IsAdult"]
    assert bmi.source == "dictionary" and bmi.body.operator == TriccOperator.DIVIDED
    assert (bmi.params[0].fallback, bmi.params[0].retrievals) == ("weight", ["#last_weight"])
    # IsAdult: parameters in the dictionary, body and tags in the library
    assert adult.source.startswith("dictionary+") and adult.body is not None
    assert adult.params[0].fallback == "age_years"
