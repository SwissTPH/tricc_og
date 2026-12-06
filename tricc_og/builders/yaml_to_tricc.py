"""Build authored NetworkX graphs from YAML activity fixtures.

Mirrors drawio_to_tricc: start IS the container, tasks are TriccTask,
sequence nodes are TriccSequence, edges go through add_flow / process_edge.
"""

from __future__ import annotations

import logging
import re
from typing import Any, Dict, Optional, Set, Tuple

from tricc_og.builders.datadictionnary import add_concept
from tricc_og.builders.terminology import concept_text
from tricc_og.builders.drawio_to_tricc import (
    TRICC_LIST_NAME,
    process_edge,
)
from tricc_og.builders.drawio_type_map import TYPE_MAP
from tricc_og.builders.utils import generate_id
from tricc_og.builders.cql_to_operation import transform_cql_to_operation
from tricc_og.models.base import (
    CALCULATION_ATTR,
    TriccActivity,
    TriccIntervention,
    TriccRefMixin,
    TriccSegment,
    TriccSequence,
    TriccTask,
    to_scv_str,
)
from tricc_og.models.project import TriccProject
from tricc_og.models.tricc import TriccNodeType
from tricc_og.visitors.tricc_project import add_flow

logger = logging.getLogger("default")

YAML_TYPE_ALIASES = {
    "populate": "input",
    # a call of a reusable block is a goto that carries arguments (oo 20261111)
    "block": "goto",
    "snippet": "goto",
    # create_task is a pass-through for now (oo fix 20261203-yaml-flow-node-types)
    "create_task": "bridge",
    "continue_with": "bridge",
}

#: document roots; a block page is an activity flagged ``block`` (never exported alone)
ROOT_TYPES = {
    "start": "segment",
    "activity_start": "activity",
    "block_start": "block",
    "snippet_start": "block",
}

LANG_DEFAULT = "en"


def yaml_text(value):
    """Plain text of a YAML text field, which may be ``{lang: text}``."""
    if isinstance(value, dict):
        if not value:
            return None
        return value.get(LANG_DEFAULT) or next(iter(value.values()))
    return value


def concept_system_code(concept) -> Optional[Tuple[str, str]]:
    """``concept: code`` or ``concept: {code, system}`` as (system, code)."""
    if not concept:
        return None
    if isinstance(concept, dict):
        code = concept.get("code")
        if not code:
            return None
        system = concept.get("system")
        if system:
            # a CodeSystem url names the system by its last path segment
            return str(system).rstrip("/").rsplit("/", 1)[-1], str(code)
        return split_system_code(str(code), str(code))
    return split_system_code(str(concept), str(concept))

DEFAULT_INTERVENTION_CODE = "default"

# Fields that YAML fixtures use beyond TYPE_MAP attribute lists
YAML_EXTRA_ATTRS = [
    "required",
    "save",
    "min",
    "max",
    "hint",
    "help",
    "repeat",
    "context",
    "period",
    "form_id",
    "calculate",
    "reference",
    "expression",
    "relevance",
    "link",
    "instance",
    "data_type",
    "concept_type",
    "source",
    "unit",
    "unit_system",
    "unit_code",
    "severity",
    "remote_reference",
    "trigger",
    "priority",
    "static",
    "page",
    "as_group",
    "group",
]


def yaml_expr_to_cql(expr: Optional[str]) -> Optional[str]:
    """Turn oo-style ${name} tokens into CQL identifiers."""
    if not expr or not isinstance(expr, str):
        return expr
    # a typographic minus (U+2212) pasted from a document reads as a minus sign
    expr = expr.replace("\u2212", "-")
    return re.sub(r"\$\{([^}]+)\}", r"\1", expr)


def resolve_yaml_type(type_str: str) -> Optional[TriccNodeType]:
    aliased = YAML_TYPE_ALIASES.get(type_str, type_str)
    if hasattr(TriccNodeType, aliased):
        return getattr(TriccNodeType, aliased)
    try:
        return TriccNodeType(aliased)
    except ValueError:
        logger.warning(f"Unknown YAML node type: {type_str}")
        return None


def split_system_code(name: str, fallback_id: str) -> Tuple[str, str]:
    raw = name or fallback_id
    if "." in raw:
        system, _, code = raw.partition(".")
        return system, code
    return "default", raw


