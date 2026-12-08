"""
Diagnosis workflow generation for tricc_og.

This module creates a "determine-diagnosis" activity that:
1. For each proposed diagnosis found in other activities:
   - Creates a pre_final accept/reject question (select_one)
   - Creates a final diagnosis calculate (valid if pre_final accepted OR manually selected)
2. Creates a manual diagnosis add question (select_multiple)

This mirrors the functionality from tricc_oo's create_determine_diagnosis_activity.
"""
import logging
from networkx import MultiDiGraph
from tricc_og.builders.utils import generate_id, clean_str
from tricc_og.models.base import (
    TriccActivity,
    TriccSegment,
    TriccTask,
    TriccSequence,
    TriccReference,
    TriccStatic,
    TriccRefMixin
)
from tricc_og.models.operation import TriccOperation, TriccOperator
from tricc_og.models.tricc import TriccNodeType
from tricc_og.visitors.tricc_project import add_flow
from tricc_og.builders.datadictionnary import add_concept

logger = logging.getLogger("default")


SEVERITY_ORDER = {"severe": 3, "moderate": 2, "mild": 1, "light": 0}

#: oo prefixes: ``pre_final.X`` the accept/reject question, ``final.X`` the confirmed
#: diagnosis, ``anchor.X`` the authored diagnosis node that gates on it
DIAGNOSIS_PREFIXES = ("pre_final.", "final.", "anchor.")


def is_proposed_diagnosis(node) -> bool:
    display = getattr(getattr(node, "display_type", None), "code", None)
    return str(display) in (str(TriccNodeType.proposed_diagnosis), "proposed_diagnosis")


def collect_proposed_diagnoses(project):
    """One proposed diagnosis per concept, most severe first (oo base_input_strategy)."""
    proposed_diags = []
    seen = set()
    for activity in list(project.activities.values()):
        for _, node_data in activity.graph.nodes(data=True):
            node = node_data.get("data")
            if node is None or not is_proposed_diagnosis(node):
                continue
            key = (node.system, node.code)
            if key not in seen:
                seen.add(key)
                proposed_diags.append(node)
    return sorted(
        proposed_diags,
        key=lambda d: (
            -SEVERITY_ORDER.get(str((d.attributes or {}).get("severity") or "light"), 0),
            str(d.display or d.code),
        ),
    )


def _value_set(project, valueset_id, system, concepts):
    vs = {
        "url": f"http://example.org/fhir/ValueSet/{valueset_id}",
        "name": valueset_id,
        "status": "active",
        "compose": {
            "include": [
                {
                    "system": project.code_systems.get(
                        system, project.code_systems.get("default", {})
                    ).get("url"),
                    "concept": concepts,
                }
            ]
        },
    }
    project.value_sets[valueset_id] = vs
    return vs


def create_accept_reject_valueset(project, parent):
    """accept / reject options of one pre_final question."""
    concepts = []
    for code, display in (("accept", "Accept"), ("reject", "Reject")):
        add_concept(project.code_systems, "tricc", code, display,
                    {"concept_type": "value/code"})
        concepts.append({"code": code, "display": display})
    return _value_set(project, f"acc_rej_{parent}", "tricc", concepts)


def create_pre_final_diagnosis_node(proposed_diag, activity, project):
    """Create a pre_final diagnosis node (accept/reject question) for a proposed diagnosis."""
    code = f"pre_final.{proposed_diag.code}"
    
    node = TriccTask(
        code=code,
        system=proposed_diag.system,
        display=proposed_diag.display
    )
    
    # Set display type to select_one
    node.display_type = TriccRefMixin(system='tricc_type', code=TriccNodeType.select_one)
    #node.attributes['archetype'] = TriccRefMixin(system='tricc_type', code='input').scv()
    node.attributes['data_type'] = TriccRefMixin(system='tricc_type', code='code').scv()
    node.attributes['display_type'] = TriccRefMixin(system='tricc_type', code='select_accept').scv() 
    
    # Add severity and priority if available
    for key in ('severity', 'priority'):
        if (proposed_diag.attributes or {}).get(key) is not None:
            node.attributes[key] = proposed_diag.attributes[key]
    
    # Add the accept/reject valueset
    node.attributes['list_name'] = 'acc_rej'
    node.attributes['value_set'] = create_accept_reject_valueset(project, node.scv())
    node.concept = add_concept(project.code_systems, node.system, node.code, node.display, {
        'archetype': TriccRefMixin(system='tricc_type', code='input').scv(),
        'display_type': 'select_one', 'data_type': 'code', 'required': '1'})
    
    return node


