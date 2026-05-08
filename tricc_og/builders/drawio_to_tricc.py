import logging
import re
from networkx import MultiDiGraph, union
from tricc_og.builders.drawio_type_map import TYPE_MAP

from tricc_og.builders.utils import remove_html, clean_str, generate_id
from tricc_og.models.base import (
    TriccRefMixin,
    TriccActivity,
    TriccTask,
    TriccSequence,
    FlowType,
    TriccBaseModel,
    CALCULATION_ATTR,
    TriccStatic
)
from tricc_og.models.operation import TriccOperation, TriccOperator

from tricc_og.models.tricc import TriccNodeType
from tricc_og.parsers.xml import (
    get_edges_list,
    get_mxcell,
    get_mxcell_parent_list,
    get_tricc_type_list,
)
from tricc_og.models.trigger import TriccTriggers
from tricc_og.visitors.tricc_project import add_flow, get_graph_node
from tricc_og.visitors.drawio_project import process_condition_edge, process_exclusive_edge, process_factor_edge

from tricc_og.builders.datadictionnary import add_concept
# from fhir.resources.valueset import ValueSet, ValueSetCompose, ValueSetComposeInclude


TRICC_YES_LABEL = ["yes", "oui"]
TRICC_NO_LABEL = ["no", "non"]
TRICC_FOLOW_LABEL = ["folow", "suivre", "continue"]
NO_LABEL = "NO_LABEL"
TRICC_LIST_NAME = "l_{0}"


logger = logging.getLogger("default")




def create_activity(project, diagram):
    replacement_map = {}
    drawio_id = diagram.attrib.get("id")
    # root = create_root_node(diagram)
    name = diagram.attrib.get("name")
 
    activity = TriccActivity(
        code=clean_str(name), system=project.code, display=name, attributes={'id': drawio_id}
    )
    activity.graph, replacement_map = get_nodes(diagram, activity, project, replacement_map)
    
    if not activity.graph.nodes:
        logger.warning(f"no node in the activity {activity.scv()}")
        return None, None
    
    images = get_edges(diagram, activity, replacement_map, project)
    
    if not activity.get_end_nodes():
        fake_end = TriccSequence(
            code=generate_id(f"e{activity.scv()}"),
            system='tricc',
            type='end'
            )
        last_nodes = [
            d["data"] for n, d in list(activity.graph.nodes(data=True))
            if (
                isinstance( n, TriccTask)
                ) and (
                    not any(activity.graph.out_edges(n))
                )
        ]
        if last_nodes:
            for last_node in last_nodes:
                add_flow(activity.graph, activity, last_node.scv(), fake_end.scv())
        # take all last nodes
        else:
            logger.warning(f"Activity {activity.display} have no end, calculated might be included in the end definition")
            last_nodes = [
                d["data"] for n, d in list(activity.graph.nodes(data=True))
                if (not any(activity.graph.out_edges(n)) and  any(activity.graph.in_edges(n)))
            ]
            if last_nodes:
                for ln in last_nodes:
                    add_flow(activity.graph, activity, ln.scv(), fake_end.scv())
            else:
                raise Exception(f"cannot guess end for {activity.get_name()}")
        activity.graph.add_node(fake_end.scv(), data=fake_end)

    return activity, images
    
# s

def mandatory_bool_edge_value(project, value):
    if value:
        clean_value = project.get_keyword_trad(value.strip().lower())
        if clean_value in [*TRICC_FOLOW_LABEL,*TRICC_NO_LABEL,*TRICC_YES_LABEL]:
            return clean_value
    return None

