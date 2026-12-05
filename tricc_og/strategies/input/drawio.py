import logging
import os
from copy import copy
from pathlib import Path
import networkx as nx
import matplotlib.pyplot as plt
from tricc_og.models.tricc import TriccNodeType
from tricc_og.models.base import TriccRefMixin
from tricc_og.models.trigger import TriccTriggers
from tricc_og.builders.drawio_to_tricc import create_activity
from tricc_og.builders.diagnosis_workflow import (
    collect_proposed_diagnoses,
    create_diagnosis_workflow_activity
)
# from fhir.resources.codesystem import CodeSystemConcept, CodeSystemConceptProperty

# from tricc_oo.visitors.tricc import (
#     process_calculate,
#     set_prev_next_node,
#     replace_node,
#     stashed_node_func,
# )
from tricc_og.models.base import TriccBaseModel, TriccActivity, TriccSegment, TriccSequence
from tricc_og.models.project import TriccProject
from tricc_og.strategies.input.base_input_strategy import BaseInputStrategy
from tricc_og.parsers.xml import read_drawio
from tricc_og.builders.mc_data_dictionnary import concepts_from_fullorder
from tricc_og.builders.datadictionnary import init_codesystem, add_yeno_concepts, check_and_add_concept
from tricc_og.visitors.tricc_project import get_system_from_scv, get_code_from_scv, get_archetype


logger = logging.getLogger("default")


class DrawioStrategy(BaseInputStrategy):
    def execute(self, files, media_path):
        # reading input file
        diagrams = []
        activities = []
        # read all activities
        logger.info("# Reading the input file")
        for f in files:
            if f.endswith('.drawio'):
                diagrams += read_drawio(f)
        images_diagram = []
        # create project
        project = TriccProject(
            code=self.code,
            display=self.display,
            media_path=media_path,
        )
        project.code_systems[self.code] = init_codesystem(self.code, self.display)
        project.code_systems['default'] = project.code_systems[self.code]
        check_and_add_concept(project.code_systems['default'], "__root__", "Overall order",  {"order":','.join(list(TriccTriggers))})        
         
        
        project.value_sets['yesno'] = add_yeno_concepts(project.code_systems[self.code])
        # create all activities
        for diagram in diagrams:
            logger.info("Create the activity {0}".format(diagram.attrib.get("name")))
            activity, images = create_activity(project, diagram)
            
            if images is not None:
                images_diagram += images
            if activity is not None:
                if activity.graph.nodes():
                    activity_ref = activity.scv()
                    activities.append(activity_ref)
                    if activity_ref in project.activities:
                        logger.warning(f"overwriting activity {activity_ref}")
                    project.activities[activity_ref] = activity
        
        for a_scv in activities:
            self.process_activities(project.activities[a_scv], project.activities)
        
        # Generate diagnosis workflow activity if proposed diagnoses exist
        logger.info("Checking for proposed diagnoses to generate workflow")
        proposed_diags = collect_proposed_diagnoses(project)
        if proposed_diags:
            logger.info(f"Found {len(proposed_diags)} proposed diagnoses, creating workflow activity")
            diagnosis_activity = create_diagnosis_workflow_activity(project, proposed_diags)
            if diagnosis_activity:
                activity_ref = diagnosis_activity.scv()
                project.activities[activity_ref] = diagnosis_activity
                activities.append(activity_ref)
                logger.info(f"Added diagnosis workflow activity: {activity_ref}")
        
        for a in list(project.activities.values()):
            if isinstance(a, TriccSegment):
                project.register_segment(a)
            elif a.trigger:
                project.segments.setdefault(a.trigger, [])
                if a not in project.segments[a.trigger]:
                    project.segments[a.trigger].append(a)
                if a.trigger not in project.order:
                    project.order.append(a.trigger)

        return project

    def process_activities(self, activity, activities):
        """Record what each goto points at; do not resolve it here.

        A goto is a reference. Replacing it with the target activity at load time
        collapses every reuse onto one shared node and loses the authored
        instance/repeat, so resolution belongs to the transform that builds the
        implementation graph (see migration/05).
        """
        activity_links = [
            data['data'] for n, data in activity.graph.nodes(data=True) if
            isinstance(data['data'], TriccSequence) and data['data'].type == TriccNodeType.goto
        ]
        for link_node in activity_links:
            activity_id = link_node.link
            matches = [a for a in activities.values() if a.attributes['id'] == activity_id]
            if matches:
                link_node.attributes['activity'] = matches[0].scv()
            else:
                logger.error(f"link to another activity {activity_id} not resolved")

    
    def save_graph(self, project, filename):
        pos = nx.spring_layout(project.graph)
        scale_factor = 2
        pos = {
            node: (scale_factor * x, scale_factor * y) for node, (x, y) in pos.items()
        }
        nx.draw(
            projet.graph,
            pos,
#            with_labels=True,
#            node_color="skyblue",
#            node_size=200,
#            edge_color="gray",
#            font_size=8,
#            font_color="black",
        )
        edge_labels = nx.get_edge_attributes(project.graph, "label")
        nx.draw_networkx_edge_labels(project.graph, pos, edge_labels=edge_labels)
        plt.savefig(filename, dpi=300)
