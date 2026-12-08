"""Export fixes ported from tricc_oo (migration/21)."""

import logging
import os

from tricc_og.builders.cql_to_operation import transform_cql_to_operation
from tricc_og.builders.tricc_to_xls_form import xpath_literal
from tricc_og.models.base import TriccReference, TriccStatic
from tricc_og.models.lang import SingletonLangClass
from tricc_og.models.operation import TriccOperation, TriccOperator
from tricc_og.strategies.export.operation_serializers import FhirpathSerializer
from tricc_og.strategies.export.xls_form import XLSFormStrategy
from tricc_og.strategies.transform.unlooped import UnlooopStrategy
from tricc_og.tests.helpers import load_yaml_project

HERE = os.path.dirname(__file__)


def _parse(text):
    logging.disable(logging.CRITICAL)
    try:
        return transform_cql_to_operation(text)
    finally:
        logging.disable(logging.NOTSET)


def test_xpath_literal_quotes_any_text():
    assert xpath_literal("abc") == "'abc'"
    assert xpath_literal("it's") == '"it\'s"'
    assert xpath_literal("it's \"q\"") == "concat('it', \"'\", 's \"q\"')"


def test_lang_singleton_keeps_its_messages():
    lang = SingletonLangClass()
    lang.po_file.append(__import__("polib").POEntry(msgid="kept-message"))
    assert any(e.msgid == "kept-message" for e in SingletonLangClass().po_file)


def test_content_version_in_both_languages():
    op = _parse("GetContentVersion()")
    assert FhirpathSerializer().serialize(op) == "%questionnaire.version"
    strategy = XLSFormStrategy.__new__(XLSFormStrategy)
    assert strategy.tricc_operation_native(["GetContentVersion"], op.reference) == "${version}"


def test_yes_no_answers_are_boolean_literals_in_fhirpath():
    out = FhirpathSerializer().serialize(_parse("\"cough\" = 'yes'"))
    assert out.endswith("= true")
    out = FhirpathSerializer().serialize(_parse("\"cough\" != 'no'"))
    assert out.endswith("!= false")


def test_get_repeated_value_reads_the_repeat_item():
    op = TriccOperation(TriccOperator.GET_REPEATED_VALUE, [TriccReference("weight"), TriccStatic(2)])
    assert "linkId='weight_Rr_2'" in FhirpathSerializer().serialize(op)


def test_repeat_is_a_repeat_not_an_instance(tmp_path):
    project = load_yaml_project("repeat_value_reference.yaml")
    UnlooopStrategy(project).execute()
    strategy = XLSFormStrategy(project, str(tmp_path), None)
    strategy.execute()  # validates: weight_Rr_2 exists
    names = set(strategy.df_survey["name"])
    assert {"weight", "weight_Rr_2"} <= names


def test_get_repeated_value_through_opensrp(tmp_path):
    """migration/04: GetRepeatedValue reads the item of that repeat in the OpenSRP package."""
    import json

    from tricc_og.strategies.export.opensrp import OpenSRPStrategy

    project = load_yaml_project("repeat_value_reference.yaml")
    UnlooopStrategy(project).execute()
    OpenSRPStrategy(project, str(tmp_path), None).execute()
    items = {}
    for root, _, files in os.walk(tmp_path):
        for name in files:
            if name.startswith("Questionnaire") and name.endswith(".json"):
                for item in json.load(open(os.path.join(root, name)))["item"]:
                    items[item["linkId"]] = item
    assert {"weight", "weight_Rr_2", "weight_delta"} <= set(items)
    calculated = [
        e["valueExpression"]["expression"] for e in items["weight_delta"]["extension"]
        if e["url"].endswith("calculatedExpression")
    ]
    assert calculated == [
        "%resource.repeat(item).where(linkId='weight_Rr_2').answer.value"
        " - %resource.repeat(item).where(linkId='weight').answer.value"
    ]


def test_page_params_render_from_intervention_args(tmp_path):
    from tricc_og.runner import run_project

    result = run_project(os.path.join(HERE, "data", "projects", "block_params"), str(tmp_path),
                         ["XLSFormCHTStrategy"])
    assert set(result.values()) == {"ok"}, result


def test_questionnaire_of_empty_groups_is_empty():
    from tricc_og.strategies.export.opensrp import OpenSRPStrategy

    empty = {"item": [{"type": "group", "item": [{"type": "group", "item": []}]}]}
    assert OpenSRPStrategy.is_questionnaire_empty(empty)
    assert not OpenSRPStrategy.is_questionnaire_empty({"item": [{"type": "group", "item": [{"type": "string"}]}]})
