import logging
from tricc_og.builders.utils import generate_id
from tricc_og.models.base import TriccRefMixin, FlowType, TriccBaseModel, TriccActivity, TriccSegment, TriccIntervention, to_scv_str, TriccReference, TriccSequence, TriccTask, TriccRefMixin, SCV_INSTANCE_MARKER, SCV_REPEAT_MARKER
from tricc_og.models.operation import TriccOperation, and_join
from tricc_og.models.tricc import TriccNodeType
import networkx as nx
from networkx.exception import NetworkXNoCycle, NetworkXNoPath, NetworkXError

logger = logging.getLogger(__name__)
NODE_ID = '7636'


def iter_export_containers(project):
    """Containers whose graphs hold tasks, in process order.

    Prefer implementations (after transform) but keep author/process order.
    Interventions are wrappers and are skipped.
    """
    implementations = list(getattr(project, "implementations", None) or [])
    impl_by_scv = {c.scv(): c for c in implementations}
    seen = set()

    def take(container):
        scv = container.scv()
        if scv in seen:
            return None
        if impl_by_scv:
            if scv not in impl_by_scv:
                return None
            container = impl_by_scv[scv]
        seen.add(scv)
        return container

    for process in getattr(project, "order", None) or list(getattr(project, "segments", {}) or {}):
        for segment in (project.segments or {}).get(process, []):
            chosen = take(segment)
            if chosen is not None:
                yield chosen
    for activity in (project.activities or {}).values():
        if isinstance(activity, (TriccSegment, TriccIntervention)):
            continue
        chosen = take(activity)
        if chosen is not None:
            yield chosen
    for container in sorted(implementations, key=lambda c: c.scv()):
        if container.scv() not in seen:
            seen.add(container.scv())
            yield container


def _as_scv(node_or_scv):
    if isinstance(node_or_scv, str):
        return node_or_scv
    if hasattr(node_or_scv, "scv"):
        return node_or_scv.scv()
    return str(node_or_scv)


def get_archetype(node):
    if isinstance(node, TriccSequence):
        return TriccRefMixin(system='tricc_type', code=node.type)
    elif isinstance(node, TriccIntervention):
        return TriccRefMixin(system='tricc_type', code='intervention')
    elif isinstance(node, TriccSegment):
        return TriccRefMixin(system='tricc_type', code='segment')
    elif isinstance(node, TriccActivity):
        return TriccRefMixin(system='tricc_type', code='activity')
    elif (
        node.concept
        and node.concept.get('property')
    ):
        p = [p for p in node.concept['property'] if p['code']=='archetype']
        if p:
            archetype_scv = p[0]['valueString']
            return TriccRefMixin(system=get_system_from_scv(archetype_scv), code=get_code_from_scv(archetype_scv))
    
    return None

def get_element(graph, system, code, version=None, instance=None, white_list=None):
    try:
        if not white_list:
            # list(filter(lambda x: hasattr(x, 'attributes')  and  'id' in x.attributes and x.attributes == code, set_of_elements))
            ref = to_scv_str(
                code=code,
                system=system,
                version=version,
                instance=instance
            )
            match = graph.nodes[ref]
            if match:
                return match['data']
            if instance is None:
                matches = get_elements(graph, system, code, version)
                if matches:
                    matches = list(sorted(matches, instance, reverse=True))
                    if matches:
                        return matches[0]
        else:
            for n in white_list:
                if isinstance(n, tuple) and isinstance(n[1], dict) and 'data' in n[1]:
                    n = n[1]['data']
                if not issubclass(n.__class__, TriccBaseModel):
                    raise Exception (f"not expected object {n}")
                    return None
                if n.system == system and str(n.code) == str(code):
                    return n
            raise Exception(f"question {system}:{code} not found")
    except Exception as e:
        pass


def get_elements(graph, system, code, version=None):
    ref = TriccRefMixin(code=str(code), system=str(system), version=version).scv()
    return [n[1]['data'] for n in filter(lambda node:  node[0].startswith(ref), graph.nodes(data=True))]

def get_graph_node(graph, ref):
    traget_node = graph.nodes[ref]
    if 'data' in traget_node:
        return traget_node['data']
    else:
        raise Exception(f"cannot find {ref} in graph")


def _option_code_from_ref(ref):
    if not ref:
        return None
    code = get_code_from_scv(ref)
    if code:
        return code
    return _strip_scv_suffix(str(ref))


def find_option_in_graph(graph, ref):
    """Return the value_set concept dict for an option scv/code, or None."""
    if not ref:
        return None
    want_code = _option_code_from_ref(ref)
    want_system = get_system_from_scv(ref)
    for _, data in graph.nodes(data=True):
        node = data.get("data") if data else None
        if node is None:
            continue
        vs = (getattr(node, "attributes", None) or {}).get("value_set")
        if not isinstance(vs, dict):
            continue
        for include in (vs.get("compose") or {}).get("include") or []:
            if not isinstance(include, dict):
                continue
            include_system = include.get("system")
            for concept in include.get("concept") or []:
                if not isinstance(concept, dict):
                    continue
                if concept.get("code") != want_code:
                    continue
                if want_system and include_system and want_system not in str(include_system):
                    continue
                return concept
    return None


def get_graph_or_option(graph, ref, *, drawio_id=None, replacement_map=None):
    """Resolve a graph node, or an option stored on a select value_set.

    Options are not graph nodes. If `ref` is missing from the graph, look
    through select `value_set` concepts (and drawio replacement_map).
    """
    if ref and ref in graph:
        return graph.nodes[ref].get("data")
    option_ref = ref
    if drawio_id and replacement_map and drawio_id in replacement_map:
        option_ref = replacement_map[drawio_id].get("code") or option_ref
    return find_option_in_graph(graph, option_ref)


def set_attach_attr(target, key, value):
    """Set image/hint/help on a graph node or on a value_set option concept."""
    if target is None or value is None:
        return
    if hasattr(target, "attributes"):
        if target.attributes is None:
            target.attributes = {}
        target.attributes[key] = value
        return
    if isinstance(target, dict):
        target[key] = value
        props = target.setdefault("property", [])
        for prop in props:
            if prop.get("code") == key:
                prop["valueString"] = value
                return
        props.append({"code": key, "valueString": value})

def add_flow(
        graph,
        activity,
        from_,
        to_,
        label=None,
        flow_type=FlowType("SEQUENCE"),
        **kwargs
):
    attributes = { k: v for (k,v) in kwargs.items() if v} if kwargs else dict()
    if label:
        attributes['label'] = label
    if not isinstance(from_, (str, int)):
        from_ = from_.scv()
    if not isinstance(to_, (str, int)):
        to_ = to_.scv()
    graph.add_edge(
        from_,
        to_,
        flow_type=flow_type,
        activity=activity,
        **attributes
    )