def process_edge(source, target, value, project, diagram, media_path, activity, condition=None):
    # enrich nodes
    end_found = False
    try:
        target_node = get_graph_node(activity.graph, target)
        source_node = get_graph_node(activity.graph, source)
    except Exception as e:
        raise Exception(f"edge from {source} to {target} is not valid: {e}")
    finally:
        if isinstance(target_node, TriccSequence) and target_node.type in (TriccNodeType.end, TriccNodeType.activity_end):
            end_found = True
        # Not required with OG
        # if isinstance(target_node, TriccSequence) and target_node.type in (TriccNodeType.rhombus) and edge.source != target_node.path.id :
        #     edge.target = target_node.path.id

        # modify edge for selectyesNo
        if isinstance(source_node, TriccTask) and source_node.display_type.code == TriccNodeType.select_yesno:
            clean_value = mandatory_bool_edge_value(project, value)
            if clean_value:
                condition = get_yesno_edge_condition(source_node, clean_value)
            else:
                logger.error(f"Select Yes No {source_node.scv()} have unsuported edge")
        
        # create calculate based on edges label
        elif value is not None: 
            label  = value.strip()
            processed = False
            calc = None
            # if isinstance(source_node, TriccNodeRhombus) and label.lower() in  TRICC_FOLOW_LABEL:
            #     #FIXME should not use path
            #     source = source.path
            #     processed = True
            if label.lower() in (TRICC_YES_LABEL) or label == '':
                # do nothinbg for yes
                processed = True
            elif re.search(r'^\-?[0-9]+([.,][0-9]+)?$', label ):
                condition = process_factor_edge(activity, source_node, target_node, label)
            elif label.lower() in TRICC_NO_LABEL:
                # fix me to be implemeneted
                condition = TriccOperation(TriccOperator.NOT, ["$this"])
            else:
                # manage comment
                condition = process_condition_edge(project, activity, source_node, target_node, label) 
                    
            if calc is not None:
                processed = True
                nodes[calc.id] = calc
                # add edge between calc and 
                add_flow(
                    activity.graph,
                    activity,
                    calc.scv(),
                    target_node.scv(),
                    condition=condition )
                set_prev_next_node(calc,target_node, edge_only=True)
                edge.target = calc.id
            if not processed:
                logger.warning("Edge between {0} and {1} with label '{2}' could not be interpreted: {3}".format(
                    source_node.get_name(),
                    target_node.get_name(),
                    label,
                    "not management found"))
        add_flow(activity.graph, activity, source, target, value, condition=condition)  
    return end_found


def get_yesno_edge_condition(source_node, clean_value):
    condition = None
    if clean_value in TRICC_YES_LABEL:
        condition = TriccOperation(
            TriccOperator.ISTRUE, [source_node]
        )
    elif clean_value in TRICC_NO_LABEL:
        condition = TriccOperation(
            TriccOperator.ISFALSE, [source_node]
        )
    
    return condition

   