def create_final_diagnosis_node(proposed_diag, activity, manual_add_node, pre_final_node):
    """Create a final diagnosis calculate node."""
    pre_final_code = f"pre_final.{proposed_diag.code}"
    final_code = f"final.{proposed_diag.code}"
    
    node = TriccTask(
        code=final_code,
        system=proposed_diag.system,
        display=proposed_diag.display
    )
    
    # Set display type to calculate
    node.display_type = TriccRefMixin(system='tricc_type', code=TriccNodeType.calculate)
    node.attributes['archetype'] = TriccRefMixin(system='tricc_type', code='logic').scv()
    
    # Create expression: pre_final accepted OR manually selected
    node.expression = TriccOperation(
        TriccOperator.OR,
        [
            TriccOperation(
                TriccOperator.SELECTED,
                [
                    TriccReference(pre_final_node.scv()),
                    TriccStatic("accept")
                ]
            ),
            TriccOperation(
                TriccOperator.SELECTED,
                [
                    TriccReference(manual_add_node.scv()),
                    TriccStatic(proposed_diag.code)
                ]
            )
        ]
    )
    
    if (proposed_diag.attributes or {}).get('priority') is not None:
        node.attributes['priority'] = proposed_diag.attributes['priority']
    
    return node


def create_manual_add_diagnosis_node(proposed_diags, activity, project):
    """Create a manual add diagnosis node (select_multiple)."""
    code = "tricc.manual.diag"
    
    node = TriccTask(
        code=code,
        system="tricc",
        display="Add a missing diagnostic"
    )
    
    # Set display type to select_multiple
    node.display_type = TriccRefMixin(system='tricc_type', code=TriccNodeType.select_multiple)
    node.attributes['archetype'] = TriccRefMixin(system='tricc_type', code='input').scv()
    node.attributes['list_name'] = 'tricc_diag_add'
    
    node.attributes['required'] = '0'
    node.concept = add_concept(project.code_systems, node.system, node.code, node.display, {
        'archetype': TriccRefMixin(system='tricc_type', code='input').scv(),
        'display_type': 'select_multiple', 'data_type': 'code', 'required': '0'})
    concepts = []
    for diag in proposed_diags:
        add_concept(project.code_systems, node.system, diag.code, diag.display,
                    {"parent": node.scv(), "concept_type": "value/code"})
        concepts.append({"code": diag.code, "display": diag.display})
    node.attributes['value_set'] = _value_set(project, "tricc_diag_add", node.system, concepts)
    return node


