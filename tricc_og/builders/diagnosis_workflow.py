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
    TriccTask,
    TriccSequence,
    TriccReference,
    TriccStatic,
    TriccRefMixin
)
from tricc_og.models.operation import TriccOperation, TriccOperator
from tricc_og.models.tricc import TriccNodeType
from tricc_og.visitors.tricc_project import add_flow
# from fhir.resources.valueset import ValueSet, ValueSetCompose, ValueSetComposeInclude

logger = logging.getLogger("default")


def collect_proposed_diagnoses(project):
    """Collect all proposed_diagnosis nodes from all activities in the project."""
    proposed_diags = []
    seen_codes = set()
    
    # Walk through all activities
    for activity in project.activities.values():
        for node_scv, node_data in activity.graph.nodes(data=True):
            node = node_data.get('data')
            if not node:
                continue
                
            # Check if this is a proposed_diagnosis node
            if hasattr(node, 'display_type') and node.display_type:
                if node.display_type.code == TriccNodeType.proposed_diagnosis:
                    # Avoid duplicates by checking code
                    if node.code not in seen_codes:
                        proposed_diags.append(node)
                        seen_codes.add(node.code)
                        logger.info(f"Found proposed diagnosis: {node.scv()}")
    
    return proposed_diags


def create_accept_reject_valueset(project):
    """Create the accept/reject ValueSet for pre_final diagnosis questions."""
    valueset_id = "acc_rej"
    
    # Check if already exists
    if valueset_id in project.value_sets:
        return project.value_sets[valueset_id]
    
    # Create ValueSet with accept/reject options
    vs = ValueSet.construct(
        url=f"http://example.org/fhir/ValueSet/{valueset_id}",
        name=valueset_id,
        status="active",
        compose=ValueSetCompose.construct(
            include=[
                ValueSetComposeInclude.construct(
                    system=f"http://example.org/fhir/CodeSystem/{project.code}",
                    concept=[
                        {"code": "accept", "display": "Accept"},
                        {"code": "reject", "display": "Reject"}
                    ]
                )
            ]
        )
    )
    
    project.value_sets[valueset_id] = vs
    return vs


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
    if hasattr(proposed_diag, 'severity'):
        node.attributes['severity'] = proposed_diag.severity
    if hasattr(proposed_diag, 'priority'):
        node.attributes['priority'] = proposed_diag.priority
    
    # Add the accept/reject valueset
    node.attributes['value_set'] = create_accept_reject_valueset(project)
    
    return node


def create_final_diagnosis_node(proposed_diag, activity, manual_add_node):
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
                    TriccReference(f"{pre_final_code}"),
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
    
    # Add priority if available
    if hasattr(proposed_diag, 'priority'):
        node.attributes['priority'] = proposed_diag.priority
    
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
    
    # Create ValueSet with all proposed diagnoses as options
    valueset_id = "tricc_diag_add"
    
    concepts = []
    for diag in proposed_diags:
        concepts.append({
            "code": diag.code,
            "display": diag.display
        })
    
    vs = ValueSet.construct(
        url=f"http://example.org/fhir/ValueSet/{valueset_id}",
        name=valueset_id,
        status="active",
        compose=ValueSetCompose.construct(
            include=[
                ValueSetComposeInclude.construct(
                    system=f"http://example.org/fhir/CodeSystem/{project.code}",
                    concept=concepts
                )
            ]
        )
    )
    
    project.value_sets[valueset_id] = vs
    node.attributes['value_set'] = vs
    
    return node


def create_diagnosis_workflow_activity(project, proposed_diags):
    """Create a complete diagnosis workflow activity."""
    if not proposed_diags:
        logger.info("No proposed diagnoses found, skipping diagnosis workflow generation")
        return None
    
    logger.info(f"Creating diagnosis workflow with {len(proposed_diags)} diagnoses")
    
    # Create activity
    activity = TriccActivity(
        code="determine_diagnosis",
        system="cpg-common-processes",
        display="Determine Diagnosis",
        attributes={'id': generate_id("determine_diagnosis")}
    )
    activity.trigger = "determine-diagnosis"
    
    # Create start node
    start_node = TriccSequence(
        code=generate_id("start_determine_diagnosis"),
        system='tricc',
        type=TriccNodeType.activity_start,
        display="Start Diagnosis Determination"
    )
    activity.starts.add(start_node)
    activity.graph.add_node(start_node.scv(), data=start_node)
    
    # Create manual add diagnosis node (placed before individual diagnoses)
    manual_add_node = create_manual_add_diagnosis_node(proposed_diags, activity, project)
    activity.graph.add_node(manual_add_node.scv(), data=manual_add_node)
    
    # Connect start to manual add
    add_flow(activity.graph, activity, start_node.scv(), manual_add_node.scv())
    
    # Keep track of previous node for sequential flow
    previous_node = manual_add_node
    
    # For each proposed diagnosis, create nodes
    for proposed_diag in proposed_diags:
        # Create rhombus to check if diagnosis was proposed
        rhombus_node = TriccSequence(
            code=generate_id(f"check_{proposed_diag.code}"),
            system='tricc',
            type=TriccNodeType.rhombus,
            display=f"Check if {proposed_diag.display} proposed"
        )
        rhombus_node.expression = TriccOperation(
            TriccOperator.ISTRUE,
            [TriccReference(proposed_diag.scv())]
        )
        activity.graph.add_node(rhombus_node.scv(), data=rhombus_node)
        
        # Connect previous node to rhombus
        add_flow(activity.graph, activity, previous_node.scv(), rhombus_node.scv())
        
        # Create pre_final accept/reject node
        pre_final_node = create_pre_final_diagnosis_node(proposed_diag, activity, project)
        activity.graph.add_node(pre_final_node.scv(), data=pre_final_node)
        
        # Connect rhombus to pre_final with condition (if proposed)
        add_flow(
            activity.graph,
            activity,
            rhombus_node.scv(),
            pre_final_node.scv(),
            condition=TriccOperation(
                TriccOperator.ISTRUE,
                [TriccReference(proposed_diag.scv())]
            )
        )
        
        # Create final diagnosis calculate node
        final_node = create_final_diagnosis_node(proposed_diag, activity, manual_add_node)
        activity.graph.add_node(final_node.scv(), data=final_node)
        
        # Connect pre_final to final
        add_flow(activity.graph, activity, pre_final_node.scv(), final_node.scv())
        
        # Update previous node for next iteration
        previous_node = final_node
    
    # Create end node
    end_node = TriccSequence(
        code=generate_id("end_determine_diagnosis"),
        system='tricc',
        type=TriccNodeType.activity_end,
        display="End Diagnosis Determination"
    )
    activity.graph.add_node(end_node.scv(), data=end_node)
    
    # Connect last node to end
    add_flow(activity.graph, activity, previous_node.scv(), end_node.scv())
    
    return activity