def scv_to_reference(value):
    """Dotted form of an scv, so references and graph keys can be compared.

    ``get_elm_details`` splits a drawio name on its first dot into system and
    code, so ``etat.r.011`` becomes the node ``etat|r.011`` while every reference
    to it stays dotted.
    """
    return str(value).replace("|", ".")


#: archetypes whose value comes from outside the form, so a repeating activity
#: must not re-collect them
REPEAT_EXEMPT_ARCHETYPES = {"populate"}
#: display type of the populate archetype (the ``input`` alias)
REPEAT_EXEMPT_DISPLAY_TYPES = {"input"}


def node_archetype_code(node):
    """Archetype of a node, from the concept or from its attributes."""
    archetype = get_archetype(node)
    if archetype is not None and getattr(archetype, "code", None):
        return str(archetype.code)
    attribute = (getattr(node, "attributes", None) or {}).get("archetype")
    if attribute:
        return get_code_from_scv(str(attribute)) or str(attribute)
    return None


def inherits_activity_repeat(node):
    """Is `node` re-collected when the activity around it repeats?

    A repeat re-asks, so by default every node inside a repeated activity is
    collected again. Two kinds are exempt:

    - ``populate`` / ``input`` nodes, whose value is pre-filled rather than asked;
    - anything carrying an ``instance``, which is by definition a collect-once
      value that later occurrences inherit (see migration/04).
    """
    if getattr(node, "instance", None):
        return False
    if node_archetype_code(node) in REPEAT_EXEMPT_ARCHETYPES:
        return False
    display = getattr(node, "display_type", None)
    display_code = getattr(display, "code", None) if display is not None else None
    return str(display_code) not in REPEAT_EXEMPT_DISPLAY_TYPES


def instantiate_activity(activity, repeat):
    """Copy of `activity` identified by `repeat`, subgraph included.

    The activity repeat is propagated to its in-scope descendants and overrides a
    node-level repeat, so every collection inside the copy is a distinct field.
    No bridge/wait nodes are involved: in og an activity is a subgraph container,
    so entering and leaving it is the container boundary.
    """
    copy = activity.model_copy()
    copy.attributes = dict(getattr(activity, "attributes", None) or {})
    copy.repeat = repeat
    copy.graph = nx.MultiDiGraph()
    copy.starts = set()
    mapping = {}
    for scv, data in activity.graph.nodes(data=True):
        node = (data or {}).get("data")
        if node is None:
            continue
        if scv == activity.scv():
            new_node = copy
        elif inherits_activity_repeat(node):
            new_node = node.model_copy()
            new_node.attributes = dict(getattr(node, "attributes", None) or {})
            new_node.repeat = repeat
        else:
            new_node = node
        mapping[scv] = new_node.scv()
        copy.graph.add_node(new_node.scv(), data=new_node)
    for source, target, data in activity.graph.edges(data=True):
        copy.graph.add_edge(mapping[source], mapping[target], **data)
    for start in getattr(activity, "starts", None) or []:
        start_scv = start.scv() if hasattr(start, "scv") else str(start)
        moved = mapping.get(start_scv)
        if moved and moved in copy.graph:
            copy.starts.add(copy.graph.nodes[moved]["data"])
    if not copy.starts:
        copy.starts.add(copy)
    return copy


def bind_block_arguments(block, args, inherited=None):
    """Effective parameter values of one block call: call arg > intervention arg > default.

    ``inherited`` holds the intervention ``args`` (``tricc.yaml``), which oo binds into
    every block of the intervention.

    Unknown arguments and missing required parameters are reported, as oo does
    (``E_CALL_ARG_UNKNOWN`` / ``E_PARAM_REQUIRED``), and the call is still built.
    """
    params = {p["name"]: p for p in (block.attributes.get("params") or [])}
    values = {}
    for name, value in (args or {}).items():
        if name not in params:
            logger.error(f"E_CALL_ARG_UNKNOWN: block {block.scv()} has no parameter {name}")
        values[name] = value
    for name, param in params.items():
        if name in values:
            continue
        if inherited and name in inherited:
            values[name] = inherited[name]
        elif param.get("default") is not None:
            values[name] = param["default"]
        elif param.get("required"):
            logger.error(f"E_PARAM_REQUIRED: block {block.scv()} called without {name}")
        else:
            values[name] = None
    for name, param in params.items():
        options = param.get("options")
        if options and values.get(name) is not None and values[name] not in options:
            logger.error(
                f"E_PARAM_OPTION: block {block.scv()} {name}={values[name]!r} is not one of {options}"
            )
    return values


def block_args_key(values):
    return tuple(sorted((k, repr(v)) for k, v in (values or {}).items()))


def render_templates_in_place(container, values):
    """Render the ``{{param}}`` placeholders of a page that is not a block.

    An intervention page may declare ``params`` too (oo block-params §8): its values
    are the intervention ``args`` > the parameter default, bound once, in place.
    """
    from tricc_og.builders.yaml_to_tricc import render_placeholders, yaml_expr_to_cql
    from tricc_og.builders.cql_to_operation import transform_cql_to_operation

    for _, data in container.graph.nodes(data=True):
        node = data.get("data")
        if node is None or node is container:
            continue
        templates = (node.attributes or {}).pop("template", None) or {}
        for field, raw in templates.items():
            if field in ("display", "code"):
                setattr(node, field, render_placeholders(raw, values, expression=False))
            else:
                rendered = yaml_expr_to_cql(render_placeholders(raw, values, expression=True))
                parsed = transform_cql_to_operation(rendered, context=f"{node.scv()}_{field}")
                setattr(node, field, parsed if parsed is not None else rendered)


