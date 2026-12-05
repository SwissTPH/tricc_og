"""FHIR Questionnaire export from YAML-authored NetworkX graphs."""

import json

from tricc_og.strategies.export.fhir_form import FHIRStrategy
from tricc_og.strategies.transform.unlooped import UnlooopStrategy
from tricc_og.tests.helpers import load_yaml_project


def _export(project, tmp_path):
    UnlooopStrategy(project).execute()
    strategy = FHIRStrategy(project, str(tmp_path))
    strategy.execute()
    return strategy


def test_basic_flow_questionnaire(tmp_path):
    project = load_yaml_project("basic_flow_with_calc.yaml")
    strategy = _export(project, tmp_path)
    assert strategy.questionnaires
    q = next(iter(strategy.questionnaires.values()))
    assert q["resourceType"] == "Questionnaire"
    items = {i["linkId"]: i for i in q["item"]}
    assert "age" in items
    assert items["age"]["type"] == "integer"
    assert "is_adult" in items
    calc = items["is_adult"]
    assert calc["type"] == "string"
    extensions = calc.get("extension") or []
    urls = {e["url"] for e in extensions}
    assert any("calculatedExpression" in u for u in urls)
    expr = next(e["valueExpression"]["expression"] for e in extensions if "calculatedExpression" in e["url"])
    assert ">=" in expr
    files = list(tmp_path.glob("Questionnaire-*.json"))
    assert files
    loaded = json.loads(files[0].read_text())
    assert loaded["resourceType"] == "Questionnaire"


def test_opensrp_writes_plandefinition(tmp_path):
    from tricc_og.strategies.export.opensrp import (
        AVAILABLE_CARE_NAMED_EVENT,
        OpenSRPStrategy,
    )

    project = load_yaml_project("basic_flow_with_calc.yaml")
    UnlooopStrategy(project).execute()
    strategy = OpenSRPStrategy(project, str(tmp_path))
    strategy.execute()
    pd_files = list(tmp_path.glob("**/plan-definition/PlanDefinition-*.json"))
    assert pd_files
    pd = json.loads(pd_files[0].read_text())
    assert pd["resourceType"] == "PlanDefinition"
    wrapper = pd["action"][0]
    names = [t["name"] for t in wrapper.get("trigger", [])]
    assert AVAILABLE_CARE_NAMED_EVENT in names
    children = wrapper.get("action") or []
    assert children
    assert "Questionnaire/" in (children[0].get("definitionCanonical") or "")
    ext_urls = [e.get("url") for e in children[0].get("extension") or []]
    assert any(u.endswith("tricc-process") for u in ext_urls)
    assert any(u.endswith("tricc-process-order") for u in ext_urls)
    assert (tmp_path / project.code / "Composition.json").exists()
    q_files = list((tmp_path / project.code / "questionnaire").glob("Questionnaire-*.json"))
    assert q_files
    q = json.loads(q_files[0].read_text())
    q_ext = [e.get("url") for e in q.get("extension") or []]
    assert any("planDefinitions" in (u or "") for u in q_ext)
    tags = (q.get("meta") or {}).get("tag") or []
    assert any(t.get("system") == "https://smartregister.org/app-id" for t in tags)
    assert (tmp_path / project.code / "contract" / "related-person-contract.json").exists()
    sm_files = list((tmp_path / project.code / "structure-map").glob("StructureMap-*.json"))
    assert sm_files
    sm = json.loads(sm_files[0].read_text())
    assert sm["resourceType"] == "StructureMap"
    fml_files = list((tmp_path / project.code / "structure-map").glob("*.map"))
    assert fml_files
    fml = fml_files[0].read_text()
    assert "group extract(" in fml
    assert "age" in fml
    assert "is_adult" not in fml
    q_sm = [e.get("valueCanonical") for e in q.get("extension") or [] if e.get("valueCanonical")]
    assert sm["url"] in q_sm
    composition = json.loads((tmp_path / project.code / "Composition.json").read_text())
    titles = [s["title"] for s in composition.get("section") or []]
    assert "PlanDefinitions" in titles
    assert "Questionnaires" in titles
    assert "StructureMaps" in titles
    sm_refs = [
        e["reference"]
        for s in composition["section"]
        if s["title"] == "StructureMaps"
        for e in s.get("entry") or []
    ]
    assert any(sm["id"] in ref for ref in sm_refs)


def test_select_answer_options(tmp_path):
    project = load_yaml_project("select_with_options.yaml")
    strategy = _export(project, tmp_path)
    q = next(iter(strategy.questionnaires.values()))
    items = {i["linkId"]: i for i in q["item"]}
    fever = items["fever"]
    assert fever["type"] == "choice"
    codes = {o["valueCoding"]["code"] for o in fever["answerOption"]}
    assert "yes" in codes and "no" in codes
