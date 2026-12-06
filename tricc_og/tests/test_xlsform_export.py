"""XLSForm export from YAML-authored NetworkX graphs."""

from tricc_og.strategies.export.xls_form import XLSFormStrategy
from tricc_og.strategies.transform.unlooped import UnlooopStrategy
from tricc_og.tests.helpers import load_yaml_project


def _export(project, tmp_path):
    UnlooopStrategy(project).execute()
    strategy = XLSFormStrategy(project, str(tmp_path), None)
    strategy.execute()
    return strategy


def test_basic_flow_xlsform(tmp_path):
    project = load_yaml_project("basic_flow_with_calc.yaml")
    strategy = _export(project, tmp_path)
    survey = strategy.df_survey
    names = [str(n) for n in survey["name"]]
    types = [str(t) for t in survey["type"]]
    assert "age" in names
    assert "is_adult" in names
    age = survey[survey["name"] == "age"].iloc[0]
    assert str(age["type"]).startswith("integer")
    calc = survey[survey["name"] == "is_adult"].iloc[0]
    assert calc["type"] == "calculate"
    assert ">=" in str(calc["calculation"])
    assert "age" in str(calc["calculation"])
    assert names.index("age") < names.index("is_adult")
    end_idxs = [i for i, t in enumerate(types) if t == "end group"]
    calc_i = names.index("is_adult")
    if end_idxs:
        assert calc_i > end_idxs[-1]
    if "version" in names:
        assert names[-1] == "version"
        assert calc_i < names.index("version")
    import pandas as pd
    xlsx = list(tmp_path.glob("*.xlsx"))
    assert xlsx
    file_names = list(pd.read_excel(xlsx[0], sheet_name="survey")["name"].astype(str))
    assert "is_adult" in file_names
    assert "age" in file_names
    import re
    for n in names:
        assert re.fullmatch(r"[0-9A-Za-z_]+", n), n


def test_xlsform_creates_missing_output_folder(tmp_path):
    project = load_yaml_project("basic_flow_with_calc.yaml")
    out = tmp_path / "nested" / "xls_out"
    assert not out.exists()
    _export(project, out)
    assert out.is_dir()
    assert list(out.glob("*.xlsx"))


def test_select_options_choices(tmp_path):
    project = load_yaml_project("select_with_options.yaml")
    strategy = _export(project, tmp_path)
    survey = strategy.df_survey
    fever = survey[survey["name"] == "fever"].iloc[0]
    assert "select_one" in str(fever["type"])
    choices = strategy.df_choice
    assert not choices.empty
    values = set(str(v) for v in choices["value"])
    assert "yes" in values and "no" in values


def test_sibling_order_xlsform(tmp_path):
    project = load_yaml_project("sibling_order.yaml")
    strategy = _export(project, tmp_path)
    names = list(strategy.df_survey["name"])
    assert names.index("first_question") < names.index("later_question")


def test_xlsform_uses_export_name_and_relevance(tmp_path):
    project = load_yaml_project("minimal_decision.yaml")
    strategy = _export(project, tmp_path)
    survey = strategy.df_survey
    names = [str(n) for n in survey["name"]]
    assert "has_symptom" in names
    assert "note_positive" in names
    assert "note_negative" in names
    pos = survey[survey["name"] == "note_positive"].iloc[0]
    neg = survey[survey["name"] == "note_negative"].iloc[0]
    assert str(pos["relevance"]).strip() not in ("", "nan", "None")
    assert str(neg["relevance"]).strip() not in ("", "nan", "None")
    assert "${has_symptom}" in str(pos["relevance"])
    assert "not(" in str(neg["relevance"]) or "=" in str(neg["relevance"])
    assert "${has_symptom}" in str(neg["relevance"])


def test_xlsform_one_file_for_multiple_containers(tmp_path):
    project = load_yaml_project("basic_flow_with_calc.yaml", code="combined")
    other = load_yaml_project("select_with_options.yaml", code="other")
    UnlooopStrategy(project).execute()
    UnlooopStrategy(other).execute()
    for impl in other.implementations:
        project.implementations.add(impl)
    strategy = XLSFormStrategy(project, str(tmp_path), None)
    strategy.execute()
    files = list(tmp_path.glob("*.xlsx"))
    assert len(files) == 1
    names = [str(n) for n in strategy.df_survey["name"]]
    assert "age" in names
    assert "fever" in names
    assert names.count("begin group") >= 1 or any("begin group" in str(t) for t in strategy.df_survey["type"])


