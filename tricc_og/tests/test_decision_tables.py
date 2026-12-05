"""Decision tables (migration/18; oo feature/20261123-decision-tables, -dmn-named-overrides)."""

from pathlib import Path

import pandas as pd
import pytest

from tricc_og.builders.cql_to_operation import transform_cql_to_operation
from tricc_og.builders.decision_table import (
    BUILTIN_ALIASES,
    DecisionTableError,
    FunctionAlias,
    cell_matches,
    decode_table,
    expand_table_calls,
    parse_cell,
)
from tricc_og.models.base import TriccReference, TriccStatic
from tricc_og.models.operation import TriccOperator
from tricc_og.runner import run_project

PROJECT = Path(__file__).resolve().parent / "data" / "projects" / "decision_tables"

DIAZEPAM = decode_table({
    "id": "diazepam", "hit_policy": "first",
    "inputs": [{"name": "weight", "concept": "weight", "type": "decimal"},
               {"name": "age", "concept": "age_in_months", "type": "integer"}],
    "outputs": [{"name": "dose", "type": "string"}, {"name": "ml", "type": "decimal"}],
    "rules": [[">= 20", "-", "2.5", "2.5"], ["[3..20)", "-", "1", "1"], ["-", ">= 36", "1.7", "1.7"]],
})
TABLES = {"diazepam": DIAZEPAM}
ALIASES = {**BUILTIN_ALIASES, "Dose": FunctionAlias("DMNFirst", ["weight", "table"])}


def _expand(cql):
    return expand_table_calls(transform_cql_to_operation(cql), TABLES, ALIASES)


@pytest.mark.parametrize("cell,value,expected", [
    ("-", None, True), ("null", None, True), ("not(null)", 3, True), ("not(null)", None, False),
    (">= 20", 20, True), ("< 5", 5, False), ("[3..6)", 3, True), ("[3..6)", 6, False),
    ("(3..6]", 6, True), ("1, 2, [5..9]", 7, True), ('"rash"', "rash", True), ("true", True, True),
])
def test_cells(cell, value, expected):
    assert cell_matches(parse_cell(cell, "decimal" if not isinstance(value, (str, bool)) else "string"), value) is expected


def test_bad_numeric_cell():
    with pytest.raises(DecisionTableError):
        parse_cell("heavy", "decimal")


def test_row_width_is_checked():
    with pytest.raises(DecisionTableError):
        decode_table({"id": "t", "inputs": ["a"], "outputs": ["b"], "rules": [["1"]]})


def test_positional_call_is_ifs_and_integer_column_floored():
    op = _expand('DMN(\'diazepam\', "w", "a")')
    assert op.operator == TriccOperator.IFS
    assert op.reference[0][1] == TriccStatic("2.5")
    last_condition = op.reference[2][0]
    assert last_condition.reference[0].operator == TriccOperator.FLOOR


def test_output_by_name_and_left_out_input_from_concept():
    op = _expand("DMN('diazepam.ml')")
    assert op.reference[0][1] == TriccStatic(2.5)  # decimal output
    refs = {r.value for r in op.reference[0][0].reference if isinstance(r, TriccReference)}
    assert refs == {"weight"}


def test_static_arguments_fold():
    assert _expand("DMN('diazepam', 25, 0)") == TriccStatic("2.5")
    # weight 10 matches row 2 whatever the age: no condition left
    assert _expand("DMN('diazepam', 10, \"a\")") == TriccStatic("1")


def test_named_override_null_drops_the_input():
    op = _expand("DMN('diazepam', Tuple{ weight: null })")
    # weight null: rows 1-2 cannot match, only the age row is left
    assert op.operator == TriccOperator.IFS and len(op.reference) == 1
    assert op.reference[0][1] == TriccStatic("1.7")


def test_list_and_aliases():
    assert _expand("DMNList('diazepam')").operator == TriccOperator.LIST_IF
    assert _expand('DrugDosage(\'diazepam\', "age", "w")').operator == TriccOperator.IFS
    assert _expand('Dose("w", \'diazepam\')').operator == TriccOperator.IFS