def parse_calc_attr(node, attr_name: str) -> None:
    raw = getattr(node, attr_name, None)
    if not raw or not isinstance(raw, str):
        return
    cql = yaml_expr_to_cql(raw)
    parsed = transform_cql_to_operation(cql, context=f"{node.scv()}_{attr_name}")
    if parsed is not None:
        setattr(node, attr_name, parsed)


def yaml_node_scvs(yaml_act) -> Set[str]:
    """scv of every node a YAML page creates (its root excluded)."""
    found = set()
    for ynode in yaml_act.nodes:
        if ynode.type in ROOT_TYPES:
            continue
        concept_ref = concept_system_code(ynode.concept)
        if ynode.name or not concept_ref:
            system, code = split_system_code(ynode.name, ynode.id)
        else:
            system, code = concept_ref
        found.add(to_scv_str(system, code))
    return found


def page_code(system: str, page_id: str, taken: Set[str]) -> str:
    """The page code: its id, with ``_page`` appended while a node holds that scv.

    A page is keyed by scv like any node, so a calculate named like its page
    (``content_version``) collapsed onto the page node, and both exported the same
    name. The page keeps its authored id (``attributes["id"]``, what gotos resolve);
    only its code changes (migration/15, Q5).
    """
    code = page_id
    while to_scv_str(system, code) in taken:
        code = f"{code}_page"
    if code != page_id:
        logger.warning(f"W_PAGE_CODE: page {page_id!r} shares its code with a node; the page is {code!r}")
    return code


def create_container_from_yaml(project: TriccProject, yaml_act, reserved: Optional[Set[str]] = None) -> Optional[TriccActivity]:
    """Create a TriccSegment (main start) or TriccActivity (activity_start) from one YAML doc.

    ``reserved``: node scvs of the other pages of the project; a page never takes one.
    """
    root_kind = None
    for ynode in yaml_act.nodes:
        kind = ROOT_TYPES.get(ynode.type)
        if kind == "segment":
            root_kind = "segment"
            break
        if kind and root_kind is None:
            root_kind = kind
    is_block = root_kind == "block"
    if is_block:
        root_kind = "activity"

    if yaml_act.kind == "segment":
        root_kind = "segment"
    elif yaml_act.kind == "activity":
        root_kind = "activity"
    elif yaml_act.kind == "intervention":
        root_kind = "intervention"

    if root_kind is None:
        logger.error(f"YAML activity '{yaml_act.id}' has no start/activity_start node")
        return None

    # A called activity has no process unless it declares one; only a start page
    # defaults to main (oo fix 20261203-yaml-called-activity-not-main).
    process = yaml_act.process or ("main" if root_kind in ("segment", "intervention") else None)
    system = project.system or "default"
    # the start node is the activity: its title names it (oo 20261008)
    display = yaml_act.title or yaml_act.name or yaml_act.id
    attrs = {"id": yaml_act.id}
    if process:
        attrs["process"] = process
    for key in ("name", "intent", "form_id"):
        value = getattr(yaml_act, key, None)
        if value:
            attrs[key] = value
    if is_block:
        attrs["block"] = True
    if yaml_act.params:
        attrs["params"] = [p.model_dump() for p in yaml_act.params]
    if yaml_act.outputs is not None:
        attrs["outputs"] = list(yaml_act.outputs)
    if yaml_act.requires:
        attrs["requires"] = list(yaml_act.requires)
    if yaml_act.groups:
        attrs["groups"] = {
            g.id: {k: v for k, v in g.model_dump().items() if v is not None}
            for g in yaml_act.groups
        }

    code = page_code(system, yaml_act.id, yaml_node_scvs(yaml_act) | set(reserved or ()))
    if root_kind == "intervention":
        container = TriccIntervention(
            code=code, system=system, display=display, attributes=attrs
        )
        container.trigger = process
    elif root_kind == "segment":
        container = TriccSegment(
            code=code, system=system, display=display, attributes=attrs
        )
        container.trigger = process
    else:
        container = TriccActivity(
            code=code, system=system, display=display, attributes=attrs
        )
        container.trigger = process

    if yaml_act.applicability:
        container.applicability = yaml_act.applicability

    id_to_scv: Dict[str, str] = {}
    instance_cache: Dict[Tuple[str, str, Optional[int]], Any] = {}

    # Root is the container itself (drawio replacement_map pattern)
    container.graph.add_node(container.scv(), data=container)
    container.starts.add(container)

    for ynode in yaml_act.nodes:
        if ynode.type in ROOT_TYPES:
            id_to_scv[ynode.id] = container.scv()
            if ynode.form_id:
                container.attributes["form_id"] = ynode.form_id
            for key in ("page", "as_group"):
                value = getattr(ynode, key, None)
                if value is not None:
                    container.attributes[key] = value
            if ynode.relevance:
                container.applicability = ynode.relevance
            if ynode.repeat is not None:
                container.attributes["repeat"] = ynode.repeat
            if ynode.name:
                # keep authored name on the container for lookups
                container.attributes["name"] = ynode.name
            continue

        node = _create_node(project, container, ynode, instance_cache)
        if node is None:
            continue
        id_to_scv[ynode.id] = node.scv()
        if node.scv() not in container.graph:
            container.graph.add_node(node.scv(), data=node)
        else:
            existing = container.graph.nodes[node.scv()]["data"]
            if existing is not node and getattr(node, "expression", None) is not None:
                # same name on one page: one reused node, the formula is a version
                # of it (merged in the transform, migration/19)
                existing.attributes.setdefault("versions", []).append(node)

    if is_block or yaml_act.params:
        # a page with params is rendered once from the intervention args (transform)
        _keep_block_templates(container)
    # Parse CQL on nodes before edges so Yes/No can snapshot rhombus expressions.
    _parse_container_expressions(container)

    for yedge in yaml_act.edges:
        source = id_to_scv.get(yedge.source)
        target = id_to_scv.get(yedge.target)
        if not source or not target:
            logger.warning(
                f"Edge references unknown node(s): {yedge.source} -> {yedge.target}"
            )
            continue
        if source not in container.graph or target not in container.graph:
            logger.warning(f"Edge {source} -> {target} not in graph")
            continue
        process_edge(
            source,
            target,
            yedge.value,
            project,
            None,
            project.media_path,
            container,
        )

    _link_out_edges(container)
    _check_groups(container)
    _ensure_end_node(container)

    logger.info(f"Loaded YAML container: {yaml_act.id} ({display}) as {container.__class__.__name__}")
    return container