def test_walk_injects_isolated_calculates():
    from networkx import MultiDiGraph

    from tricc_og.models.base import TriccRefMixin, TriccSequence, TriccTask
    from tricc_og.models.ordered_set import OrderedSet
    from tricc_og.models.tricc import TriccNodeType
    from tricc_og.visitors.tricc_project import walktrhough_tricc_processed_stached

    start = TriccSequence(code="start", system="t", type="start")
    calc = TriccTask(code="paracetamol_oral", system="t")
    calc.display_type = TriccRefMixin(system="tricc_type", code=str(TriccNodeType.calculate))
    child = TriccTask(code="paracetamol_oral_vol", system="t")
    child.display_type = TriccRefMixin(system="tricc_type", code=str(TriccNodeType.calculate))
    G = MultiDiGraph()
    G.add_node(start.scv(), data=start)
    G.add_node(calc.scv(), data=calc)
    G.add_node(child.scv(), data=child)
    G.add_edge(calc.scv(), child.scv())
    seen = []

    def cb(G, node, processed_nodes, df_survey, df_choices, **kwargs):
        seen.append(getattr(node, "code", None))
        return True

    processed = OrderedSet()
    stashed = OrderedSet()
    walktrhough_tricc_processed_stached(
        G, start.scv(), cb, processed, stashed, None
    )
    leftover = [n for n in G.nodes() if n not in processed]
    assert "paracetamol_oral" in seen
    assert "paracetamol_oral_vol" in seen
    assert leftover == []


def test_this_becomes_dot_and_references_have_braces():
    from tricc_og.builders.tricc_to_xls_form import get_export_name
    from tricc_og.models.base import TriccReference, TriccStatic
    from tricc_og.models.operation import TriccOperation, TriccOperator
    from tricc_og.strategies.export.xls_form import XLSFormStrategy

    assert get_export_name("$this") == "."
    assert get_export_name(TriccStatic("$this")) == "."
    assert get_export_name(TriccReference("$this")) == "."
    strategy = XLSFormStrategy(None, ".", None)
    assert strategy.get_tricc_operation_operand("$this") == "."
    assert strategy.get_tricc_operation_operand(TriccStatic("$this")) == "."
    assert strategy.get_tricc_operation_operand(TriccReference("age")) == "${age}"
    expr = TriccOperation(TriccOperator.MORE, [TriccReference("age"), TriccStatic(5)])
    serialized = strategy.get_tricc_operation_expression(expr)
    assert "${age}" in serialized
    this_eq = TriccOperation(TriccOperator.EQUAL, [TriccStatic("$this"), TriccStatic(1)])
    assert strategy.get_tricc_operation_expression(this_eq).startswith(".=")


def test_xlsform_calculate_uses_braced_reference(tmp_path):
    project = load_yaml_project("basic_flow_with_calc.yaml")
    strategy = _export(project, tmp_path)
    calc = strategy.df_survey[strategy.df_survey["name"] == "is_adult"].iloc[0]
    assert "${age}" in str(calc["calculation"])


def test_xlsform_not_available(tmp_path):
    project = load_yaml_project("not_available.yaml")
    strategy = _export(project, tmp_path)
    survey = strategy.df_survey
    na = survey[survey["name"] == "weight_na"].iloc[0]
    assert str(na["type"]).startswith("select_one")
    choices = strategy.df_choice
    assert "1" in set(str(v) for v in choices["value"])
    note = survey[survey["name"] == "note_na"].iloc[0]
    rel = str(note["relevance"])
    assert "selected(" in rel
    assert "${weight_na}" in rel


def _blank(value):
    return str(value).strip() in ("", "nan", "None", "<NA>")


def test_calculate_rows_always_have_a_calculation(tmp_path):
    """XLSForm rejects an empty calculation, so a bare marker stores 1."""
    project = load_yaml_project("basic_flow_with_calc.yaml")
    strategy = _export(project, tmp_path)
    survey = strategy.df_survey
    calculates = survey[survey["type"].map(lambda t: str(t).strip() == "calculate")]
    assert not calculates.empty
    for _, row in calculates.iterrows():
        assert not _blank(row["calculation"]), row["name"]


def test_marker_node_stores_one_and_keeps_its_path_as_relevance():
    from networkx import MultiDiGraph

    from tricc_og.builders.tricc_to_xls_form import add_reached_marker, empty_survey_df
    from tricc_og.models.base import TriccRefMixin, TriccTask
    from tricc_og.models.ordered_set import OrderedSet
    from tricc_og.strategies.export.xls_form import XLSFormStrategy

    node = TriccTask(code="marker", system="t")
    node.display_type = TriccRefMixin(system="tricc_type", code="calculate")
    graph = MultiDiGraph()
    graph.add_node(node.scv(), data=node)
    df = empty_survey_df()
    calculates = empty_survey_df()
    add_reached_marker(
        graph, node, OrderedSet(), XLSFormStrategy(None, ".", None), df,
        df_calculate=calculates,
    )
    # the marker belongs at the root, not in the group being walked
    assert len(df) == 0
    assert len(calculates) == 1
    assert str(calculates.iloc[0]["type"]) == "calculate"
    assert str(calculates.iloc[0]["calculation"]) == "1"