def instantiate_block(block, values, index):
    """Copy of a block page for one set of bound arguments.

    Mapping of oo blocks (20261111) onto og node reuse: oo clones the block for every
    call; og makes **one copy per distinct set of arguments** — two calls with the same
    arguments are the same content, so they reuse one container with two entries, the
    same way a shared activity does. ``{{param}}`` placeholders are rendered and the
    expressions parsed here. A field listed in the page ``outputs`` keeps its name;
    when ``outputs`` is a list, every other name is private to the copy (suffixed),
    so two copies cannot collide. ``outputs`` left out means every field is an output.
    """
    from tricc_og.builders.cql_to_operation import transform_cql_to_operation
    from tricc_og.builders.yaml_to_tricc import render_placeholders, yaml_expr_to_cql

    suffix = f"b{index}"
    copy = block.model_copy()
    copy.attributes = dict(block.attributes or {})
    copy.attributes["block_template"] = block.scv()
    copy.attributes["block_args"] = dict(values)
    copy.attributes.pop("block", None)
    copy.code = f"{block.code}_{suffix}"
    copy.graph = nx.MultiDiGraph()
    copy.starts = set()
    outputs = block.attributes.get("outputs")
    mapping = {}
    for scv, data in block.graph.nodes(data=True):
        node = (data or {}).get("data")
        if node is None:
            continue
        if scv == block.scv():
            mapping[scv] = copy.scv()
            copy.graph.add_node(copy.scv(), data=copy)
            continue
        new_node = node.model_copy()
        new_node.attributes = dict(getattr(node, "attributes", None) or {})
        templates = new_node.attributes.pop("template", None) or {}
        for field, raw in templates.items():
            if field in ("display", "code"):
                setattr(new_node, field, render_placeholders(raw, values, expression=False))
            else:
                rendered = yaml_expr_to_cql(render_placeholders(raw, values, expression=True))
                parsed = transform_cql_to_operation(
                    rendered, context=f"{new_node.scv()}_{field}"
                )
                setattr(new_node, field, parsed if parsed is not None else rendered)
        if (
            isinstance(outputs, list)
            and new_node.code not in outputs
            and not isinstance(new_node, TriccSequence)
        ):
            new_node.code = f"{new_node.code}_{suffix}"
        mapping[scv] = new_node.scv()
        copy.graph.add_node(new_node.scv(), data=new_node)
    for source, target, data in block.graph.edges(data=True):
        edge = dict(data)
        if edge.get("activity") == block.scv():
            edge["activity"] = copy.scv()
        copy.graph.add_edge(mapping[source], mapping[target], **edge)
    copy.starts.add(copy)
    return copy


def resolve_as_group(link_node, target):
    """Is the activity entered by this goto its own group? goto value > start value > yes."""
    for holder in (link_node, target):
        value = (getattr(holder, "attributes", None) or {}).get("as_group")
        if value is not None:
            return bool(value)
    return True


def reference_to_scv(value):
    """scv form of an authored reference: ``etat.r.011`` -> ``etat|r.011``.

    Mirrors ``get_elm_details``, which takes the first dotted segment of a drawio
    name as the system, so a reference resolves to the node it names.
    """
    text = str(value)
    if "|" in text:
        return text
    for prefix in ("pre_final.", "final.", "anchor."):
        # oo diagnosis names wrap the concept: final.CHE.B23.DE101 is CHE|final.B23.DE101
        if text.startswith(prefix):
            inner = reference_to_scv(text[len(prefix):])
            system, sep, code = inner.partition("|")
            return f"{system}|{prefix}{code}" if sep else f"{prefix}{inner}"
    system, separator, code = text.partition(".")
    return f"{system}|{code}" if separator else text


def is_ready_to_process(G, node, processed_nodes, stashed_nodes):
    references = []
    expression = getattr(node, "expression", None)
    if expression is not None and hasattr(expression, "get_references"):
        references = expression.get_references()  # gives only TriccReference
    previous_node_processed = [e[0] in processed_nodes #and 
        #(
            # not e[3].get('activity', None) or
            # not isinstance(e[3]['activity'], TriccActivity) or
            # e[3]['activity'].scv() in processed_nodes
            
        #)
        for e in list(G.in_edges(node.scv(), keys=True, data=True))]
    alarm = [ e[0] in processed_nodes and 
        isinstance(G.nodes[e[0]]['data'], TriccActivity) and e[3].get('activity', None) != G.nodes[e[0]]['data'] and
        e[3].get('activity', None) not in processed_nodes
        for e in list(G.in_edges(node.scv(), keys=True, data=True))
    ]

    # A CQL reference keeps the authored dotted form ("etat.r.011") while graph
    # keys are scv ("etat|r.011"), so a plain startswith never matched and the
    # node stayed blocked for good. Compare both in the dotted form.
    processed_dotted = [scv_to_reference(p) for p in processed_nodes]
    calculate_references_processed = (
            [
                any(p.startswith(scv_to_reference(r.value)) for p in processed_dotted)
                for r in references
            ]
                if references
                else [True])
    return all([
        *previous_node_processed,
        *calculate_references_processed
    ])

def _is_calculate_like(node):
    if isinstance(node, TriccSequence) and str(node.type) in (
        str(TriccNodeType.rhombus),
        str(TriccNodeType.calculate),
        str(TriccNodeType.count),
        str(TriccNodeType.add),
        str(TriccNodeType.exclusive),
        "rhombus",
        "calculate",
        "count",
        "add",
        "not",
    ):
        return True
    display = getattr(node, "display_type", None)
    code = str(getattr(display, "code", "") or "")
    if code in ("calculate", "rhombus", "count", "add", str(TriccNodeType.calculate)):
        return True
    arch = str((getattr(node, "attributes", None) or {}).get("archetype") or "")
    return "logic" in arch


def iter_isolated_calculates(G, start_scv):
    """Calculates/rhombus with no in-edges (oo activity.calculates)."""
    start_scv = _as_scv(start_scv)
    for n, data in G.nodes(data=True):
        if n == start_scv:
            continue
        node = data.get("data") if data else None
        if node is None or not _is_calculate_like(node):
            continue
        if not list(G.in_edges(n)):
            yield n


def resolve_graph_ref(G, ref):
    if ref is None:
        return []
    if hasattr(ref, "scv"):
        scv = ref.scv()
        if scv in G:
            return [G.nodes[scv]["data"]]
        ref = scv
    ref = str(ref)
    if ref in G:
        return [G.nodes[ref]["data"]]
    code = get_code_from_scv(ref) or ref.split("::")[0]
    system = get_system_from_scv(ref)
    found = []
    for n, data in G.nodes(data=True):
        node = data.get("data") if data else None
        if node is None:
            continue
        if n == ref or (code and n.endswith("|" + code)):
            found.append(node)
            continue
        if getattr(node, "code", None) == code:
            if not system or getattr(node, "system", None) in (system, "default", None):
                found.append(node)
    return found


def _collect_node_refs(G, node):
    refs = []
    expr = getattr(node, "expression", None)
    if expr is not None and hasattr(expr, "get_references"):
        refs.extend(expr.get_references())
    app = getattr(node, "applicability", None)
    if app is not None and hasattr(app, "get_references"):
        refs.extend(app.get_references())
    scv = node.scv() if hasattr(node, "scv") else None
    if scv and scv in G:
        for u, v, k, data in G.in_edges(scv, keys=True, data=True):
            cond = (data or {}).get("condition")
            if cond is not None and hasattr(cond, "get_references"):
                refs.extend(cond.get_references())
        for u, v, k, data in G.out_edges(scv, keys=True, data=True):
            cond = (data or {}).get("condition")
            if cond is not None and hasattr(cond, "get_references"):
                refs.extend(cond.get_references())
    return refs


