"""CHT / CHT-HF XLSForm export tests."""

import pytest

from tricc_og.models.operation import TriccOperation, TriccOperator
from tricc_og.strategies.export.xlsform_cht import XLSFormCHTStrategy
from tricc_og.strategies.export.xlsform_cht_hf import XLSFormCHTHFStrategy
from tricc_og.strategies.transform.unlooped import UnlooopStrategy
from tricc_og.tests.helpers import load_yaml_project


def _export_cht(project, tmp_path, cls=XLSFormCHTStrategy):
    UnlooopStrategy(project).execute()
    strategy = cls(project, str(tmp_path), None)
    strategy.execute()
    return strategy


def test_cht_prepends_inputs_and_version(tmp_path):
    project = load_yaml_project("basic_flow_with_calc.yaml")
    strategy = _export_cht(project, tmp_path)
    names = list(strategy.df_survey["name"].astype(str))
    assert names[0] == "inputs"
    assert "source" in names
    assert "contact_id" in names
    assert "contact" in names
    assert "sex" in names
    assert "patient_sex" in names
    assert names[-1] == "version"
    assert "age" in names
    version = strategy.df_survey[strategy.df_survey["name"] == "version"].iloc[0]
    assert "version()" in str(version["calculation"])


def test_cht_hf_skips_contact_sex(tmp_path):
    project = load_yaml_project("basic_flow_with_calc.yaml")
    strategy = _export_cht(project, tmp_path, cls=XLSFormCHTHFStrategy)
    names = list(strategy.df_survey["name"].astype(str))
    assert names[0] == "inputs"
    assert "contact_id" in names
    assert "sex" not in names
    assert "patient_sex" not in names
    assert names[-1] == "version"


def test_cht_hf_rejects_age_operators():
    project = load_yaml_project("basic_flow_with_calc.yaml")
    strategy = XLSFormCHTHFStrategy(project, "/tmp", None)
    op = TriccOperation(TriccOperator.AGE_YEAR, [])
    with pytest.raises(NotImplementedError):
        strategy.get_tricc_operation_expression(op)