def test_group_name_does_not_collide_with_its_container_calculate(tmp_path):
    project = load_yaml_project("minimal_decision.yaml")
    strategy = _export(project, tmp_path)
    survey = strategy.df_survey
    types = survey["type"].map(lambda t: str(t).strip())
    names = survey["name"].map(lambda n: str(n).strip())
    groups = set(names[types == "begin group"])
    assert groups
    for group in groups:
        assert group.endswith("_grp")
        assert list(names[types == "end group"]).count(group) == 1
    others = list(names[~types.isin(["begin group", "end group"])])
    assert not (groups & set(others))


def test_every_reference_resolves_to_a_survey_field(tmp_path):
    import re

    project = load_yaml_project("minimal_decision.yaml")
    strategy = _export(project, tmp_path)
    survey = strategy.df_survey
    types = survey["type"].map(lambda t: str(t).strip())
    defined = {
        str(n).strip()
        for n, t in zip(survey["name"], types)
        if not _blank(n) and not t.startswith("end ")
    }
    for column in ("relevance", "calculation", "constraint"):
        for value in survey[column]:
            for ref in re.findall(r"\$\{([^}]+)\}", "" if _blank(value) else str(value)):
                assert ref in defined, f"{column} references undefined ${{{ref}}}"


def test_survey_names_are_unique(tmp_path):
    from collections import Counter

    project = load_yaml_project("minimal_decision.yaml")
    strategy = _export(project, tmp_path)
    survey = strategy.df_survey
    types = survey["type"].map(lambda t: str(t).strip())
    counts = Counter(
        str(n).strip()
        for n, t in zip(survey["name"], types)
        if not _blank(n) and not t.startswith("end ")
    )
    assert [name for name, count in counts.items() if count > 1] == []


def test_duplicate_rows_merge_with_or_ed_relevance():
    import pandas as pd

    from tricc_og.builders.tricc_to_xls_form import empty_survey_df, survey_row
    from tricc_og.strategies.export.xls_form import XLSFormStrategy

    df = empty_survey_df()
    df.loc[len(df)] = survey_row(type="integer", name="age", relevance="${a}=1")
    df.loc[len(df)] = survey_row(type="integer", name="age", relevance="${b}=1")
    df.loc[len(df)] = survey_row(type="integer", name="weight", relevance="${c}=1")
    merged = XLSFormStrategy(None, ".", None)._merge_duplicate_rows(df)
    assert list(merged["name"]) == ["age", "weight"]
    relevance = str(merged.iloc[0]["relevance"])
    assert "${a}=1" in relevance and "${b}=1" in relevance and " or " in relevance
    assert str(merged.iloc[1]["relevance"]) == "${c}=1"


def test_duplicate_rows_merge_drops_relevance_when_one_is_unconditional():
    from tricc_og.builders.tricc_to_xls_form import empty_survey_df, survey_row
    from tricc_og.strategies.export.xls_form import XLSFormStrategy

    df = empty_survey_df()
    df.loc[len(df)] = survey_row(type="integer", name="age", relevance="${a}=1")
    df.loc[len(df)] = survey_row(type="integer", name="age", relevance="")
    merged = XLSFormStrategy(None, ".", None)._merge_duplicate_rows(df)
    assert len(merged) == 1
    assert _blank(merged.iloc[0]["relevance"])


def test_label_references_survive_authoring_markup():
    from tricc_og.builders.tricc_to_xls_form import empty_survey_df, survey_row
    from tricc_og.strategies.export.xls_form import XLSFormStrategy

    df = empty_survey_df()
    # the field is built from the code, the authored reference keeps the system
    df.loc[len(df)] = survey_row(type="calculate", name="drops_vol", calculation="1")
    df.loc[len(df)] = survey_row(
        type="note",
        name="note",
        label='Give ${</span><span style="x">etat.drops.vol</span>} ml',
    )
    repaired = XLSFormStrategy(None, ".", None)._repair_label_references(df)
    label = str(repaired.iloc[1]["label"])
    assert "${drops_vol}" in label
    assert "<span" not in label.split("${")[1].split("}")[0]