#: (container id, YAML node id) -> repeat allocated for ``repeat: -1``
_auto_repeats: Dict[Tuple[str, str], int] = {}


def _auto_repeat(container, node_id, code) -> int:
    """Repeat number of a ``repeat: -1`` node, from drawio's counter (starts at 100)."""
    from tricc_og.builders.drawio_to_tricc import _next_auto_number

    key = (str((container.attributes or {}).get("id") or container.scv()), str(node_id))
    if key not in _auto_repeats:
        _auto_repeats[key] = _next_auto_number(code)
    return _auto_repeats[key]


def _create_node(project, container, ynode, instance_cache):
    tricc_type = resolve_yaml_type(ynode.type)
    if tricc_type is None:
        logger.error(f"E_YAML_NODE_TYPE: node {ynode.id} has unknown type {ynode.type}; skipped")
        return None
    if ynode.type == "continue_with":
        logger.warning(f"W_CREATE_TASK: {ynode.id}: continue_with is deprecated, use create_task")
    if ynode.type in ("create_task", "continue_with"):
        logger.warning(
            f"W_CREATE_TASK: {ynode.id}: create_task is read as a bridge; no task is created yet"
        )

    type_info = TYPE_MAP.get(tricc_type, {})
    concept_ref = concept_system_code(ynode.concept)
    if ynode.name:
        system, code = split_system_code(ynode.name, ynode.id)
    elif concept_ref:
        system, code = concept_ref
    else:
        system, code = split_system_code(None, ynode.id)
    # codes-only YAML: texts come from the project terminology (oo 20261008)
    term_code = ynode.name or (
        ynode.concept.get("code") if isinstance(ynode.concept, dict) else ynode.concept
    )
    display = (
        yaml_text(ynode.label)
        or concept_text(project, term_code)
        or ynode.name
        or (concept_ref[1] if concept_ref else ynode.id)
    )

    repeat = ynode.repeat
    local_repeat = False
    if repeat is not None and int(repeat) == -1:
        # -1 says only "do not inherit the previous value": a slot of its own per
        # authored node, numbered from 100 like drawio (04, 13)
        repeat = _auto_repeat(container, ynode.id, code)
        local_repeat = True
    cache_key = (system, code, repeat)
    if repeat is not None and cache_key in instance_cache:
        return instance_cache[cache_key]

    archetype = type_info.get("archetype", "input")
    if tricc_type == TriccNodeType.diagnosis:
        # oo TriccNodeDiagnosis: an anchor that holds when the diagnosis is confirmed
        # (``"final.X" is true``); the path after it is the treatment of X
        dotted = ynode.name or (code if system == "default" else f"{system}.{code}")
        node = TriccSequence(
            code=f"anchor.{code}", display=display, system=system, type=TriccNodeType.rhombus
        )
        node.expression = f'"final.{dotted}" is true'
        node.attributes["id"] = ynode.id
        node.attributes["diagnosis"] = to_scv_str(system, code)
        for key in ("severity", "priority"):
            if getattr(ynode, key, None) is not None:
                node.attributes[key] = getattr(ynode, key)
        return node
    if archetype == "sequence" and (
        code.endswith("_") or to_scv_str(system, code) in container.graph
    ):
        # Flow nodes carry a generic name (`r_`, `w_`, `lk_`, `next_`) that oo makes
        # unique with a random suffix. og keys nodes by scv, so without this every
        # rhombus called `r_` collapsed onto one node, merging unrelated paths into
        # fake cycles. The authored id keeps it unique and stable.
        code = f"{code}{re.sub(r'[^A-Za-z0-9_]', '_', ynode.id)}"
    if archetype == "sequence":
        node = TriccSequence(
            code=code,
            display=display,
            system=system,
            type=tricc_type,
        )
        if ynode.link:
            node.link = ynode.link
        if tricc_type == TriccNodeType.link_out and ynode.reference:
            # a link_out jumps to the link_in it names: an edge in og (see _link_out_edges)
            node.link = ynode.reference
        if ynode.type in ("block", "snippet"):
            node.attributes["block"] = True
            node.attributes["args"] = dict(ynode.args or {})
        if ynode.type in ("create_task", "continue_with"):
            for key in ("intervention", "condition"):
                if getattr(ynode, key, None):
                    node.attributes[key] = getattr(ynode, key)
    else:
        node = TriccTask(
            code=code,
            display=display,
            system=system,
        )
        node.display_type = TriccRefMixin(system="tricc_type", code=tricc_type)

    node.attributes["id"] = ynode.id
    for key in ("group", "page", "as_group", "source", "severity", "remote_reference",
                "trigger", "priority", "static", "unit", "unit_system", "unit_code"):
        value = getattr(ynode, key, None)
        if value is not None:
            node.attributes[key] = value
    if ynode.instance is not None:
        node.instance = int(ynode.instance)
    if repeat is not None:
        # a repeat is a deliberate re-ask, not an instance (instance = segment, 13/19)
        node.attributes["repeat"] = repeat
        node.repeat = int(repeat)
        if local_repeat:
            node.attributes["repeat_local"] = True

    _apply_yaml_fields(node, ynode, type_info)

    if isinstance(node, TriccTask):
        concept_attrs = {
            "archetype": TriccRefMixin(system="tricc_type", code=archetype).scv(),
            "id": ynode.id,
        }
        for key in ("concept_type", "data_type", "display_type"):
            override = getattr(ynode, key, None) or type_info.get(key)
            if override:
                concept_attrs[key] = override
        if isinstance(ynode.required, bool):
            concept_attrs["required"] = "1" if ynode.required else "0"
        elif ynode.required:
            # an expression: required when it holds
            node.attributes["required"] = ynode.required
        for extra in ("save", "min", "max", "hint", "help", "context", "period", "source"):
            val = yaml_text(getattr(ynode, extra, None))
            if val is None and extra in ("hint", "help"):
                val = concept_text(project, term_code, use=extra)
            if val is not None:
                concept_attrs[extra] = val
                node.attributes[extra] = val
        concept = add_concept(project.code_systems, system, code, display, concept_attrs)
        if concept:
            node.concept = concept

        # not_available may carry a title and several reasons (oo 20260902)
        if type_info.get("has_options") or (
            tricc_type == TriccNodeType.not_available and ynode.options
        ):
            _attach_options(project, node, ynode)

    if repeat is not None:
        instance_cache[cache_key] = node
    return node