@pytest.mark.parametrize("cql,code", [
    ("DMN('nope', 1)", "E_DMN_TABLE_UNKNOWN"),
    ("DMN('diazepam.x')", "E_DMN_TABLE_UNKNOWN"),
    ("DMN('diazepam', Tuple{ height: 1 })", "E_CALL_ARG_UNKNOWN"),
    ("DMN('diazepam', 1, Tuple{ weight: 2 })", "E_CALL_ARG_TWICE"),
    ('DMN("weight", 1)', "E_DMN_TABLE_NOT_STATIC"),
])
def test_call_errors(cql, code):
    with pytest.raises(DecisionTableError) as err:
        _expand(cql)
    assert err.value.code == code


def test_oo_project_exports(tmp_path):
    results = run_project(str(PROJECT), str(tmp_path), ["XLSFormStrategy"])
    assert results == {("XLSFormStrategy", "dosing"): "ok"}, results
    survey = pd.read_excel(tmp_path / "XLSFormStrategy" / "dosing" / "dosing.xlsx", sheet_name="survey")
    calc = dict(zip(survey["name"], survey["calculation"]))
    for name in ("dose", "legacy_dose", "alias_dose", "dose_by_age"):
        assert str(calc[name]).startswith("if("), name
        assert "DMN" not in str(calc[name]) and "DrugDosage" not in str(calc[name])
    assert str(calc["doses"]).startswith("normalize-space(concat(")
    assert "int(${age_in_months})" in str(calc["dose_by_age"])
    assert "${weight}" not in str(calc["dose_by_age"])


def test_fhir_serializers_handle_expansions():
    from tricc_og.strategies.export.operation_serializers import CqlSerializer, FhirpathSerializer

    for cql in ('DMN(\'diazepam\', "w", "a")', "DMNList('diazepam')"):
        op = _expand(cql)
        assert "if" in CqlSerializer().serialize(op)
        assert "iif(" in FhirpathSerializer().serialize(op)


def test_builtin_who_tables():
    """oo fix/20261203-dmn-builtin-zscore: the WHO LMS tables ship with og."""
    from tricc_og.builders.anthro import builtin_table
    from tricc_og.builders.decision_table import resolve_table

    wfa = builtin_table("wfa")
    assert [c.name for c in wfa.outputs] == ["l", "m", "s"] and wfa.rules[0][:2] == ['"male"', "[0..1)"]
    assert builtin_table("hfa").id == "lhfa" and builtin_table("nope") is None
    project_table = object()
    assert resolve_table("wfa", {"wfa": project_table}) is project_table
    assert resolve_table("wfl", {}).id == "wfl"


def test_zscore_exports_valid_xlsform(tmp_path):
    from tricc_og.strategies.export.xls_form import XLSFormStrategy
    from tricc_og.strategies.input.yaml import YamlStrategy
    from tricc_og.strategies.transform.unlooped import UnlooopStrategy

    text = """
id: page
title: Page
process: main
nodes:
  - {id: s, type: start}
  - {id: sex, type: select_one, name: sex, label: Sex, options: [{id: m, name: male}, {id: f, name: female}]}
  - {id: age, type: integer, name: age_days, label: Age (days)}
  - {id: w, type: decimal, name: weight, label: Weight}
  - {id: z, type: calculate, name: wfa, label: WFA, calculate: 'Zscore(''wfa'', "sex", "age_days", "weight")'}
  - {id: e, type: end}
edges:
  - {source: s, target: sex}
  - {source: sex, target: age}
  - {source: age, target: w}
  - {source: w, target: z}
  - {source: z, target: e}
"""
    project = YamlStrategy(None, code="z", display="z").execute([text], str(tmp_path))
    UnlooopStrategy(project).execute()
    strategy = XLSFormStrategy(project, str(tmp_path), None)
    strategy.execute()  # pyxform + ODK Validate
    calc = dict(zip(strategy.df_survey["name"], strategy.df_survey["calculation"]))["wfa"]
    assert calc.count("pow(") == 1 and "instance('wfa')/root/item[sex=${sex}" in calc
    assert "(${weight} div number(" in calc or "(coalesce(${weight}" in calc