def test_label_reference_to_an_unknown_field_degrades_to_text():
    from tricc_og.builders.tricc_to_xls_form import empty_survey_df, survey_row
    from tricc_og.strategies.export.xls_form import XLSFormStrategy

    df = empty_survey_df()
    df.loc[len(df)] = survey_row(type="note", name="note", label="Give ${nowhere} ml")
    repaired = XLSFormStrategy(None, ".", None)._repair_label_references(df)
    assert str(repaired.iloc[0]["label"]) == "Give nowhere ml"


def test_coverage_report_lists_concepts_and_nodes(tmp_path):
    import pandas as pd

    project = load_yaml_project("minimal_decision.yaml")
    _export(project, tmp_path)
    reports = list(tmp_path.glob("*_coverage.csv"))
    assert len(reports) == 1
    report = pd.read_csv(reports[0])
    assert set(report["kind"]) <= {
        "concept", "node", "duplicate_name", "dangling_reference"
    }
    assert "concept" in set(report["kind"])
    assert "node" in set(report["kind"])
    assert report[report["kind"] == "dangling_reference"].empty
    assert report[report["kind"] == "duplicate_name"].empty
    assert "has_symptom" in set(report[report["kind"] == "concept"]["export_name"])


def test_yesno_select_gets_a_choice_list(tmp_path):
    project = load_yaml_project("minimal_decision.yaml")
    strategy = _export(project, tmp_path)
    survey = strategy.df_survey
    question = survey[survey["name"] == "has_symptom"].iloc[0]
    odk_type = str(question["type"]).strip()
    assert odk_type.startswith("select_one ")
    list_name = odk_type.split(" ", 1)[1]
    assert list_name in set(str(v) for v in strategy.df_choice["list_name"])


def test_export_validates_with_pyxform(tmp_path):
    project = load_yaml_project("minimal_decision.yaml")
    strategy = _export(project, tmp_path)
    xlsx = list(tmp_path.glob("*.xlsx"))
    assert xlsx
    assert strategy.validate([str(path) for path in xlsx])


def test_no_calculate_sits_inside_a_group(tmp_path):
    """A calculate nested in a group is skipped while the group is not relevant."""
    project = load_yaml_project("basic_flow_with_calc.yaml")
    strategy = _export(project, tmp_path)
    survey = strategy.df_survey
    depth = 0
    for _, row in survey.iterrows():
        kind = str(row["type"]).strip()
        if kind == "begin group":
            depth += 1
        elif kind == "end group":
            depth -= 1
        elif kind == "calculate":
            assert depth == 0, f"{row['name']} is nested {depth} group(s) deep"


def test_scv_keeps_version_and_instance_for_any_system():
    """The ternary used to swallow the tail for every non-default system."""
    from tricc_og.models.base import to_scv_str

    assert to_scv_str("etat", "r.006") == "etat|r.006"
    assert to_scv_str("etat", "r.006", instance=3) == "etat|r.006::3"
    assert to_scv_str("etat", "r.006", "v2", 3) == "etat|r.006|v2::3"
    assert to_scv_str("default", "r.006", instance=3) == "r.006::3"
    assert to_scv_str("etat", "r.006", instance=3, with_instance=False) == "etat|r.006"


def test_scv_carries_repeat_beside_instance():
    """instance and repeat are separate questions, so both are in the identity."""
    from tricc_og.models.base import TriccTask
    from tricc_og.visitors.tricc_project import (
        get_instance_from_scv,
        get_repeat_from_scv,
        get_code_from_scv,
    )

    node = TriccTask(code="r.006", system="etat", instance=2, repeat=3)
    assert node.scv() == "etat|r.006::2#3"
    assert get_code_from_scv(node.scv()) == "r.006"
    assert get_instance_from_scv(node.scv()) == "2"
    assert get_repeat_from_scv(node.scv()) == "3"
    assert TriccTask(code="r.006", system="etat", repeat=3).scv() == "etat|r.006#3"


def test_export_name_distinguishes_instance_and_repeat():
    from tricc_og.builders.tricc_to_xls_form import get_export_name
    from tricc_og.models.base import TriccTask

    def name(**kwargs):
        return get_export_name(TriccTask(code="r.006", system="etat", **kwargs))

    assert name() == "r_006"
    assert name(instance=1) == "r_006"  # instance 1 is the node itself
    assert name(instance=2) == "r_006_Ii_2"
    assert name(repeat=100) == "r_006_Rr_100"
    assert name(instance=2, repeat=3) == "r_006_Ii_2_Rr_3"


