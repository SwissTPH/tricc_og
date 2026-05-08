from tricc_og.strategies.transform.base_transform_strategy import BaseTransformStrategy
from tricc_og.visitors.tricc_project import (
    get_element,
    add_flow,
    save_graphml,
    hierarchical_pos,
    unloop_from_node,
    import_mc_flow_from_activities,
    make_main_implementation,
    get_concept_from_project,
    process_reference,
    resolve_and_replace_references,
)
from tricc_og.models.base import TriccRefMixin
from tricc_og.models.trigger import TriccTriggers

import logging
logger = logging.getLogger("default")


class UnlooopStrategy(BaseTransformStrategy):
    code_system = None
    
    @classmethod
    def __init__(cls, project, **kwargs):
        super(cls, UnlooopStrategy).__init__(project, **kwargs)
        
        #cls.code_system = project.code_systems['default']
    
    def _create_flat_order(self):
        
        if self.project.order:
            return self.project.order
        
        flat_order = []
        root_concept = get_concept_from_project(self.project, '__root__')
        if root_concept:
            root_order = next((p['valueString'] for p in root_concept['property'] if p['code'] == "order"), "")
            root_members = root_order.split(',')      
            for member in root_members:
                sub_order = self._visit_concept(member)
                if sub_order:
                    flat_order.extend(sub_order)
                else:
                    flat_order.append(member)
        return  flat_order
            

    def _visit_concept(self, concept_code):
        concept = get_concept_from_project(self.project, concept_code)
        if not concept:
            return []
        
        result = [concept_code]
        order_property = next((p for p in concept['property'] if p['code'] == "order"), None)

        if order_property:
            children = order_property['valueString'].split(',')
            for child in children:
                result.extend(self._visit_concept(child))
        
        return result

        
            
    def execute(self, **kwargs):
        ### TRANSFORM
        project = self.project
        project.order = self._create_flat_order()
        main = make_main_implementation(project)
        logger.info(f"implementing graph have {main.graph.number_of_edges()} edges")
        # Process references and add reference edges
        processed_nodes = set()
        for node_scv, node_data in main.graph.nodes(data=True):
            node = node_data['data']
            if not process_reference(main.graph, node, processed_nodes, warn=True):
                logger.warning(f"Failed to process references for node {node_scv}")
            processed_nodes.add(node_scv)
        logger.info(f"Graph after processing references has {main.graph.number_of_edges()} edges")

        for start_impl in main.starts:
            # save_graphml(project.graph, start.scv(), "graph")
            # image
            #self.save_simple_graph(main.graph, start_impl, "loaded.png")
            unloop_from_node(main.graph, start_impl, project.order)
            logger.info(f"Unlooped graph has {main.graph.number_of_edges()} edges")
            # image
            #self.save_simple_graph(main.graph, start_impl, "unlooped.png")
            import_mc_flow_from_activities(
                    main.graph, start_impl, project.order
                )
            # image
            # self.save_simple_graph(main.graph, start_impl, "qs_loaded.png")
            # self.save_simple_tree(main.graph, start_impl.scv(), "tree.png")
            # save_graphml(main.graph, start_impl.scv(), "decisiontree.graphml")
            logger.info(f"Final graph has {main.graph.number_of_edges()} edges")

        # Resolve and replace references after unlooping
        resolve_and_replace_references(main.graph)
        logger.info(f"Graph after resolving references has {main.graph.number_of_edges()} edges")

        project.implementations = [main]