def _apply_yaml_fields(node, ynode, type_info) -> None:
    if isinstance(node, TriccSequence) and node.type == TriccNodeType.link_out:
        return
    if ynode.calculate:
        node.expression = ynode.calculate
    if ynode.expression and not getattr(node, "expression", None):
        node.expression = ynode.expression
    if ynode.reference and not getattr(node, "expression", None):
        node.expression = ynode.reference
    if ynode.relevance:
        node.applicability = ynode.relevance
    if ynode.default is not None:
        node.default = ynode.default


def _attach_options(project, node, ynode) -> None:
    list_name = ynode.name or f"list_{ynode.id}"
    node.attributes["list_name"] = TRICC_LIST_NAME.format(list_name)
    options = list(ynode.options or [])
    if not options and node.display_type and node.display_type.code == TriccNodeType.select_yesno:
        if "yesno" in project.value_sets:
            node.attributes["value_set"] = project.value_sets["yesno"]
            return
    include_concepts = []
    for opt in options:
        concept_ref = concept_system_code(opt.concept)
        if opt.name:
            opt_system, opt_code = split_system_code(opt.name, opt.id)
        elif concept_ref:
            opt_system, opt_code = concept_ref
        else:
            opt_system, opt_code = split_system_code(None, opt.id)
        opt_term = opt.name or (
            opt.concept.get("code") if isinstance(opt.concept, dict) else opt.concept
        )
        label = yaml_text(opt.label) or concept_text(project, opt_term) or opt_code
        opt_attrs = {"id": opt.id, "parent": node.scv(), "concept_type": "value/code"}
        if opt.relevance:
            opt_attrs["relevance"] = opt.relevance
        if opt.is_none:
            opt_attrs["is_none"] = "1"
        concept = add_concept(
            project.code_systems, opt_system, opt_code, label, opt_attrs
        )
        if concept:
            include_concepts.append(
                {"code": concept.get("code", opt_code), "display": label}
            )
    if include_concepts:
        valueset_id = node.scv()
        vs = {
            "url": f"http://example.org/fhir/ValueSet/{valueset_id}",
            "name": valueset_id,
            "status": "active",
            "compose": {
                "include": [
                    {
                        "system": project.code_systems.get(
                            node.system, project.code_systems["default"]
                        ).get("url"),
                        "concept": include_concepts,
                    }
                ]
            },
        }
        project.value_sets[valueset_id] = vs
        node.attributes["value_set"] = vs