def test_reference_drops_the_system_but_a_code_keeps_its_dots():
    """Only a reference splits its first dotted segment off as the system."""
    from tricc_og.builders.tricc_to_xls_form import (
        get_export_name,
        get_reference_export_name,
    )

    assert get_export_name("etat|r.006") == "r_006"
    assert get_export_name("r.006") == "r_006"
    assert get_reference_export_name("etat.r.011") == "r_011"
    assert get_reference_export_name("paracetamol_oral") == "paracetamol_oral"
    assert get_reference_export_name("etat|r.011") == "r_011"


def test_readiness_matches_a_dotted_reference_to_an_scv_node():
    from tricc_og.models.base import TriccReference, TriccTask
    from tricc_og.models.operation import TriccOperation, TriccOperator
    from tricc_og.models.ordered_set import OrderedSet
    from tricc_og.visitors.tricc_project import is_ready_to_process
    from networkx import MultiDiGraph

    node = TriccTask(code="r.013", system="etat")
    node.expression = TriccOperation(
        TriccOperator.ISTRUE, [TriccReference("etat.r.009")]
    )
    graph = MultiDiGraph()
    graph.add_node(node.scv(), data=node)
    processed = OrderedSet()
    assert not is_ready_to_process(graph, node, processed, OrderedSet())
    processed.add("etat|r.009")
    assert is_ready_to_process(graph, node, processed, OrderedSet())


def test_reference_resolves_to_the_matching_repeat():
    from tricc_og.builders.tricc_to_xls_form import empty_survey_df, survey_row
    from tricc_og.strategies.export.xls_form import XLSFormStrategy

    df = empty_survey_df()
    df.loc[len(df)] = survey_row(type="calculate", name="vol_Rr_100", calculation="1")
    df.loc[len(df)] = survey_row(type="calculate", name="vol_Rr_101", calculation="1")
    df.loc[len(df)] = survey_row(
        type="calculate", name="rate_Rr_101", calculation="${vol} * 2"
    )
    df.loc[len(df)] = survey_row(type="calculate", name="plain", calculation="${vol}")
    resolved = XLSFormStrategy(None, ".", None)._resolve_reference_suffixes(df)
    # a reference made inside repeat 101 means that repeat
    assert "${vol_Rr_101}" in str(resolved.iloc[2]["calculation"])
    # outside any repeat, the latest matching one
    assert "${vol_Rr_101}" in str(resolved.iloc[3]["calculation"])


def test_clean_and_list_handles_list_operands():
    """CASE / IFS keep their branches as lists inside reference."""
    from tricc_og.models.operation import TriccOperation, TriccOperator, clean_and_list
    from tricc_og.models.base import TriccStatic

    case = TriccOperation(
        TriccOperator.CASE, [[TriccStatic(1), TriccStatic(2)], TriccStatic(3)]
    )
    result = clean_and_list([case, TriccStatic("a")])
    assert len(result) == 2


def _activity_with(nodes):
    from networkx import MultiDiGraph

    from tricc_og.models.base import TriccActivity

    activity = TriccActivity(code="treat", system="etat", attributes={"id": "d1"})
    activity.graph = MultiDiGraph()
    activity.graph.add_node(activity.scv(), data=activity)
    activity.starts.add(activity)
    for node in nodes:
        activity.graph.add_node(node.scv(), data=node)
        activity.graph.add_edge(activity.scv(), node.scv())
    return activity


def test_instantiate_activity_propagates_repeat_and_honours_exemptions():
    from tricc_og.models.base import TriccRefMixin, TriccTask
    from tricc_og.visitors.tricc_project import instantiate_activity

    def task(code, **kwargs):
        node = TriccTask(code=code, system="etat", **kwargs)
        node.display_type = TriccRefMixin(system="tricc_type", code="integer")
        return node

    plain = task("dose")
    own_repeat = task("volume", repeat=2)
    collect_once = task("weight", instance=2)
    prefilled = TriccTask(code="age_known", system="etat")
    prefilled.display_type = TriccRefMixin(system="tricc_type", code="input")

    activity = _activity_with([plain, own_repeat, collect_once, prefilled])
    copy = instantiate_activity(activity, 4)

    assert copy.repeat == 4
    assert copy.scv() == "etat|treat#4"
    assert copy is not activity
    names = set(copy.graph.nodes())
    # re-asked inside the repeat, activity repeat overrides the node's own
    assert "etat|dose#4" in names
    assert "etat|volume#4" in names
    # collect-once and pre-filled values are inherited, not re-collected
    assert "etat|weight::2" in names
    assert "etat|age_known" in names
    # the original is untouched
    assert own_repeat.repeat == 2
    assert set(activity.graph.nodes()) == {
        "etat|treat", "etat|dose", "etat|volume#2", "etat|weight::2", "etat|age_known"
    }