def add_dangling_node(G, node, processed_nodes, stashed_nodes):
    """Stash calculates referenced by this node but not on the walked path."""
    for r in _collect_node_refs(G, node):
        raw = r.value if isinstance(r, TriccReference) else r
        for element in resolve_graph_ref(G, raw):
            element_scv = element.scv()
            if element_scv not in processed_nodes and element_scv not in stashed_nodes:
                logger.debug(
                    "add_dangling_node::{}: stashed {} ({})".format(
                        node.get_name() if hasattr(node, "get_name") else str(node),
                        element_scv,
                        len(stashed_nodes),
                    )
                )
                stashed_nodes.insert_at_bottom(element_scv)


def walktrhough_tricc_node_processed_stached(G, scv, callback, processed_nodes, stashed_nodes, strategy,
                                             warn=False, node_path=[], **kwargs):
    scv = _as_scv(scv)
    logger.debug(f"walkthrough({len(stashed_nodes)}|{len(processed_nodes)})::{callback.__name__}::{scv}")
    if scv not in G:
        logger.warning(
            f"walk skipped {scv}: not in this graph "
            f"(stashed from another activity/segment?)"
        )
        if scv in stashed_nodes:
            stashed_nodes.remove(scv)
        return
    node = G.nodes[scv]['data']
    call_kwargs = dict(kwargs)
    df_survey = call_kwargs.pop("df_survey", None)
    df_choices = call_kwargs.pop("df_choices", None)
    call_kwargs.pop("node_path", None)
    call_kwargs.pop("warn", None)
    if (
        callback(
            G,
            node,
            processed_nodes,
            df_survey,
            df_choices,
            stashed_nodes=stashed_nodes,
            out_strategy=strategy,
            **call_kwargs
        )
    ):
        node_path.append(node)
        # node processing succeed
        if scv not in processed_nodes:
            processed_nodes.add(scv)
            logger.debug("{}::{}: processed ({})".format(callback.__name__, node.get_name(), len(processed_nodes)))
        if scv in stashed_nodes:
            stashed_nodes.remove(scv)
        # reorder_node_list(stashed_nodes, node.group)
        for s in list(G.successors(scv)):
            if s not in processed_nodes and s not in stashed_nodes:
                logger.debug("{}::{}: successor stashed({})".format(callback.__name__, node.get_name(), len(stashed_nodes)))
                stashed_nodes.insert_at_bottom(s)
        add_dangling_node(G, node, processed_nodes, stashed_nodes)
    else:
        add_dangling_node(G, node, processed_nodes, stashed_nodes)
        if scv not in processed_nodes and scv not in stashed_nodes:
            stashed_nodes.insert_at_bottom(node.scv())
            logger.debug("{}::{}: stashed({})".format(callback.__name__, node.get_name(), len(stashed_nodes)))

def walktrhough_tricc_processed_stached(G, start, callback, processed_nodes, stashed_nodes, strategy,
                                        warn=False, node_path=[], **kwargs):
    start = _as_scv(start)
    for isolated in iter_isolated_calculates(G, start):
        if isolated not in processed_nodes and isolated not in stashed_nodes:
            stashed_nodes.insert_at_bottom(isolated)
    walktrhough_tricc_node_processed_stached(G, start, callback, processed_nodes, stashed_nodes, strategy,
                                             warn=False, node_path=node_path, **kwargs)
    next_node = None
    prev_node = None
    loop_count = 0
    # a node can be stashed several times before its predecessors are done; a fixed
    # 1000 was too few for Global ALMANACH pages (hundreds of nodes)
    max_loops = max(1000, 20 * G.number_of_nodes())
    while stashed_nodes and loop_count < max_loops:
        next_node = stashed_nodes.pop()
        if prev_node == next_node:
            logger.warning("Detected potential loop in graph traversal, continuing...")
            break  # Exit the loop instead of crashing
        walktrhough_tricc_node_processed_stached(G, next_node, callback, processed_nodes, stashed_nodes, strategy,
                            warn=False, node_path=node_path, **kwargs)
        prev_node = next_node
        loop_count += 1
    if loop_count >= max_loops:
        stuck = list(stashed_nodes)[:5]
        logger.error(
            f"Maximum loop iterations reached in graph traversal from {start}; "
            f"still waiting: {stuck}"
        )

#def export_tricc_operation(t_o, orderd_set_available_scv, export_strategy):
    # find the convertor from the strategy based on the operator
    # for all reference that are TriccOperation, recursive call
    # for all refernece that are TriccReference, find the most recent instance in orderd_set_available_scv
    # for all triccValue, just use them as is
    # error for all other type
    # call the convertor with the list of refrence
def save_graphml(G, start_node, filename, remove_dandling=True):
    graph = G.copy()
    # Get hierarchical layout
    pos = hierarchical_pos(graph, start_node)
    for node, attr in list(graph.nodes(data=True)):
        if node not in pos:
            if remove_dandling:
                graph.remove_node(node)
            else:
                pos[node] = (-1, -1)
        if node in pos:
            tricc_node = attr['data']
            #graph.nodes[node]['viz'] = {'position': {'x': pos[node][0], 'y': pos[node][1]}}
            graph.nodes[node]['x'] = pos[node][0]
            graph.nodes[node]['y'] = pos[node][1]
            graph.nodes[node]['label'] = tricc_node.display
            del graph.nodes[node]['data']
        
    for edge in graph.out_edges(keys=True, data=True):
        edge[3]['flow_type'] = str(edge[3]['flow_type'])
        if edge[3]['activity']:
            edge[3]['activity'] = edge[3]['activity'].scv()
        else:
            del edge[3]['activity']
        if 'condition' in edge[3] and edge[3]['condition']:
            edge[3]['condition'] = str(edge[3]['condition'])
        
    # Draw the graph
    nx.write_gexf(graph, f"{filename}.gexf")

def hierarchical_pos(G, root, width=1., pos=None, vert_gap=0.2, vert_loc=0.0, xcenter=0.5):
    if not pos:
        pos = {root: (xcenter, vert_loc)}
    neighbors = [e[1] for e in G.out_edges(root)]
    if len(neighbors) != 0:
        dx = width / len(neighbors) 
        nextx = xcenter - width/2
        for neighbor in neighbors:
            if all([e[0] in pos for e in G.in_edges(neighbor)]):
                nextx += dx
                if neighbor in pos:
                    deltax = pos[neighbor][0] - nextx
                    deltay = pos[neighbor][1] - vert_loc + vert_gap
                    logger.warning(f"pos already updated {neighbor}: {deltax}:{deltay}")
                    if deltax > 0:
                        pos[neighbor] = (nextx, vert_loc - vert_gap)     
                else:
                    pos[neighbor] = (nextx, vert_loc - vert_gap)
                    hierarchical_pos(G, neighbor, pos=pos, width=dx, vert_gap=vert_gap, 
                                            vert_loc=vert_loc-vert_gap, xcenter=nextx)
            else:
                pass
    
    return pos