def create_diagnosis_workflow_activity(project, proposed_diags):
    """The determine-diagnosis segment (oo ``create_determine_diagnosis_activity``).

    segment ─┬─ check X ─[X proposed]─ pre_final.X ─┐
             ├──────────────────────────────────────┴─ manual add ─┬─ final.X ─ end
             │                                                     └─ final.Y ─┘
    Each question hangs off its own check, so a diagnosis not proposed hides only
    its own question; ``final.X`` = accepted OR added by hand.
    """
    if not proposed_diags:
        logger.info("No proposed diagnoses found, skipping diagnosis workflow generation")
        return None
    activity = TriccSegment(
        code="determine_diagnosis",
        system="cpg-common-processes",
        display="Classifications",
        attributes={"id": "determine-diagnosis"},
    )
    activity.trigger = "determine-diagnosis"
    activity.graph.add_node(activity.scv(), data=activity)
    activity.starts.add(activity)

    manual_add_node = create_manual_add_diagnosis_node(proposed_diags, activity, project)
    activity.graph.add_node(manual_add_node.scv(), data=manual_add_node)
    add_flow(activity.graph, activity, activity.scv(), manual_add_node.scv())

    end_node = TriccSequence(
        code="end_determine_diagnosis",
        system="tricc",
        type=TriccNodeType.activity_end,
        display="End Diagnosis Determination",
    )
    activity.graph.add_node(end_node.scv(), data=end_node)

    for proposed_diag in proposed_diags:
        proposed = TriccOperation(TriccOperator.ISTRUE, [TriccReference(proposed_diag.scv())])
        rhombus_node = TriccSequence(
            code=clean_str(f"check_{proposed_diag.system}_{proposed_diag.code}"),
            system="tricc",
            type=TriccNodeType.rhombus,
            display=f"Check if {proposed_diag.display} proposed",
        )
        rhombus_node.expression = proposed
        activity.graph.add_node(rhombus_node.scv(), data=rhombus_node)
        add_flow(activity.graph, activity, activity.scv(), rhombus_node.scv())

        pre_final_node = create_pre_final_diagnosis_node(proposed_diag, activity, project)
        activity.graph.add_node(pre_final_node.scv(), data=pre_final_node)
        add_flow(activity.graph, activity, rhombus_node.scv(), pre_final_node.scv(),
                 condition=proposed)
        add_flow(activity.graph, activity, pre_final_node.scv(), manual_add_node.scv())

        final_node = create_final_diagnosis_node(proposed_diag, activity, manual_add_node, pre_final_node)
        activity.graph.add_node(final_node.scv(), data=final_node)
        add_flow(activity.graph, activity, manual_add_node.scv(), final_node.scv())
        add_flow(activity.graph, activity, final_node.scv(), end_node.scv())
    return activity


def add_determine_diagnosis_segment(project):
    """oo creates a determine-diagnosis page when proposed diagnoses exist; og a segment.

    It is placed in process order (``COMMON_PROCESS``): after diagnostic testing,
    before medications, so treatments can read ``final.X``.
    """
    from tricc_og.strategies.input.base_input_strategy import COMMON_PROCESS

    # A default, as in oo execute_linked_process: an authored segment with the
    # determine-diagnosis process is used as is, nothing is generated (15, Q4).
    authored = [
        s for s in (project.segments or {}).get("determine-diagnosis", [])
        if (s.attributes or {}).get("id") != "determine-diagnosis" or s.system != "cpg-common-processes"
    ]
    if authored:
        logger.info(
            "determine-diagnosis: authored segment(s) "
            f"{', '.join(s.scv() for s in authored)} used; none generated"
        )
        return None
    proposed = collect_proposed_diagnoses(project)
    if not proposed:
        return None
    segment = create_diagnosis_workflow_activity(project, proposed)
    process = segment.trigger
    project.segments.setdefault(process, [])
    if segment not in project.segments[process]:
        project.segments[process].append(segment)
    project.activities[segment.scv()] = segment
    if process not in project.order:
        rank = COMMON_PROCESS.index(process)
        position = len(project.order)
        for i, other in enumerate(project.order):
            if other in COMMON_PROCESS and COMMON_PROCESS.index(other) > rank:
                position = i
                break
        project.order.insert(position, process)
    for intervention in project.interventions.values():
        if segment.scv() not in intervention.graph:
            intervention.graph.add_node(segment.scv(), data=segment)
            add_flow(intervention.graph, intervention, intervention.scv(), segment.scv())
    logger.info(f"determine-diagnosis segment with {len(proposed)} proposed diagnoses")
    return segment