def test_instantiate_activity_keeps_the_edges():
    from tricc_og.models.base import TriccRefMixin, TriccTask
    from tricc_og.visitors.tricc_project import instantiate_activity

    node = TriccTask(code="dose", system="etat")
    node.display_type = TriccRefMixin(system="tricc_type", code="integer")
    activity = _activity_with([node])
    copy = instantiate_activity(activity, 7)
    assert copy.graph.number_of_edges() == activity.graph.number_of_edges()
    assert ("etat|treat#7", "etat|dose#7") in set(copy.graph.edges())
    assert [s.scv() for s in copy.starts] == ["etat|treat#7"]


def _project_with_goto(repeat):
    from networkx import MultiDiGraph

    from tricc_og.models.base import TriccRefMixin, TriccSegment, TriccSequence, TriccTask
    from tricc_og.models.project import TriccProject

    project = TriccProject(code="etat", system="etat", display="Etat")
    node = TriccTask(code="dose", system="etat")
    node.display_type = TriccRefMixin(system="tricc_type", code="integer")
    target = _activity_with([node])

    caller = TriccSegment(code="main", system="etat", attributes={"id": "d0"})
    caller.graph = MultiDiGraph()
    caller.graph.add_node(caller.scv(), data=caller)
    caller.starts.add(caller)
    goto = TriccSequence(code="lko_1", system="etat", type="goto", repeat=repeat)
    goto.attributes["activity"] = target.scv()
    caller.graph.add_node(goto.scv(), data=goto)
    caller.graph.add_edge(caller.scv(), goto.scv())

    project.activities[target.scv()] = target
    project.register_segment(caller)
    return project, caller, target


def test_goto_without_repeat_resolves_to_the_shared_activity():
    from tricc_og.strategies.transform.unlooped import UnlooopStrategy

    project, caller, target = _project_with_goto(None)
    UnlooopStrategy(project).execute()
    assert target.scv() in caller.graph
    assert caller.graph.nodes[target.scv()]["data"] is target


def test_goto_with_repeat_gets_its_own_activity():
    from tricc_og.strategies.transform.unlooped import UnlooopStrategy

    project, caller, target = _project_with_goto(4)
    UnlooopStrategy(project).execute()
    assert "etat|treat#4" in caller.graph
    assert target.scv() not in caller.graph
    instance = caller.graph.nodes["etat|treat#4"]["data"]
    assert instance is not target
    assert instance.repeat == 4
    # it becomes a container of its own, so it is exported as its own group
    assert instance in project.implementations
    assert "etat|dose#4" in instance.graph


def test_dependency_cycle_clears_a_relevance_not_a_calculation():
    from tricc_og.builders.tricc_to_xls_form import empty_survey_df, survey_row
    from tricc_og.strategies.export.xls_form import XLSFormStrategy

    df = empty_survey_df()
    df.loc[len(df)] = survey_row(
        type="calculate", name="a", calculation="1", relevance="${b}=1"
    )
    df.loc[len(df)] = survey_row(
        type="calculate", name="b", calculation="1", relevance="${a}=1"
    )
    broken = XLSFormStrategy(None, ".", None)._break_dependency_cycles(df)
    relevances = [str(r) for r in broken["relevance"]]
    assert relevances.count("") == 1, relevances
    # the values are untouched
    assert list(broken["calculation"]) == ["1", "1"]


def test_dependency_cycle_through_calculations_is_left_alone():
    from tricc_og.builders.tricc_to_xls_form import empty_survey_df, survey_row
    from tricc_og.strategies.export.xls_form import XLSFormStrategy

    df = empty_survey_df()
    df.loc[len(df)] = survey_row(type="calculate", name="a", calculation="${b}+1")
    df.loc[len(df)] = survey_row(type="calculate", name="b", calculation="${a}+1")
    broken = XLSFormStrategy(None, ".", None)._break_dependency_cycles(df)
    assert list(broken["calculation"]) == ["${b}+1", "${a}+1"]


def test_cycle_is_reported_as_mermaid(caplog):
    import logging

    from tricc_og.builders.tricc_to_xls_form import empty_survey_df, survey_row
    from tricc_og.strategies.export.xls_form import XLSFormStrategy

    df = empty_survey_df()
    df.loc[len(df)] = survey_row(type="calculate", name="a", calculation="1", relevance="${b}=1")
    df.loc[len(df)] = survey_row(type="calculate", name="b", calculation="1", relevance="${a}=1")
    with caplog.at_level(logging.ERROR, logger="default"):
        XLSFormStrategy(None, ".", None)._break_dependency_cycles(df)
    logged = "\n".join(caplog.messages)
    assert "flowchart TD" in logged
    assert "mermaid.live" in logged


