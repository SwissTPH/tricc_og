"""tricc.yaml project folders (migration/17; oo 20260907, 20260915, 20261008)."""

import logging
from pathlib import Path

import pytest
from pydantic import ValidationError

from tricc_og.models.project_config import TriccInterventionConfig, TriccProjectConfig
from tricc_og.runner import (
    build_project,
    load_project_config,
    project_files,
    resolve_globs,
    run_project,
)
from tricc_og.tests.helpers import get_container, get_node_by_code

PROJECTS = Path(__file__).resolve().parent / "data" / "projects"
CODES_ONLY = PROJECTS / "og_codes_only"


def _build(folder, intervention_id, tmp_path):
    config = load_project_config(str(folder))
    intervention = next(i for i in config.interventions if i.id == intervention_id)
    return build_project(str(folder), config, intervention, str(tmp_path / "media"))


def test_config_parsed():
    config = load_project_config(str(CODES_ONLY))
    assert config.input_strategy == "YamlStrategy"
    child, followup = config.interventions
    assert child.intervention_name() == "codes_child"
    assert followup.intervention_name() == "followup"  # name defaults to id
    assert child.starts()[0].on == "demand"
    start = followup.starts()[0]
    assert (start.on, start.intervention, start.due, start.window.after) == (
        "follow_up", "child", "3 d", "4 d"
    )
    assert config.default_language() == "en"


@pytest.mark.parametrize("key", ["kind", "applicability", "segment"])
def test_removed_intervention_keys_are_errors(key):
    with pytest.raises(ValidationError):
        TriccInterventionConfig(id="x", activity=[], **{key: "x"})


def test_unknown_start_trigger_is_an_error():
    with pytest.raises(ValidationError):
        TriccProjectConfig(interventions=[{"id": "x", "start": {"on": "never"}}])


def test_codes_only_texts_from_terminology(tmp_path):
    project = _build(CODES_ONLY, "child", tmp_path)
    common = get_container(project, "common")
    fever = next(
        d["data"] for _, d in common.graph.nodes(data=True)
        if d["data"].attributes.get("id") == "fever"
    )
    assert fever.display == "Does the child have fever?"
    assert fever.attributes.get("hint") == "Ask the caregiver"
    assert get_node_by_code(common, "age_in_months").display == "Age (months)"
    options = fever and next(
        d["data"] for _, d in common.graph.nodes(data=True)
        if d["data"].attributes.get("id") == "danger"
    ).attributes["value_set"]["compose"]["include"][0]["concept"]
    assert [o["display"] for o in options] == ["Lethargic", "Convulsions"]


def test_intervention_identity_and_shared_files(tmp_path):
    child = _build(CODES_ONLY, "child", tmp_path / "a")
    followup = _build(CODES_ONLY, "followup", tmp_path / "b")
    assert child.code == "codes_child" and child.form_name() == "codes_child"
    assert child.title == "Child"
    # the shared file is loaded by both interventions, each in its own project
    assert child.get_by_authored_id("common") is not None
    assert followup.get_by_authored_id("common") is not None
    assert followup.get_by_authored_id("child_only") is None


def test_tables_and_config_never_fed_to_the_input_strategy():
    config = load_project_config(str(CODES_ONLY))
    # the implicit intervention lists only top-level drawings, never tricc.yaml / tables
    assert project_files(str(CODES_ONLY), config, "YamlStrategy") == []
    assert resolve_globs(str(CODES_ONLY), ["activities/*"], (".yaml",))[0].endswith(
        "child.activity.yaml"
    )


def test_run_project_layout_and_form_name(tmp_path, caplog):
    caplog.set_level(logging.WARNING)
    results = run_project(str(CODES_ONLY), str(tmp_path), interventions=["child"])
    assert results == {("XLSFormStrategy", "child"): "ok"}, results
    out = tmp_path / "XLSFormStrategy" / "child"
    assert (out / "codes_child.xlsx").exists()
    assert "form_id legacy_form ignored" in caplog.text


def test_oo_requires_project_loads(tmp_path):
    project = _build(PROJECTS / "requires", "consult", tmp_path)
    assert project.terminology["muac"]["display"] == "MUAC (mm)"
    assert project.get_by_authored_id("consult") is not None