def _ensure_end_node(container: TriccActivity) -> None:
    if container.get_end_nodes():
        return
    fake_end = TriccSequence(
        code=generate_id(f"e{container.scv()}"),
        system="tricc",
        type="end",
    )
    last_nodes = [
        d["data"]
        for n, d in container.graph.nodes(data=True)
        if n != container.scv() and not any(container.graph.out_edges(n))
    ]
    container.graph.add_node(fake_end.scv(), data=fake_end)
    if last_nodes:
        for last in last_nodes:
            add_flow(container.graph, container, last.scv(), fake_end.scv())
    else:
        add_flow(container.graph, container, container.scv(), fake_end.scv())


PLACEHOLDER_RE = re.compile(r"\{\{\s*([A-Za-z_][\w]*)\s*(\|\s*raw\s*)?\}\}")
TEMPLATE_FIELDS = ("display", "applicability", "expression", "default")


def _keep_block_templates(container: TriccActivity) -> None:
    """Keep the authored text of fields holding ``{{param}}`` placeholders.

    A block is rendered once per distinct set of arguments, in the transform
    (``instantiate_block``); the CQL parser does not know placeholders, so the raw
    text is what gets rendered and parsed there.
    """
    for _, data in container.graph.nodes(data=True):
        node = data.get("data")
        if node is None or node is container:
            continue
        templates = {}
        for field in TEMPLATE_FIELDS + ("code",):
            value = getattr(node, field, None)
            if isinstance(value, str) and PLACEHOLDER_RE.search(value):
                templates[field] = value
        if templates:
            node.attributes["template"] = templates
            for field in templates:
                if field in CALCULATION_ATTR:
                    # parsed after rendering; the parser would reject the placeholder
                    setattr(node, field, None)


def render_placeholders(text: str, values: Dict[str, Any], expression: bool) -> str:
    """``{{p}}`` → value. In an expression a text value is quoted, unless ``|raw``."""

    def replace(match):
        name, raw = match.group(1), match.group(2)
        if name not in values:
            logger.error(f"E_PARAM_UNBOUND: placeholder {{{{{name}}}}} has no value")
            return match.group(0)
        value = values[name]
        if value is None:
            return "null" if expression and not raw else ""
        if expression and not raw and isinstance(value, str):
            text = match.string
            before = text[match.start() - 1] if match.start() > 0 else ""
            after = text[match.end()] if match.end() < len(text) else ""
            if before == after and before in ("'", '"'):
                # already written inside quotes ('{{p}}' = 'x'): insert the bare value
                return value.replace(before, "\\" + before)
            return "'" + value.replace("'", "\\'") + "'"
        if isinstance(value, bool):
            return ("true" if value else "false") if expression else str(value).lower()
        return str(value)

    return PLACEHOLDER_RE.sub(replace, text)