def import_mc_flow_from_activities(impl_graph, start, order):
    qs_processed = {}
    # looping on all activity
    for node_id, attr in dict(impl_graph.nodes(data=True)).items():
        node = attr['data']
        if isinstance(node, TriccActivity) and node.attributes.get('expended', False)==False:
            qs_processed = attempt_import_mc_flow_from_activity(
                node,
                impl_graph,
                start,
                qs_processed,
                order
            )
    # get the QS that have new instance to extend (QS with [] as value are filtered out)
    filtered_qs = dict((k, v) for k, v in qs_processed.items() if v)
    # process QS as long as there is unprocessed qs
    while len(filtered_qs) > 0:
        for qs_code, instances in filtered_qs.items():
            instances_copy = instances.copy()
            for instance in instances_copy:
                # we remove the instance to be processed from the list
                qs_processed[qs_code].remove(instance)
                # we tried again, if it fail it will be added again on qs_processed
                qs_processed = attempt_import_mc_flow_from_activity(
                    instance,
                    impl_graph, start,
                    qs_processed,
                    order,
                    qs_impl=instances
                )
        filtered_qs = dict((k, v) for k, v in qs_processed.items() if v)


def attempt_import_mc_flow_from_activity(node, impl_graph, start, qs_processed, order, qs_impl=None):

    unprocessed = import_mc_flow_from_activity(
        node, impl_graph, start, qs_processed, qs_impl
    )
    # adding empty list to know that this node was processed once 
    # and may need to be reprocessed if another instance if found later
    if node.code not in qs_processed:
        qs_processed[node.code] = []
    if unprocessed:
        qs_processed = merge_dict_lists(unprocessed, qs_processed)
    else:
        # adding the activity graph may have created loops
        new_activities = unloop_from_node(impl_graph, start, order)
        # new activity from unlooping are not extended so we will need to do that later
        if new_activities:
            qs_processed = merge_dict_lists(qs_processed, new_activities)
    return qs_processed
            

def import_mc_flow_from_activity(node, impl_graph, start, qs_processed, qs_impl=[]):
    # getting node defintion
    
    # for each unextended instance of the question sequence,
    # we extend it by adding the contained node and the ActuvityEnd
    unprocessed = {}
    # don't load the QS if the start node is isolated/dangling
    # because when creatin the implementation graph every QS 
    # got at least one instance, it makes no sense to extend it now 
    # and could messup the unlooping
    unprocessed_from_expend = expend_impl_activity(
        node,
        impl_graph,
        start,
        qs_processed
    )
    if unprocessed_from_expend:
        unprocessed = merge_dict_lists(
            unprocessed,
            unprocessed_from_expend
        )
    return unprocessed


def expend_impl_activity(
    node, impl_graph, start, qs_processed
):
    new_activity_instances = {}

    if "expended" in node.attributes and node.attributes["expended"]:
        return {}
    # avoid expending an activity not connected to main start
    
    # make_implementation_gaph(impl_graph, node, True)
    
    output = node.attributes.get('output', None)
    output_def = output.instantiate
    # WIP: I need to inject a subgraph but somehow keep the actiitvy
    

    try:
        # will raise an exception if no path found
        paths = list(
            nx.node_disjoint_paths(impl_graph, start.scv(), node.scv())
        )
    # if QS start not attached to start, SHOULD NOT be use
    except NetworkXNoPath:
        return {node.code: [node]}
    except Exception as e:
        logger.error(f"unexpected error {e}")
        exit(-1)
    activity_label = node.display + (("::" + str(node.instance)) if node.instance else '')
    node_def = node.instantiate
    logger.info(f"loading Activity {activity_label}")
    # add node to graph (if any new)
    node.attributes["expended"] = True
    i_nodes = [
        (node.scv(), {"data": node},)
    ]
    if output:
        i_nodes.append((output.scv(), {"data": output},))
    qs_nodes = [a['data'] for (n, a) in node_def.graph.nodes(data=True)]
    # for activity (not segments), 
    # remove the start node because it is also the activity itself
    if node_def in qs_nodes:
        qs_nodes.remove(node_def)
    # remove output_def because it has a dedicated management
    if output_def:
        qs_nodes.remove(output_def)
    # getting the list of the nodes instance that need to be used inside the QS, 
    # make new instance if none found
    
    for n in qs_nodes:
        existing_node_instance = get_most_probable_instance(
            impl_graph,
            paths,
            n.system,
            n.code,
            n.version,
            start=node,
            #force_new=(node.instance > 1)
        )
        if existing_node_instance:
            i_nodes.append(existing_node_instance)
        else:
            new_instance = n.make_instance()
            i_nodes.append((new_instance.scv(),{'data':new_instance},))
    impl_graph.add_nodes_from(i_nodes)
    edges_def = list(node_def.graph.out_edges(keys=True, data=True))
    for e in edges_def:
        u = node_def.graph.nodes[e[0]]['data']
        imp_u = get_element(impl_graph, u.system, u.code, u.version, white_list=i_nodes)
        if(
            isinstance(imp_u, TriccActivity) and
            imp_u != node
        ):
            if imp_u.attributes.get('expended', False):
                u_output = imp_u.attributes.get('output', None)
                if u_output:
                    if u_output.scv() not in node.graph:
                        node.graph.add_node(u_output.scv(), data=u_output)
                    imp_u = u_output
            else:
                if imp_u.code not in new_activity_instances:
                    new_activity_instances[str(imp_u.code)] = []
                new_activity_instances[str(imp_u.code)].append(imp_u)
        
        v = node_def.graph.nodes[e[1]]['data']
        imp_v = get_element(impl_graph, v.system, v.code, v.version, white_list=i_nodes)
        
        data = {}
        for key, value in e[3].items():
            data[key] = value if key != 'activity' else node
        impl_graph.add_edge(imp_u.scv(), imp_v.scv(), **data)
    
    # add calculate
    # rebase node following the QS after the result (before adding the internal QS nod
    if output:
        rebase_edges(impl_graph, node, output)
    return new_activity_instances