def test_empty_groups_are_dropped():
    """"Group has no children! The XML is invalid." once calculates moved to root."""
    from tricc_og.builders.tricc_to_xls_form import empty_survey_df, survey_row
    from tricc_og.strategies.export.xls_form import XLSFormStrategy

    df = empty_survey_df()
    df.loc[len(df)] = survey_row(type="begin group", name="outer_grp")
    df.loc[len(df)] = survey_row(type="begin group", name="inner_grp")
    df.loc[len(df)] = survey_row(type="end group", name="inner_grp")
    df.loc[len(df)] = survey_row(type="end group", name="outer_grp")
    df.loc[len(df)] = survey_row(type="begin group", name="kept_grp")
    df.loc[len(df)] = survey_row(type="note", name="hello", label="hi")
    df.loc[len(df)] = survey_row(type="end group", name="kept_grp")
    kept = XLSFormStrategy(None, ".", None)._drop_empty_groups(df)
    # emptying the inner group empties the outer one too
    assert list(kept["name"]) == ["kept_grp", "hello", "kept_grp"]


def test_repeat_one_is_the_base_collection():
    from tricc_og.builders.tricc_to_xls_form import get_export_name
    from tricc_og.models.base import TriccTask

    assert get_export_name(TriccTask(code="r.006", system="etat", repeat=1)) == "r_006"
    assert get_export_name(TriccTask(code="r.006", system="etat", repeat=2)) == "r_006_Rr_2"


def test_goto_with_repeat_one_does_not_instantiate():
    from tricc_og.strategies.transform.unlooped import UnlooopStrategy

    project, caller, target = _project_with_goto(1)
    UnlooopStrategy(project).execute()
    assert caller.graph.nodes[target.scv()]["data"] is target


def test_get_repeated_value_reads_the_slot_field():
    from tricc_og.builders.cql_to_operation import transform_cql_to_operation
    from tricc_og.strategies.export.xls_form import XLSFormStrategy

    strategy = XLSFormStrategy(None, ".", None)

    def serialize(cql):
        return strategy.get_tricc_operation_expression(
            transform_cql_to_operation(cql, context="test")
        )

    assert serialize('GetRepeatedValue("etat.r.006", 2)') == "${r_006_Rr_2}"
    assert serialize('GetRepeatedValue("etat.r.006", 1)') == "${r_006}"


def test_ported_xpath_functions_are_not_emitted_verbatim():
    from tricc_og.builders.cql_to_operation import transform_cql_to_operation
    from tricc_og.strategies.export.xls_form import XLSFormStrategy

    strategy = XLSFormStrategy(None, ".", None)
    cases = {
        'Max("etat.r.006", 3)': "max(",
        'Min("etat.r.006", 3)': "min(",
        'Abs("etat.r.006")': "abs(",
        'Length("etat.r.006")': "string-length(",
        'Today()': "today()",
        'CountSelected("etat.r.006")': "count-selected(",
    }
    for cql, expected in cases.items():
        operation = transform_cql_to_operation(cql, context="test")
        assert operation is not None, cql
        serialized = strategy.get_tricc_operation_expression(operation)
        assert expected in serialized, (cql, serialized)
        assert cql.split("(")[0] not in serialized, (cql, serialized)


def test_choice_list_names_use_the_export_charset():
    """A value_set name is an scv, so it needs the same cleaning as a field name."""
    import re

    from tricc_og.builders.tricc_to_xls_form import add_options, empty_choice_df
    from tricc_og.models.base import TriccTask

    node = TriccTask(code="c.004", system="etat")
    node.attributes["value_set"] = {
        "name": node.scv(),
        "compose": {"include": [{"concept": [{"code": "c.004.1", "display": "One"}]}]},
    }
    choices = empty_choice_df()
    list_name = add_options(node, choices)
    assert list_name == "l_etat_c_004" or re.fullmatch(r"[0-9A-Za-z_]+", list_name)
    assert "|" not in list_name and "." not in list_name
    assert set(choices["list_name"]) == {list_name}


def test_generated_form_has_clean_list_names(tmp_path):
    import re

    project = load_yaml_project("select_with_options.yaml")
    strategy = _export(project, tmp_path)
    for list_name in set(str(v) for v in strategy.df_choice["list_name"]):
        assert re.fullmatch(r"[0-9A-Za-z_]+", list_name), list_name
    for odk_type in strategy.df_survey["type"].astype(str):
        if odk_type.startswith(("select_one ", "select_multiple ")):
            assert re.fullmatch(r"[0-9A-Za-z_]+", odk_type.split(" ", 1)[1])