def get_nodes(diagram, activity, project=None, replacement_map=None):
    graph = MultiDiGraph()
    # for all possible node type
    for tricc_type in TYPE_MAP:
        elm_list = get_tricc_type_list(diagram, TYPE_MAP[tricc_type]["objects"], tricc_type)
        attributes=TYPE_MAP[tricc_type]["attributes"]
        mandatory_attributes=TYPE_MAP[tricc_type]["mandatory_attributes"]
        for elm in elm_list:
            attr = {}
            attr['id'] = elm.attrib.get("id")
            parent = elm.attrib.get("parent")
            if parent:
                attr['parent'] = parent
            system, code, display, code_input = get_elm_details(elm, activity.attributes['id'])
            node = None
            if TYPE_MAP[tricc_type]["archetype"] == 'sequence':
                if tricc_type in (TriccNodeType.activity_start, TriccNodeType.start):
                    node = activity
                    replacement_map[attr['id']] = {
                        'new_id': diagram.attrib.get("id"),
                    }
                    applicability = elm.attrib.get("relevance")
                    if applicability:
                        node.applicability = transform_cql_to_operation(
                            applicability,
                            context=f"{node.scv()}_relevance"
                        )
                    if tricc_type == TriccNodeType.start:
                        activity.trigger = elm.attrib.get("process", 'registration')
                else:
                    node = TriccSequence(
                            code=code,
                            display=display, 
                            system=system,
                            type=tricc_type
                        )
                
            else:                
                node = TriccTask(
                        code=code,
                        display=display, 
                        system=system,
                    )       
            
            attributes = { 
                **set_attribute(node, elm, mandatory_attributes, activity.attributes["id"], mandatory=True),
                **set_attribute(node, elm, attributes, activity.attributes["id"])
            }
            
            if isinstance(node, TriccTask):
                display_type = elm.attrib.get('odk_type')
                node.display_type = TriccRefMixin(system='tricc_type',code=display_type)
                archetype = TYPE_MAP[display_type]['archetype']
                attributes['archetype'] = TriccRefMixin(system='tricc_type',code=archetype).scv()

                # Add overrides and fallbacks for concept_type, data_type, display_type
                override_concept_type = elm.attrib.get('concept_type')
                override_data_type = elm.attrib.get('data_type')
                override_display_type = elm.attrib.get('display_type')

                if not override_concept_type:
                    override_concept_type = TYPE_MAP.get(display_type, {}).get('concept_type')
                if not override_data_type:
                    override_data_type = TYPE_MAP.get(display_type, {}).get('data_type')
                if not override_display_type:
                    override_display_type = TYPE_MAP.get(display_type, {}).get('display_type')

                if override_concept_type:
                    attributes['concept_type'] = override_concept_type
                if override_data_type:
                    attributes['data_type'] = override_data_type
                if override_display_type:
                    attributes['display_type'] = override_display_type

                # we check against triccTask because it has the most attributes (TriccActivityAttributes are not deducted)
                concept = add_concept(project.code_systems, system, code, display,
                    attributes
                )
                if concept:
                    node.concept =  concept=concept
                # default doplay type with drawio
                
            graph.add_node(node.scv(), data=node)
            for a in CALCULATION_ATTR:
                value = getattr(node, a, None)
                if value:
                    value = transform_cql_to_operation(value, context=f"{node.scv()}_{a}")
                    if value:
                        setattr(node, a, value)
            if (
                "has_options" in TYPE_MAP[tricc_type]
                and TYPE_MAP[tricc_type]["has_options"]
            ):
                valueset_id = node.scv()
                if node:
                    vs = get_select_options(diagram, elm, valueset_id, project.code_systems, replacement_map)
                    if vs:
                        project.value_sets[valueset_id] = vs
                        node.attributes['value_set'] = vs
                else:
                    logger.error(f"node with id {drawio_id} not found")
            if tricc_type in [TriccNodeType.start, TriccNodeType.activity_start]:
                activity.starts.add(node)
    return graph, replacement_map



def get_node_by_attibute(nodes, attribute_name, attribute_value):
    filtered = list(
        filter(lambda n: n.attributes[attribute_name] == attribute_value, nodes)
    )
    if filtered:
        return filtered[0]


# converter XML item to object


def set_additional_attributes(node, elm, attribute_names):
    if not isinstance(attribute_names, list):
        attribute_names = [attribute_names]
    for attributename in attribute_names:
        attribute = elm.attrib.get(attributename)
        if attribute is not None:
            # input expression can add a condition to either
            # relevance (display) or calculate expression
            if attributename == "expression_inputs":
                attribute = [attribute]
            elif attributename == "instance":
                attribute = int(attribute)
            else:
                attribute
            if hasattr(node, attributename):
                setattr(node, attributename, attribute)
            else:
                node.attributes[attributename] = attribute