def get_most_probable_instance(
    graph, paths, system, code, version=None, start=None, force_new=False
):
    nodes = get_elements(graph, system, code)
    score = {}
    if nodes and not force_new:
        # look if the exisitng instance of the inner node are already 
        # in a path leading to the QS start, 
        # if it the case it would for sure lead to a loop

        for n in nodes:
            score[n] = len(graph.out_edges(n.scv()))
            if any(n.scv() in path for path in paths):
                score[n] = 1000
            if start:
                try:
                    # if path found it will lead to a loop
                    sub_paths = list(
                        nx.node_disjoint_paths(graph, n.scv(), start.scv())
                    )
                    score[n] = 1000
                except:
                    score[n] += len(graph.in_edges(n.scv()))
        best = min(nodes, key=lambda n: score[n])
                
        if score[best] < 1000:
            return (best.scv(), {"data": best})
    # no instance found that won't lead to a loop
    # then create a new one
    if nodes:
        new = nodes[0].make_instance(sibling=True)
        graph.add_node(new.scv(), data=new)
        return (new.scv(), {"data": new})
    else:

        logger.debug(f"node not found {to_scv_str(system, code, version)}")


def get_concept_from_project(project, code):
    return next((c for cs in project.code_systems.values() for c in cs.get('concept', []) if c.get('code') == code), None)


def make_implementation_gaph(impl_graph, activity_instance, reuse_instance=False):
    activity = activity_instance.instantiate
    if not activity:
        raise Exception(f"need an activity instance for {activity_instance.scv()}")
    output = activity_instance.attributes.get('output', None)
    for node_hash, attr in activity.graph.nodes(data=True):
        node = attr["data"]
        # Create a new custom node with the same attributes
        if node == output.instantiate:
            impl_node = output
        elif ( reuse_instance or node == output) and node.instances:
            impl_node = node.instances[0]
        else:
            impl_node = node.make_instance()
        # Add custom node to the new graph with the same node id
        impl_graph.add_node(impl_node.scv(), data=impl_node)
    for u, v, data in activity.graph.out_edges(data=True):
        u_impl = activity.graph.nodes[u]["data"].instances[-1]
        v_impl = activity.graph.nodes[v]["data"].instances[-1]
        impl_graph.add_edge(u_impl.scv(), v_impl.scv(), **data)


def make_main_implementation(project):
    # Create an activity to host the main implementation graph
    main = TriccActivity(
        code=project.code,
        system=project.system,
        display=project.title,
    )
    # create a start node for main activity
    start_node = TriccSequence(
        code=generate_id("ms"),
        system="sequence",
        type="start"
    )
    start_node = start_node.make_instance()
    main.starts.add(start_node)

    main.graph.add_node(start_node.scv(), data=start_node)
        
    previous_bridge = start_node
        # Walk through each process in order
    for proc in project.order:
        if proc not in project.segments:
            continue
    
        # Bridge node for this process group: ensure all previous done before next
        bridge_node = TriccSequence(
            code=generate_id("mb"+proc),
            system="sequence",
            type="bridge"
        )
        bridge_node = bridge_node.make_instance()
        main.graph.add_node(bridge_node.scv(), data=bridge_node)

        # Add all segments in parallel for this process
        for activity in project.segments[proc]:
            impl_activity = activity.make_instance()
            main.graph.add_node(impl_activity.scv(), data=impl_activity)
            add_flow(main.graph, None, previous_bridge.scv(), impl_activity.scv())
            add_flow(main.graph, None, impl_activity.scv(), bridge_node.scv())

                # Ensure instances of all nodes of this activity exist in impl graph
            #make_implementation_gaph(main.graph, activity.graph)
            # for each  of the activity.starts, add start to main.graph and make an edge from the bridge node and this start
            # for start_node in activity.starts:
            #     # Add start node to main graph if not already present
            #     start_inst = start_node.instances[-1] if start_node.instances else start_node
            #     if start_inst:
            #     # Connect bridge to this start
            #         add_flow(main.graph, None, previous_bridge.scv(), start_inst.scv())
            #     else:
            #         logger.error(f"no start node found for {activity.code}")
            # # Activity output (if defined)
            # ends = get_end_nodes(activity)

            # for end in ends:
            #     output_inst = end.instances[-1] if end and end.instances else None
            #     if output_inst:
            #         add_flow(main.graph, None, output_inst, bridge_node)
            #     else:
            #         logger.error(f"no end node found for {activity.code}")

        # This bridge becomes the dependency for the next process group
        previous_bridge = bridge_node
    
    return main
    
    
    



# Unlooping function
# unlooping my only work if the loop are compose of edges with different context (case 1)
# in case the loop is within a context then it might be harder to unloop them (case 2)
# case 1: look for an edge that lead to a node that don't have an edge from the same context
# going back to the loop

def merge_dict_lists(dict1, dict2):
    result = dict1.copy()
    for key, value in dict2.items():
        if key in result:
            result[key] = result[key] + value
        else:
            result[key] = value
    return result


def _strip_scv_suffix(part):
    """Drop the ``::instance`` and ``#repeat`` tail from an scv segment."""
    return part.split(SCV_INSTANCE_MARKER)[0].split(SCV_REPEAT_MARKER)[0]


def get_code_from_scv(scvi):
    sc = scvi.split("|")
    if len(sc) > 1:
        return _strip_scv_suffix(sc[1])

def get_system_from_scv(scvi):
    sc = scvi.split("|")
    if len(sc) > 1:
        return sc[0]
    
def get_instance_from_scv(scvi):
    sc = scvi.split(SCV_INSTANCE_MARKER)
    if len(sc) > 1:
        return sc[1].split(SCV_REPEAT_MARKER)[0]

def get_repeat_from_scv(scvi):
    sc = scvi.split(SCV_REPEAT_MARKER)
    if len(sc) > 1:
        return sc[1]

def get_version_from_scv(scvi):
    sc = scvi.split("|")
    if len(sc) > 2:
        return _strip_scv_suffix(sc[2])
    
#unloop scores
UNLOOP_SCORE_CALCULATE = 1007
UNLOOP_SCORE_ASSOCIATION = 1003
UNLOOP_SCORE_ISOLATION = 1001
UNLOOP_SCORE_EXPENDED_ACTIVITY = 477
UNLOOP_SCORE_ACTIVITY = 493
UNLOOP_SCORE_INSTANCE_0 = 3
UNLOOP_SCORE_INSTANCE_1P = 0
UNLOOP_SCORE_EDGE_MULTIPLE_ACTIVITY = 11
UNLOOP_SCORE_SUB_EDGE = 91
UNLOOP_SCORE_TO_OTHER_NODE_OTHER_ACTIVITY = 7
UNLOOP_SCORE_TO_OTHER_NODE_SAME_ACTIVITY = 1
UNLOOP_SCORE_FROM_SAME_ACTIVITY = 5
UNLOOP_SCORE_REVERSE_ORDER = 3
UNLOOP_SCORE_NOT_IN_ORDER = 0


#: unloop copies are re-asks inside one segment: a repeat, numbered from here so they
#: cannot collide with authored repeats (small numbers) nor ``repeat=-1`` (from 100).
#: The instance slot is not used: it means "segment" (migration/19).
UNLOOP_REPEAT_START = 200
_unloop_repeats = {}


