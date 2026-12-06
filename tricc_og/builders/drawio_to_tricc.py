import logging
import re
from networkx import MultiDiGraph, union
from tricc_og.builders.drawio_type_map import TYPE_MAP

from tricc_og.builders.utils import remove_html, clean_str, generate_id
from tricc_og.models.base import (
    TriccRefMixin,
    TriccActivity,
    TriccSegment,
    TriccTask,
    TriccSequence,
    FlowType,
    TriccBaseModel,
    CALCULATION_ATTR,
    TriccStatic,
    TriccReference,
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
from tricc_og.visitors.tricc_project import (
    add_flow,
    get_graph_node,
    get_graph_or_option,
    set_attach_attr,
)
from tricc_og.visitors.drawio_project import process_condition_edge, process_exclusive_edge, process_factor_edge

from tricc_og.builders.cql_to_operation import transform_cql_to_operation
from tricc_og.builders.datadictionnary import add_concept
# from fhir.resources.valueset import ValueSet, ValueSetCompose, ValueSetComposeInclude


TRICC_YES_LABEL = ["yes", "oui"]
TRICC_NO_LABEL = ["no", "non"]
TRICC_FOLOW_LABEL = ["follow", "folow", "suivre", "continue"]
NO_LABEL = "NO_LABEL"
TRICC_LIST_NAME = "l_{0}"


logger = logging.getLogger("default")




def create_activity(project, diagram):
    replacement_map = {}
    drawio_id = diagram.attrib.get("id")
    # root = create_root_node(diagram)
    name = diagram.attrib.get("name")
    start_elms = get_tricc_type_list(
        diagram, TYPE_MAP[TriccNodeType.start]["objects"], TriccNodeType.start
    )
    container_cls = TriccSegment if start_elms else TriccActivity
    activity = container_cls(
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
        if clean_value in [*TRICC_FOLOW_LABEL, *TRICC_NO_LABEL, *TRICC_YES_LABEL]:
            return clean_value
    return None


def _normalized_edge_label(project, value):
    if value is None:
        return None
    label = value.strip()
    if not label:
        return ""
    lowered = label.lower()
    if project is not None and hasattr(project, "get_keyword_trad"):
        trad = project.get_keyword_trad(lowered)
        if trad:
            return str(trad).strip().lower()
    return lowered


def _is_select_yesno(node):
    display = getattr(node, "display_type", None)
    return (
        isinstance(node, TriccTask)
        and display is not None
        and display.code == TriccNodeType.select_yesno
    )


def process_edge(source, target, value, project, diagram, media_path, activity, condition=None):
    end_found = False
    try:
        target_node = get_graph_node(activity.graph, target)
        source_node = get_graph_node(activity.graph, source)
    except Exception as e:
        raise Exception(f"edge from {source} to {target} is not valid: {e}") from e

    if isinstance(target_node, TriccSequence) and target_node.type in (
        TriccNodeType.end,
        TriccNodeType.activity_end,
    ):
        end_found = True

    answer = answer_edge_condition(source_node, value) if value and condition is None else None
    if answer is not None:
        condition = answer
    elif _is_select_yesno(source_node) and value:
        clean_value = mandatory_bool_edge_value(project, value)
        if clean_value:
            condition = get_yesno_edge_condition(source_node, clean_value)
        else:
            logger.error(f"Select Yes No {source_node.scv()} have unsuported edge")
    elif condition is not None:
        pass
    elif value is not None:
        label = value.strip()
        clean = _normalized_edge_label(project, label)
        processed = False
        if clean in (*TRICC_YES_LABEL, *TRICC_FOLOW_LABEL) or clean == "":
            if _is_boolean_source(source_node) or clean in TRICC_YES_LABEL:
                condition = source_path_condition(source_node, yes=True)
            processed = True
        elif re.search(r"^\-?[0-9]+([.,][0-9]+)?$", label):
            factor = process_factor_edge(activity, source_node, target_node, label)
            if isinstance(factor, TriccOperation):
                condition = factor
            processed = True
        elif clean in TRICC_NO_LABEL:
            condition = source_path_condition(source_node, yes=False)
            processed = True
        else:
            parsed = process_condition_edge(project, activity, source_node, target_node, label)
            if parsed is not None:
                condition = parsed
                processed = True
        if not processed:
            logger.warning(
                "Edge between {0} and {1} with label '{2}' could not be interpreted: {3}".format(
                    source_node.get_name(),
                    target_node.get_name(),
                    label,
                    "unsupported edge label",
                )
            )
    add_flow(activity.graph, activity, source, target, value, condition=condition)
    return end_found


ANSWER_EDGE_RE = re.compile(r"""^\s*Answer\(\s*['"](.+?)['"]\s*\)\s*$""")


def answer_edge_condition(source_node, value):
    """``Answer('code')`` on an edge: the path taken when that option is selected.

    oo fix 20261012-yaml-edge-labels. The authored code may be qualified
    (``CHE.B3.DE08``) while the option concept stores the bare code (``B3.DE08``),
    so the option is looked up in the source's value set by either form.
    """
    match = ANSWER_EDGE_RE.match(str(value or ""))
    if not match:
        return None
    authored = match.group(1)
    if _is_select_yesno(source_node) and authored.lower() in (*TRICC_YES_LABEL, *TRICC_NO_LABEL):
        return source_path_condition(source_node, yes=authored.lower() in TRICC_YES_LABEL)
    code = authored
    value_set = (getattr(source_node, "attributes", None) or {}).get("value_set")
    if isinstance(value_set, dict):
        for include in value_set.get("compose", {}).get("include", []):
            for concept in include.get("concept", []):
                bare = concept.get("code")
                if bare in (authored, authored.partition(".")[2]):
                    code = bare
                    break
    return TriccOperation(TriccOperator.SELECTED, [source_node, TriccStatic(code)])


def _is_boolean_source(node):
    if isinstance(node, TriccSequence) and str(node.type) in (
        str(TriccNodeType.rhombus),
        str(TriccNodeType.exclusive),
        str(TriccNodeType.calculate),
    ):
        return True
    display = getattr(node, "display_type", None)
    code = getattr(display, "code", None) if display is not None else None
    return code in (
        TriccNodeType.select_yesno,
        TriccNodeType.calculate,
        TriccNodeType.rhombus,
        TriccNodeType.not_available,
        "select_one yesno",
    )


def source_path_condition(source_node, yes=True):
    """Edge condition for Yes/No from a rhombus, yesno, or calculate."""
    from tricc_og.visitors.node_expression import get_not_available_expression, is_not_available

    expr = getattr(source_node, "expression", None)
    is_rhombus = isinstance(source_node, TriccSequence) and str(source_node.type) == str(
        TriccNodeType.rhombus
    )
    if is_rhombus and expr is not None:
        if isinstance(expr, str):
            parsed = transform_cql_to_operation(expr, context=f"{source_node.scv()}_path")
            expr = parsed if parsed is not None else expr
        truth = (
            expr
            if isinstance(expr, (TriccOperation, TriccReference, TriccStatic))
            else TriccOperation(TriccOperator.ISTRUE, [expr])
        )
        return truth if yes else TriccOperation(TriccOperator.NOT, [truth])
    if is_not_available(source_node):
        return get_not_available_expression(source_node, negate=not yes)
    if yes:
        return TriccOperation(TriccOperator.ISTRUE, [source_node])
    return TriccOperation(TriccOperator.ISFALSE, [source_node])


def get_yesno_edge_condition(source_node, clean_value):
    if clean_value in TRICC_YES_LABEL:
        return source_path_condition(source_node, yes=True)
    if clean_value in TRICC_NO_LABEL:
        return source_path_condition(source_node, yes=False)
    return None

   

def get_nodes(diagram, activity, project=None, replacement_map=None):
    graph = MultiDiGraph()
    # for all possible node type
    for tricc_type in TYPE_MAP:
        elm_list = get_tricc_type_list(diagram, TYPE_MAP[tricc_type]["objects"], tricc_type)
        attribute_names = TYPE_MAP[tricc_type]["attributes"]
        mandatory_attributes = TYPE_MAP[tricc_type]["mandatory_attributes"]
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
            
            # `attributes` used to be the TYPE_MAP list and was then overwritten
            # with this dict, so every element after the first read the previous
            # element's keys instead of the type's attribute list.
            # instance and repeat are identity, not type-specific attributes:
            # they belong to the scv, so every element kind can carry them.
            if node is not activity:
                node.instance, node.repeat = get_elm_scv_numbers(elm)
                if str(elm.attrib.get("repeat") or "").strip() == "-1" and node.repeat:
                    # local-only slot: no inheritance, no "already captured" skip (04)
                    node.attributes["repeat_local"] = True
            attributes = {
                **set_attribute(node, elm, mandatory_attributes, activity.attributes["id"], mandatory=True),
                **set_attribute(node, elm, attribute_names, activity.attributes["id"])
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
                if value and not isinstance(value, (TriccOperation, TriccStatic, TriccReference)):
                    parsed = transform_cql_to_operation(value, context=f"{node.scv()}_{a}")
                    if parsed is None:
                        # Leaving the raw CQL on the node hands a str to code that
                        # expects an operation; drop it and say so instead.
                        logger.warning(
                            f"{node.scv()}: could not parse {a} '{value}', ignored"
                        )
                    setattr(node, a, parsed)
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
        # `value` used to be assigned only for link/parent/id/source/target and
        # was never reset, so every other attribute (instance, repeat, priority,
        # ...) was read from the XML and then dropped, or leaked the previous
        # attribute's value.
        value = clean_link(attribute_value) if a == "link" else attribute_value
        if value is not None:
            value = remove_html(str(value).strip())
            if hasattr(node, a):
                setattr(node, a, value)
            else:
                attributes[a] = value
    return attributes


#: an authored repeat of -1 means "collect this again, the number does not
#: matter"; numbering from 100 keeps those clear of hand-written repeats.
AUTO_NUMBER_START = 100
_auto_numbers = {}
#: drawio element id -> {"instance": int|None, "repeat": int|None}, so resolving
#: the same element twice (node creation, then edge endpoints) gives one answer.
_elm_numbers = {}


def reset_scv_numbers():
    """Forget the auto-numbering; call between independent imports."""
    _auto_numbers.clear()
    _elm_numbers.clear()


def _next_auto_number(key):
    number = _auto_numbers.get(key, AUTO_NUMBER_START)
    _auto_numbers[key] = number + 1
    return number


def _parse_scv_number(attribute, raw, elm):
    if raw is None:
        return None
    try:
        number = int(str(raw).strip())
    except (TypeError, ValueError):
        logger.warning(
            f"{attribute}='{raw}' on {elm.attrib.get('id')} is not a number, ignored"
        )
        return None
    if number != -1:
        return number
    if attribute == "repeat":
        # -1 says only "do not inherit the previous value"; any free number does.
        return _next_auto_number(elm.attrib.get("link") or elm.attrib.get("name") or "")
    logger.warning(
        f"instance=-1 on {elm.attrib.get('id')} is not auto-numbered yet, ignored"
    )
    return None


def get_elm_scv_numbers(elm):
    """(instance, repeat) for a drawio element, resolved once and remembered."""
    elm_id = elm.attrib.get("id")
    if elm_id in _elm_numbers:
        cached = _elm_numbers[elm_id]
        return cached["instance"], cached["repeat"]
    numbers = {
        name: _parse_scv_number(name, elm.attrib.get(name), elm)
        for name in ("instance", "repeat")
    }
    if elm_id is not None:
        _elm_numbers[elm_id] = numbers
    return numbers["instance"], numbers["repeat"]


def get_elm_scv(elm, act_id):
    """scv of the node an element produces, instance and repeat included.

    Node creation and edge endpoints must agree, or an edge cannot find the node
    it points at.
    """
    system, code, _display, _code_input = get_elm_details(elm, act_id)
    odk_type = elm.attrib.get("odk_type")
    if odk_type in (str(TriccNodeType.start), str(TriccNodeType.activity_start)):
        # the container IS its start; changing its scv would rename the page
        instance = repeat = None
    else:
        instance, repeat = get_elm_scv_numbers(elm)
    return TriccRefMixin(
        system=system, code=code, instance=instance, repeat=repeat
    ).scv()


def clean_link(link):
    # link have the format "data:page/id,DiagramID"
    link_parts = link.split(",")
    if link_parts[0] == "data:page/id" and len(link_parts) == 2:
        return link_parts[1]


# TODO support group
# TODO support contained including images


def is_modifier_source(elm):
    """True if the edge source is a hint, help, or image box, not a flow node."""
    if elm is None:
        return False
    odk_type = elm.attrib.get("odk_type") or ""
    if odk_type.endswith("-message") or odk_type in (
        str(TriccNodeType.hint),
        str(TriccNodeType.help),
        "hint",
        "help",
    ):
        return True
    type_info = TYPE_MAP.get(odk_type) or {}
    if type_info.get("enrich"):
        return True
    style = elm.attrib.get("style") or ""
    return "image=data:image/" in style


def get_media(elm, target_obj, activity, project, parent_scv=None):
    style = elm.attrib.get("style")
    # IMAGE
    if style is not None and "image=data:image/" in style:
        image_attrib = style.split("image=data:image/")
        if image_attrib is not None and len(image_attrib) == 2:
            image_parts = image_attrib[1].split(",")
            if len(image_parts) == 2:
                payload = image_parts[1][:-1].encode("ascii")
                system, code, display, code_input = get_elm_details(elm, activity.attributes['id'])
                image_scv = TriccRefMixin(system=system, code=code).scv()
                set_attach_attr(target_obj, "data:image", image_scv)
                set_attach_attr(target_obj, "image", image_scv)
                parent = parent_scv
                if parent is None and hasattr(target_obj, "scv"):
                    parent = target_obj.scv()
                return add_concept(
                    project.code_systems, system, code, display, {
                        "data": payload,
                        'conceptType': "data:image",
                        'dataType': 'Document',
                        'parent': parent,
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
        option_code = None
        if source_id in replacement_nodes:
            if 'code' in replacement_nodes[source_id]:
                option_code = replacement_nodes[source_id]['code']
            source_id = replacement_nodes[source_id]['new_id']
        target_elm = get_mxcell(diagram, target_id)
        source_elm = get_mxcell(diagram, source_id)
        if target_elm is not None:
            target = get_elm_scv(target_elm, act_id)
        if source_id == activity.attributes['id']:
            source = activity.scv()
        elif source_elm is not None and source_elm.attrib.get('odk_type') == TriccNodeType.start:
            source = TriccRefMixin(system='cpg-common-processes', code=source_elm.attrib.get('process','registration')).scv()
        elif source_elm is not None:
            source = get_elm_scv(source_elm, act_id)
        if option_code is not None and source:
            select_node = activity.graph.nodes[source]["data"] if source in activity.graph else TriccReference(source)
            condition = TriccOperation(
                TriccOperator.SELECTED,
                [select_node, TriccStatic(option_code)],
            )
        if value is not None:
            value = remove_html(value)
        
        target_obj = get_graph_or_option(
            activity.graph,
            target,
            drawio_id=target_id,
            replacement_map=replacement_nodes,
        )
        source_in_graph = bool(source) and source in activity.graph
        target_in_graph = bool(target) and target in activity.graph

        if is_modifier_source(source_elm) and target_obj is not None:
            concept = get_message(source_elm, target_obj, activity, project, parent_scv=target)
            if not concept:
                concept = get_media(source_elm, target_obj, activity, project, parent_scv=target)
            if not concept:
                raise Exception(f"unrecognized source id {source_id}: {source_elm}")
        elif target_in_graph and source_in_graph:
            process_edge(source, target, value, project, diagram, media_path, activity, condition)
        elif source_elm is not None and target_obj is not None:
            concept = get_message(source_elm, target_obj, activity, project, parent_scv=target)
            if not concept:
                concept = get_media(source_elm, target_obj, activity, project, parent_scv=target)
            if not concept:
                raise Exception(f"unrecognized source id {source_id}: {source_elm}")
        elif source_elm is None:
            raise Exception(f"unrecognized target id {target_id}: {target_elm}")
        else:
            raise Exception(
                f"unrecognized target {target_id} ({target}); not in graph or options"
            )


def get_message(elm, target_obj, activity, project, parent_scv=None):
    tricc_type = elm.attrib.get("odk_type")
    act_id = activity.attributes['id']
    if tricc_type is not None:
        if tricc_type.endswith("-message"):
            tricc_type = tricc_type[:-8]
            system, code, display, code_input = get_elm_details(elm, act_id)
            message_scv = TriccRefMixin(system=system, code=code).scv()
            set_attach_attr(target_obj, tricc_type, message_scv)
            parent = parent_scv
            if parent is None and hasattr(target_obj, "scv"):
                parent = target_obj.scv()
            message_attributes = {
                'archetype': tricc_type,
                'parent': parent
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