def get_select_options(diagram, select_elm, valueset_id, codesystems, replacement_map):
    
    list = get_mxcell_parent_list(
        diagram, select_elm.attrib.get("id"), TriccNodeType.select_option
    )
    options_name_list = {}
    options = {}
    i = 0
    for elm in list:
        system, code, display, code_input = get_elm_details(elm, diagram.attrib.get('id'))
        if code in options_name_list and not name.endswith("_"):
            logger.error(
                "Select question {0} have twice the option name {1}".format(
                    parent_elm.attrib.get("label"), code
                )
            )
            exit(1)
        drawio_id = elm.attrib.get("id")
        # FIXME options attributes
        option_attributes = set_attribute(None, elm, ['save','applicability','archetype'], diagram.attrib.get("id"))

        # Add overrides and fallbacks for concept_type, data_type, display_type
        override_concept_type = elm.attrib.get('concept_type')
        override_data_type = elm.attrib.get('data_type')
        override_display_type = elm.attrib.get('display_type')

        if not override_concept_type:
            override_concept_type = 'value/code'  # default for options
        if not override_data_type:
            override_data_type = 'code'  # default for options
        if not override_display_type:
            override_display_type = 'select'  # default for options

        if override_concept_type:
            option_attributes['concept_type'] = override_concept_type
        if override_data_type:
            option_attributes['data_type'] = override_data_type
        if override_display_type:
            option_attributes['display_type'] = override_display_type

        concept = add_concept(
            codesystems,
            system,
            code,
            display,
            option_attributes
        )
        if system not in options_name_list:
            options_name_list[system] = []
        options_name_list[system].append(concept)
        
        replacement_map[drawio_id] = {
            'new_id': select_elm.attrib.get("id"), 
            'code': TriccRefMixin(system=system, code=code).scv() , 
            'code_old': code_input
        }

    include = []
    for s in options_name_list:
        include.append({
            'system': codesystems[s]['url'],
            'concept': [
                {"code": c['code'], "display": c['display']}
                for c in options_name_list[s]
            ]
        })

    return {
        'url': f"http://example.org/fhir/ValueSet/{valueset_id}",
        'name': valueset_id,
        'status': "active",
        'compose': {
            'include': include
        }
    }

def get_id(elm_id, activity_id):
    return str(elm_id) if len(elm_id) > 8 else str(activity_id) + str(elm_id)


def get_drawio_name(elm, act_id):
    name = elm.attrib.get("name", "")
    if not name or name.endswith("_"):
        name = name + get_id(elm.attrib.get("id"), act_id)
    return name


def get_elm_details(elm, act_id):
    display = elm.attrib.get("label")
    code_input = get_drawio_name(elm, act_id)
    code_part = code_input.split('.')
    if len(code_part)>1:
        system = code_part[0]
        code = '.'.join(code_part[1:])
    else:
        system = 'default'
        code = code_input
    return system, code, display, code_input

def fallback_attributes(a, elm, act_id):
    attribute_value = None
    if a in  ATTR_MAP:
        attribute_value =  elm.attrib.get(ATTR_MAP[a])
    elif a == "list_name":
        name = get_drawio_name(elm, act_id)
        attribute_value = TRICC_LIST_NAME.format(name)
    return attribute_value

# fallback to cover attribute name changed between tricc_oo and tricc_og            
ATTR_MAP = {
    "expression": 'reference',
}

def set_attribute(node, elm, mandatory_attributes, act_id, mandatory=False):
    value = None
    attributes = {}
    for a in mandatory_attributes:
        attribute_value = elm.attrib.get(a)
        if attribute_value is None:
            attribute_value = fallback_attributes(a, elm, act_id)
        if attribute_value is None:
            if elm.attrib.get("label") is not None:
                display_name = elm.attrib.get("label")
            elif elm.attrib.get("name") is not None:
                display_name = elm.attrib.get("name")
            else:
                display_name = elm.attrib.get("id")
            if mandatory:
                logger.error(
                    "the attribute {} is mandatory but not found in {}".format(
                        a, display_name
                    )
                )
                if a == "source":
                    if elm.attrib.get("target") is not None:
                        logger.error(f"the attribute target is {elm.attrib.get('target')}")
                elif a == "target":
                    if elm.attrib.get("source") is not None:
                        logger.error(f"the attribute target is {elm.attrib.get('source')}")
                exit()
        if a == "link":
            value = clean_link(attribute_value)
        elif a in ("parent", "id", "source", "target"):
            value = attribute_value
        if value is not None:
            value = remove_html(value.strip())
            if hasattr(node, a):
                setattr(node, a, value)
            else:
                attributes[a] = value
    return attributes


def clean_link(link):
    # link have the format "data:page/id,DiagramID"
    link_parts = link.split(",")
    if link_parts[0] == "data:page/id" and len(link_parts) == 2:
        return link_parts[1]


# TODO support group
# TODO support contained including images