def unloop_copy(node):
    """Copy of ``node`` that breaks a loop inside a segment (migration/19)."""
    key = (node.system, node.code, node.version, node.instance)
    _unloop_repeats[key] = _unloop_repeats.get(key, UNLOOP_REPEAT_START - 1) + 1
    copy = node.model_copy()
    copy.attributes = dict(getattr(node, "attributes", None) or {})
    copy.attributes["unloop_of"] = node.scv()
    copy.repeat = _unloop_repeats[key]
    if isinstance(node, TriccActivity):
        copy.graph = node.graph
    return copy


def unroll_cycles(graph, start, max_rounds=200):
    """Break every cycle reachable from ``start`` by unrolling it once (migration/19).

    For each cycle, ``find_cycle`` gives the back edge ``u -> v`` last. The loop body
    (the cycle's nodes, ``v`` … ``u``) is copied as a **repeat** (a re-ask inside the
    segment; ``unloop_copy``), ``u -> v`` is redirected to the copy of ``v``, the copies
    keep their exits to the rest of the flow, and the copy of the back edge is dropped:
    the body runs at most twice. A container on the loop is instantiated as a repeat
    (``instantiate_activity``); the new containers are returned for the export.
    """
    new_containers = []
    limit = max(200, 5 * graph.number_of_nodes())
    for _ in range(max_rounds):
        try:
            cycle = nx.find_cycle(graph, start.scv())
        except NetworkXNoCycle:
            return new_containers
        if graph.number_of_nodes() > limit:
            # overlapping loops grow the graph exponentially when unrolled one by one
            logger.error(
                f"unroll stopped in {start.scv()}: the graph grew past {limit} nodes; "
                f"the loop through {cycle[-1][1]} is left as authored"
            )
            return new_containers
        back = cycle[-1]
        body = [edge[0] for edge in cycle]
        mapping = {}
        for scv in body:
            node = graph.nodes[scv]["data"]
            if isinstance(node, TriccActivity) and node is not start:
                copy = unloop_copy(node)
                copy = instantiate_activity(node, copy.repeat)
                new_containers.append(copy)
            else:
                copy = unloop_copy(node)
            mapping[scv] = copy.scv()
            graph.add_node(copy.scv(), data=copy)
        for scv in body:
            for _, target, key, data in list(graph.out_edges(scv, keys=True, data=True)):
                if (scv, target) == tuple(back[:2]):
                    continue  # the copy does not loop again
                graph.add_edge(mapping[scv], mapping.get(target, target), **dict(data))
        u, v = back[0], back[1]
        for _, target, key, data in list(graph.out_edges(u, keys=True, data=True)):
            if target == v:
                graph.remove_edge(u, v, key)
                graph.add_edge(u, mapping[v], **dict(data))
        logger.info(f"loop through {v} unrolled once ({len(body)} node(s) copied)")
    logger.error(f"unroll gave up after {max_rounds} loops from {start.scv()}")
    return new_containers


def unloop_from_node(graph, start, order):
    no_cycle_found = True
    new_activity_instances = {}
    while no_cycle_found:
        try:
            loop = list(nx.find_cycle(graph, start.scv()))
            old_edge = []
            scores = {}
            # looking for edge that once replace with a new node will open the loop
            # meaning that the context of the node is not going back to the loop
            # lower the score will be more likely will be the unlooping
            for e in loop:
                e_data = graph.get_edge_data(e[0], e[1])
                out_edge = list(graph.out_edges(e[0], keys=True, data=True))
                in_edge = list(graph.in_edges(e[1], keys=True, data=True))
                # avoid moving instance > 1 of e[1] for e TODO
                scores[e[0]] = (
                    UNLOOP_SCORE_INSTANCE_1P
                    if (graph.nodes[e[1]]["data"].instance or 1) > 1
                    else UNLOOP_SCORE_INSTANCE_0
                )
                # activity end cannot be duplicated
                to_node = graph.nodes[e[1]]["data"]
                edges_activities = set(d["activity"] for k, d in e_data.items())
                if len(edges_activities) > 1:
                    scores[e[0]] += UNLOOP_SCORE_EDGE_MULTIPLE_ACTIVITY
                display = getattr(to_node, "display_type", None)
                if display is not None and display.system == "tricc_type" and display.code == 'output':
                    scores[e[0]] += UNLOOP_SCORE_CALCULATE
                if isinstance(to_node, TriccActivity):
                    if to_node.attributes.get('expended', False):
                        scores[e[0]] += UNLOOP_SCORE_EXPENDED_ACTIVITY
                    else:
                        scores[e[0]] += UNLOOP_SCORE_ACTIVITY
                if all([d["flow_type"] != "SEQUENCE" for k, d in e_data.items()]):
                    scores[e[0]] += UNLOOP_SCORE_ASSOCIATION
                for oe in out_edge:
                    # avoid duplicating edge that is duplicated with
                    # an edge from an activity involved in the loop
                    if e[1] != oe[1] and nx.has_path(graph, oe[1], e[1]):
                        scores[e[0]] += UNLOOP_SCORE_SUB_EDGE
                    elif oe[1] != e[1]:
                        if oe[3]['activity'] in edges_activities:
                            scores[e[0]] += UNLOOP_SCORE_TO_OTHER_NODE_SAME_ACTIVITY
                        else:
                            scores[e[0]] += UNLOOP_SCORE_TO_OTHER_NODE_OTHER_ACTIVITY
                # add a score for edge going to the to edge from the same activity but different node
                for ie in in_edge:
                    if (
                        ie[0] != start.scv()
                        and ie[0] != e[0]
                        and ie[3]["flow_type"] == "SEQUENCE"
                        and (ie[3]["activity"] in edges_activities)
                    ):
                        scores[e[0]] += UNLOOP_SCORE_FROM_SAME_ACTIVITY
                    # avoid dandling
                # check if cutting the node will make it dandling
                if nx.has_path(graph, start.scv(), e[0]):
                    buffer = []
                    for ie in in_edge:
                        if ie[:2] == e[:2]:
                            buffer.append(ie)
                            graph.remove_edge(*ie[:3])
                    if not nx.has_path(graph, start.scv(), e[1]):
                        scores[e[0]] += UNLOOP_SCORE_ISOLATION
                    for be in buffer:
                        graph.add_edge(*be[:2], **be[3])
                else:
                    pass
                # add 1 to the score if the edge goes according to fullorder
                id1 = get_code_from_scv(e[0])
                id2 = get_code_from_scv(e[1])
                # if id2 is a QS, avoid unlooping
                if order:
                    if id2 not in order:
                        scores[e[0]] += UNLOOP_SCORE_NOT_IN_ORDER
                    elif id1 in order and order.index(id2) < order.index(id1):
                        scores[e[0]] += UNLOOP_SCORE_REVERSE_ORDER
                # the lowest score is cut (it used to be chosen only when an order was given)
                if not old_edge or scores[old_edge[0]] >= scores[e[0]]:
                    old_edge = e
            if min(scores.values()) > 999:
                logger.warning(f"unloop with high min score {min(scores.values())} for {old_edge}, {max(scores.values())}")
            # find the edge data, it includes activity
            # create another instance of the target node
            old_node = graph.nodes[old_edge[1]]["data"]
            new_node = unloop_copy(old_node)
            if isinstance(old_node, TriccActivity):
                if old_node.code not in new_activity_instances:
                    new_activity_instances[str(old_node.code)] = []
                new_activity_instances[str(old_node.code)].append(new_node)

            graph.add_node(new_node.scv(), data=new_node)
            # replace all edges between those node with the same from / to
            out_edge = list(graph.out_edges(old_edge[0], keys=True, data=True))
            activities = set()
            for se in out_edge:
                if se[1] == old_edge[1]:
                    graph.remove_edge(*se[:3])
                    # save the activity even None
                    activities.add(se[3].get('activity', None))
                    # create new edge
                    graph.add_edge(se[0], new_node.scv(), **se[3])
            out_edge = []
            # we will move the edge from the same activity from the old to the new node
            if ( 
                isinstance(old_node, TriccActivity) and
                old_node.attributes.get('expended', False)
            ):
                old_output = old_node.attributes.get('output', None)
                if old_output:
                    out_edge = list(graph.out_edges(old_output.scv(), keys=True, data=True))
            if not out_edge:
                out_edge = list(graph.out_edges(old_edge[1], keys=True, data=True))
            for se in out_edge:
                if se[3].get('activity', None) in activities:
                    graph.remove_edge(*se[:3])
                    # create new edge
                    graph.add_edge(new_node.scv(), se[1], **se[3])
            # # Move ASSOCIATION edges to the new node
            # for ie in list(graph.in_edges(old_edge[1], keys=True, data=True)):
            #     if ie[3].get('flow_type') == FlowType.ASSOCIATION:
            #         graph.remove_edge(*ie[:3])
            #         graph.add_edge(ie[0], new_node.scv(), **ie[3])

            # for oe in list(graph.out_edges(old_edge[1], keys=True, data=True)):
            #     if oe[3].get('flow_type') == FlowType.ASSOCIATION:
            #         graph.remove_edge(*oe[:3])
            #         graph.add_edge(new_node.scv(), oe[1], **oe[3])

        except NetworkXNoCycle:
            no_cycle_found = False
    return new_activity_instances


