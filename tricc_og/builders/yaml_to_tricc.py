"""Build authored NetworkX graphs from YAML activity fixtures.

Mirrors drawio_to_tricc: start IS the container, tasks are TriccTask,
sequence nodes are TriccSequence, edges go through add_flow / process_edge.
"""

from __future__ import annotations

import logging
import re
from typing import Any, Dict, Optional, Tuple

from tricc_og.builders.datadictionnary import add_concept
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
)
from tricc_og.models.project import TriccProject
from tricc_og.models.tricc import TriccNodeType
from tricc_og.visitors.tricc_project import add_flow

logger = logging.getLogger("default")

YAML_TYPE_ALIASES = {
    "populate": "input",
}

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
]


def yaml_expr_to_cql(expr: Optional[str]) -> Optional[str]:
    """Turn oo-style ${name} tokens into CQL identifiers."""
    if not expr or not isinstance(expr, str):
        return expr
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


def create_container_from_yaml(project: TriccProject, yaml_act) -> Optional[TriccActivity]:
    """Create a TriccSegment (main start) or TriccActivity (activity_start) from one YAML doc."""
    root_kind = None
    for ynode in yaml_act.nodes:
        if ynode.type == "start":
            root_kind = "segment"
            break
        if ynode.type == "activity_start" and root_kind is None:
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

    process = yaml_act.process or "main"
    system = project.system or "default"
    display = yaml_act.title or yaml_act.id
    attrs = {"id": yaml_act.id, "process": process}

    if root_kind == "intervention":
        container = TriccIntervention(
            code=yaml_act.id, system=system, display=display, attributes=attrs
        )
        container.trigger = process
    elif root_kind == "segment":
        container = TriccSegment(
            code=yaml_act.id, system=system, display=display, attributes=attrs
        )
        container.trigger = process
    else:
        container = TriccActivity(
            code=yaml_act.id, system=system, display=display, attributes=attrs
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
        if ynode.type in ("start", "activity_start"):
            id_to_scv[ynode.id] = container.scv()
            if ynode.form_id:
                container.attributes["form_id"] = ynode.form_id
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

    _ensure_end_node(container)

    logger.info(f"Loaded YAML container: {yaml_act.id} ({display}) as {container.__class__.__name__}")
    return container


def _create_node(project, container, ynode, instance_cache):
    tricc_type = resolve_yaml_type(ynode.type)
    if tricc_type is None:
        logger.warning(f"Skipping unknown YAML node type: {ynode.type}")
        return None

    type_info = TYPE_MAP.get(tricc_type, {})
    system, code = split_system_code(ynode.name, ynode.id)
    display = ynode.label or ynode.name or ynode.id

    repeat = ynode.repeat
    cache_key = (system, code, repeat)
    if repeat is not None and cache_key in instance_cache:
        return instance_cache[cache_key]

    archetype = type_info.get("archetype", "input")
    if archetype == "sequence":
        node = TriccSequence(
            code=code,
            display=display,
            system=system,
            type=tricc_type,
        )
        if ynode.link:
            node.link = ynode.link
    else:
        node = TriccTask(
            code=code,
            display=display,
            system=system,
        )
        node.display_type = TriccRefMixin(system="tricc_type", code=tricc_type)

    node.attributes["id"] = ynode.id
    if ynode.instance is not None:
        node.instance = int(ynode.instance)
    if repeat is not None:
        node.attributes["repeat"] = repeat
        if node.instance is None:
            node.instance = int(repeat)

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
        if ynode.required is not None:
            concept_attrs["required"] = "1" if ynode.required else "0"
        for extra in ("save", "min", "max", "hint", "help", "context", "period"):
            val = getattr(ynode, extra, None)
            if val is not None:
                concept_attrs[extra] = val
                node.attributes[extra] = val
        concept = add_concept(project.code_systems, system, code, display, concept_attrs)
        if concept:
            node.concept = concept

        if type_info.get("has_options"):
            _attach_options(project, node, ynode)

    if repeat is not None:
        instance_cache[cache_key] = node
    return node


def _apply_yaml_fields(node, ynode, type_info) -> None:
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
        opt_system, opt_code = split_system_code(opt.name, opt.id)
        opt_attrs = {"id": opt.id, "parent": node.scv(), "concept_type": "value/code"}
        if opt.relevance:
            opt_attrs["relevance"] = opt.relevance
        concept = add_concept(
            project.code_systems, opt_system, opt_code, opt.label, opt_attrs
        )
        if concept:
            include_concepts.append(
                {"code": concept.get("code", opt_code), "display": opt.label}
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


def link_goto_nodes(project: TriccProject) -> None:
    """Replace goto sequence nodes with the target activity/segment (drawio process_activities)."""
    import networkx as nx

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
            mapping = {goto.scv(): target.scv()}
            nx.relabel_nodes(container.graph, mapping, copy=False)
            container.graph.nodes[target.scv()]["data"] = target