def get_media(elm, node_scv, activity, project):
    style = elm.attrib.get("style")
    # IMAGE
    if style is not None and "image=data:image/" in style:
        image_attrib = style.split("image=data:image/")
        if image_attrib is not None and len(image_attrib) == 2:
            image_parts = image_attrib[1].split(",")
            if len(image_parts) == 2:
                payload = image_parts[1][:-1].encode("ascii")
                image_name = generate_id(name=payload)
                system, code, display, code_input = get_elm_details(elm, activity.attributes['id'])
                activity.graph.nodes[node_scv]['data'].attributes['data:image'] = TriccRefMixin(system=system, code=code).scv()
                return add_concept(
                    project.code_systems, system, code, display, {
                        "data": payload, 
                        'conceptType': "data:image",
                        'dataType':'Document',
                        'parent': node_scv
                    }
                )

def get_edges(diagram, activity, replacement_nodes, project):
    list_elm = get_edges_list(diagram)
    media_path = project.media_path
    act_id = activity.attributes['id']
    for elm in list_elm:
        condition = None
        source = None
        target = None
        source_id = elm.attrib.get("source")
        target_id = elm.attrib.get("target")    
        value = elm.attrib.get("value")
        if source_id in replacement_nodes:
            if 'code' in replacement_nodes[source_id]:
                condition = TriccOperation(
                    TriccOperator.SELECTED,
                    ["$this",TriccStatic(replacement_nodes[source_id]['code'])]
                )
            source_id = replacement_nodes[source_id]['new_id']
        target_elm = get_mxcell(diagram, target_id)
        source_elm = get_mxcell(diagram, source_id)
        if target_elm is not None:
            system, code, display, code_input = get_elm_details(target_elm, act_id)
            target = TriccRefMixin(system=system, code=code).scv()
        if source_id == activity.attributes['id']:
            source = activity.scv()
        elif source_elm.attrib.get('odk_type') == TriccNodeType.start:
            source = TriccRefMixin(system='cpg-common-processes', code=source_elm.attrib.get('process','registration')).scv()
        elif source_elm is not None:
            system, code, display, code_input = get_elm_details(source_elm, act_id)
            source = TriccRefMixin(system=system, code=code).scv()    
        if value is not None:
            value = remove_html(value)
        
        if target in activity.graph and source in activity.graph:
            process_edge(source, target, value, project, diagram, media_path, activity, condition)
        elif source_elm is not None:
                concept = get_message(source_elm, target, activity, project)
                if not concept: 
                    concept = get_media(source_elm, target, activity, project)
                if not concept:
                    raise Exception(f"unrecognized source id {source_id}: {source_elm}")
        else:               
            raise Exception(f"unrecognized target id {target_id}: {target_elm}")


def get_message(elm, node_scv, activity, project):
    tricc_type = elm.attrib.get("odk_type")
    act_id = activity.attributes['id']
    if tricc_type is not None:
        if tricc_type.endswith("-message"):
            tricc_type = tricc_type[:-8]
            system, code, display, code_input = get_elm_details(elm, act_id)
            activity.graph.nodes[node_scv]['data'].attributes[tricc_type] = TriccRefMixin(system=system, code=code).scv()
            message_attributes = {
                'archetype': tricc_type,
                'parent': node_scv
            }

            # Add overrides and fallbacks for concept_type, data_type, display_type
            override_concept_type = elm.attrib.get('concept_type')
            override_data_type = elm.attrib.get('data_type')
            override_display_type = elm.attrib.get('display_type')

            if not override_concept_type:
                override_concept_type = 'finding'  # default for messages
            if not override_data_type:
                override_data_type = 'text'  # default for messages
            if not override_display_type:
                override_display_type = 'hidden'  # default for messages

            if override_concept_type:
                message_attributes['concept_type'] = override_concept_type
            if override_data_type:
                message_attributes['data_type'] = override_data_type
            if override_display_type:
                message_attributes['display_type'] = override_display_type

            return add_concept(
                project.code_systems, system, code, display,
                message_attributes
            )