def test_only_display_nodes_are_expected_on_the_form():
    """Rhombus, goto, start/end are structure; they never had a row to miss."""
    from tricc_og.models.base import TriccRefMixin, TriccSequence, TriccTask
    from tricc_og.visitors.node_expression import produces_survey_row

    def task(display_type):
        node = TriccTask(code="x", system="etat")
        node.display_type = TriccRefMixin(system="tricc_type", code=display_type)
        return node

    # DisplayCalculate
    assert produces_survey_row(task("calculate"))
    assert produces_survey_row(task("count"))
    assert produces_survey_row(task("bridge"))
    # DisplayNode
    assert produces_survey_row(task("note"))
    assert produces_survey_row(task("hint-message"))
    assert produces_survey_row(task("select_one"))
    assert produces_survey_row(task("integer"))
    # structure
    for kind in ("rhombus", "goto", "start", "end", "link_in", "link_out", "page"):
        assert not produces_survey_row(TriccSequence(code="s", system="etat", type=kind)), kind


def test_coverage_does_not_report_structural_nodes_as_gaps(tmp_path):
    import pandas as pd

    project = load_yaml_project("minimal_decision.yaml")
    _export(project, tmp_path)
    report = pd.read_csv(list(tmp_path.glob("*_coverage.csv"))[0])
    nodes = report[report["kind"] == "node"]
    assert set(nodes["status"]) <= {"survey", "structural", "extra"}
    assert "MISSING" not in set(nodes["status"])
    # the rhombus is structure, so it is listed but never as a gap
    rhombus = nodes[nodes["detail"].str.contains("rhombus", na=False)]
    assert not rhombus.empty
    assert set(rhombus["status"]) <= {"structural", "extra"}


def test_coverage_matches_a_concept_through_its_repeat_suffix():
    import pandas as pd

    from tricc_og.builders.tricc_to_xls_form import empty_choice_df, empty_survey_df, survey_row
    from tricc_og.strategies.export.xls_form import XLSFormStrategy

    class _Project:
        code = "etat"
        code_systems = {
            "etat": {"concept": [{"code": "ringer_lactate.rate", "display": "Rate"}]}
        }

    strategy = XLSFormStrategy(_Project(), ".", None)
    strategy.df_survey = empty_survey_df()
    strategy.df_survey.loc[0] = survey_row(
        type="calculate", name="ringer_lactate_rate_Rr_100", calculation="1"
    )
    strategy.df_choice = empty_choice_df()
    report = strategy.report_coverage([], str(pd.io.common.os.devnull))
    concept = report[report["kind"] == "concept"].iloc[0]
    assert concept["status"] == "survey"


def test_drawio_repeat_minus_one_is_a_local_slot():
    """migration/04: each repeat=-1 element is its own slot from 100, marked local."""
    from lxml import etree

    from tricc_og.builders.drawio_to_tricc import get_nodes
    from tricc_og.models.base import TriccActivity
    from tricc_og.models.project import TriccProject

    diagram = etree.fromstring(
        '<diagram id="act1" name="Page"><mxGraphModel><root>'
        '<mxCell id="0"/><mxCell id="1" parent="0"/>'
        '<object label="A" odk_type="calculate" name="etat.rate" reference="30" repeat="-1" id="m1">'
        '<mxCell parent="1" vertex="1"/></object>'
        '<object label="B" odk_type="calculate" name="etat.rate" reference="40" repeat="-1" id="m2">'
        '<mxCell parent="1" vertex="1"/></object>'
        '<object label="C" odk_type="calculate" name="etat.rate" reference="50" repeat="3" id="m3">'
        '<mxCell parent="1" vertex="1"/></object>'
        "</root></mxGraphModel></diagram>"
    )
    activity = TriccActivity(code="act", system="etat", attributes={"id": "act1"})
    graph = get_nodes(diagram, activity, project=TriccProject(code="p", system="p"))
    graph = graph[0] if isinstance(graph, tuple) else graph
    nodes = [d["data"] for _, d in graph.nodes(data=True) if getattr(d.get("data"), "code", None) == "rate"]
    local = sorted(n.repeat for n in nodes if n.attributes.get("repeat_local"))
    assert len(local) == 2 and local[0] >= 100 and local[0] != local[1]
    assert [n.repeat for n in nodes if not n.attributes.get("repeat_local")] == [3]