def _parse_container_expressions(container: TriccActivity) -> None:
    parse_calc_attr(container, "applicability")
    parse_calc_attr(container, "expression")
    parse_calc_attr(container, "default")
    for _, data in container.graph.nodes(data=True):
        node = data.get("data")
        if node is None or node is container:
            continue
        for attr in CALCULATION_ATTR:
            parse_calc_attr(node, attr)
        for version in (node.attributes or {}).get("versions") or []:
            parse_calc_attr(version, "expression")


def assemble_default_intervention(project: TriccProject) -> Optional[TriccIntervention]:
    """If no intervention was authored, wrap every segment under one default."""
    if project.interventions:
        return next(iter(project.interventions.values()))
    if not project.segments:
        return None
    iv = TriccIntervention(
        code=project.code or DEFAULT_INTERVENTION_CODE,
        system=project.system or "default",
        display=project.display or project.title or "default",
        attributes={"id": DEFAULT_INTERVENTION_CODE},
    )
    iv.graph.add_node(iv.scv(), data=iv)
    iv.starts.add(iv)
    for process in project.order or list(project.segments.keys()):
        for segment in project.segments.get(process, []):
            if segment.scv() not in iv.graph:
                iv.graph.add_node(segment.scv(), data=segment)
            add_flow(iv.graph, iv, iv.scv(), segment.scv())
    project.interventions[iv.scv()] = iv
    return iv


def _link_out_edges(container: TriccActivity) -> None:
    """A link_out jumps to the link_in it names; in og that jump is an edge.

    oo walked to the link_in by reference (``walkthrough_link_out_node``). On the og
    graph the jump is a plain flow edge; if it closes a loop, the unloop handles it.
    """
    link_ins = {}
    for scv, data in container.graph.nodes(data=True):
        node = data.get("data")
        if isinstance(node, TriccSequence) and node.type == TriccNodeType.link_in:
            link_ins[node.code] = scv
            if node.attributes.get("id"):
                link_ins[node.attributes["id"]] = scv
    for scv, data in list(container.graph.nodes(data=True)):
        node = data.get("data")
        if isinstance(node, TriccSequence) and node.type == TriccNodeType.link_out:
            target = link_ins.get(str(node.link or "").strip('"'))
            if target is None:
                logger.error(f"{container.scv()}: link_out {node.scv()} names no link_in ({node.link})")
                continue
            if not container.graph.has_edge(scv, target):
                add_flow(container.graph, container, scv, target)


def _check_groups(container: TriccActivity) -> None:
    """Warn on group ids that are unknown and on parent cycles (oo 20261009)."""
    groups = container.attributes.get("groups") or {}
    for gid, group in groups.items():
        seen = {gid}
        parent = group.get("parent")
        while parent:
            if parent not in groups:
                logger.warning(f"{container.scv()}: group {gid} has unknown parent {parent}")
                break
            if parent in seen:
                logger.warning(f"{container.scv()}: group parent cycle through {gid}")
                group.pop("parent", None)
                break
            seen.add(parent)
            parent = groups[parent].get("parent")
    for _, data in container.graph.nodes(data=True):
        node = data.get("data")
        gid = (getattr(node, "attributes", None) or {}).get("group") if node is not container else None
        if gid and gid not in groups:
            logger.warning(f"{container.scv()}: node {node.scv()} is in unknown group {gid}")


def link_goto_nodes(project: TriccProject) -> None:
    """Record what each goto points at; do not resolve it here.

    Same as drawio ``process_activities``: a goto is a reference, and resolving it is
    implementation-graph work (``UnlooopStrategy.resolve_activity_links``). Replacing
    it at load collapsed every reuse onto one node and lost ``instance`` / ``repeat``
    / block ``args`` (migration/05, 13).
    """
    containers = {c.scv(): c for c in project.iter_graph_containers()}
    by_authored = {}
    for c in containers.values():
        by_authored[c.attributes.get("id")] = c
        by_authored[c.code] = c

    for container in list(containers.values()):
        gotos = [
            data["data"]
            for n, data in container.graph.nodes(data=True)
            if isinstance(data.get("data"), TriccSequence)
            and data["data"].type == TriccNodeType.goto
        ]
        for goto in gotos:
            target = by_authored.get(goto.link)
            if target is None:
                logger.error(f"link to another activity {goto.link} not resolved")
                continue
            goto.attributes["activity"] = target.scv()