def rebase_edges(graph, old_node, new_node):
    # get all edges from old node
    node_edges = [e for e in graph.out_edges(old_node.scv(), keys=True, data=True) if e[3].get('activity', None ) != old_node]
    # assign each one to the new node
    for e in node_edges:
        graph.remove_edge(*e[:3])
        data = e[3].copy()
        # update condition
        if "condition" in data and data["condition"]:
            ref = f'"{old_node.instantiate.scv() if old_node.instantiate else old_node.scv()}"'
            if ref in data["condition"]:
                data["condition"] = data["condition"].replace(
                    ref,
                    f'"{new_node.instantiate.scv() if new_node.instantiate else new_node.scv()}"',
                )
        graph.add_edge(new_node.scv(), e[1], **data)


def process_reference(graph, node, processed_nodes, warn=False):
    # Process references in node's attributes and add reference edges to the graph
    attributes = ['relevance', 'trigger', 'constraint', 'default', 'expression', 'applicability']
    for attr in attributes:
        value = getattr(node, attr, None)
        if isinstance(value, (TriccOperation, TriccReference)):
            if not process_operation_reference(graph, value, node, processed_nodes, warn):
                return False
    return True


def process_operation_reference(graph, operation, node, processed_nodes, warn=False):
    # Get all references from the operation
    refs = operation.get_references()
    for ref in refs:
        if isinstance(ref, TriccReference):
            ref_scv = ref.value
            if ref_scv in processed_nodes:
                # Add reference edge from referenced node to this node
                # Activity is the node's context (target node context)
                activity = getattr(node, 'context', None)
                if isinstance(activity, TriccActivity):
                    activity = activity
                else:
                    activity = None  # or find the activity somehow
                add_flow(graph, activity, ref_scv, node.scv(), flow_type=FlowType.ASSOCIATION)
            else:
                if warn:
                    logger.debug(f"Reference {ref_scv} not yet processed for node {node.get_name()}")
                return False
        elif isinstance(ref, TriccBaseModel):
            ref_scv = ref.scv()
            if ref_scv in processed_nodes:
                activity = getattr(node, 'context', None)
                if isinstance(activity, TriccActivity):
                    activity = activity
                else:
                    activity = None
                add_flow(graph, activity, ref_scv, node.scv(), flow_type=FlowType.ASSOCIATION)
            else:
                if warn:
                    logger.debug(f"Reference {ref_scv} not yet processed for node {node.get_name()}")
                return False
        elif isinstance(ref, TriccOperation):
            # Recursively process nested operations
            if not process_operation_reference(graph, ref, node, processed_nodes, warn):
                return False
    return True


def resolve_and_replace_references(graph):
    # After unlooping, resolve TriccReferences by following ASSOCIATION edges and replace with actual nodes
    for node_scv, node_data in graph.nodes(data=True):
        node = node_data['data']
        attributes = ['relevance', 'trigger', 'constraint', 'default', 'expression', 'applicability']
        for attr in attributes:
            value = getattr(node, attr, None)
            if isinstance(value, (TriccOperation, TriccReference)):
                resolved = resolve_operation_references(graph, value, node_scv)
                setattr(node, attr, resolved)


def resolve_operation_references(graph, operation, node_scv):
    if isinstance(operation, TriccReference):
        # Find the target via outgoing ASSOCIATION edge
        for _, target_scv, edge_data in graph.out_edges(node_scv, data=True):
            if edge_data.get('flow_type') == FlowType.ASSOCIATION:
                target_node = graph.nodes[target_scv]['data']
                return target_node
        raise ValueError(f"Cannot resolve reference {operation.value} for node {node_scv}: no ASSOCIATION edge found")
    elif isinstance(operation, TriccOperation):
        # Recursively resolve references in the operation
        new_refs = []
        for ref in operation.reference:
            if isinstance(ref, (TriccOperation, TriccReference)):
                resolved = resolve_operation_references(graph, ref, node_scv)
                new_refs.append(resolved)
            else:
                new_refs.append(ref)
        operation.reference = new_refs
        return operation
    else:
        return operation
