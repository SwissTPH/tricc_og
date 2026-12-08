"""Prerequisites (``requires``) as encounter reads (oo feature/20261125 §1–2, RFC #104).

oo: each required concept the intervention references becomes an encounter read
(``TriccNodePopulate``, ``context="encounter"``) hung at the start, processed first, so
it is the **first version** of the concept; a node of the intervention with the same
name is a later version.

og keeps one node per concept per segment (migration/19), and "an earlier value" is
already modelled as inheritance (``COALESCE(newest, …, oldest)``). So:

- every required concept that the intervention **reads** gets one hidden read node
  ``enc_<code>`` (archetype ``populate``, ``context: encounter``) in the first segment;
- a reference to a concept the intervention **never collects** reads ``enc_<code>``;
- a reference to a concept it **collects again** reads ``COALESCE(<code>, enc_<code>)``:
  the encounter value until the new one is given — the oo first/later version.

Sources (``project.attributes["required_concepts"]``, filled by the runner):

- intervention ``requires: [ids]`` (tricc.yaml): the concepts of the inputs and
  calculates of the required interventions' activities; an unknown id is
  ``E_REQUIRES_UNKNOWN``;
- activity ``requires: [concept]`` (YAML): concepts of the project terminology; one
  that is not is ``E_REQUIRES_UNKNOWN``.
"""

from __future__ import annotations

import logging
import os
from typing import Dict, List, Set

import yaml

from tricc_og.models.base import (
    CALCULATION_ATTR,
    TriccActivity,
    TriccReference,
    TriccRefMixin,
    TriccSequence,
    TriccTask,
)
from tricc_og.models.operation import TriccOperation, TriccOperator
from tricc_og.models.tricc import TriccNodeType

logger = logging.getLogger("default")

E_REQUIRES_UNKNOWN = "E_REQUIRES_UNKNOWN"
#: YAML node types that do not record a concept
FLOW_TYPES = {
    "start", "end", "activity_start", "activity_end", "block_start", "goto", "block",
    "snippet", "snippet_start", "rhombus", "wait", "bridge", "link_in", "link_out", "note",
    "page", "create_task", "continue_with", "exclusive", "count", "add", "diagnosis",
}


def _key(text) -> str:
    from tricc_og.visitors.tricc_project import reference_to_scv

    return reference_to_scv(str(text).strip('"')).split("::")[0].split("#")[0]


def _yaml_nodes(paths: List[str]):
    for path in paths:
        if not path.endswith((".yaml", ".yml")) or not os.path.isfile(path):
            continue
        with open(path, encoding="utf-8") as handle:
            for doc in yaml.safe_load_all(handle):
                for activity in doc if isinstance(doc, list) else [doc]:
                    for node in (activity or {}).get("nodes") or []:
                        if isinstance(node, dict):
                            yield node


def concepts_of_files(paths: List[str]) -> Set[str]:
    """Concepts recorded by the inputs and calculates of YAML activity files.

    A proposed diagnosis also provides its accepted classification ``final.X``: the
    generated determine-diagnosis segment of that intervention persists it (Global
    ``*_after_test`` reads ``final.X`` of the first form).
    """
    found = set()
    for node in _yaml_nodes(paths):
        if node.get("type") not in FLOW_TYPES and node.get("name"):
            found.add(_key(node["name"]))
            if node.get("type") == "proposed_diagnosis":
                found.add(_key(f"final.{node['name']}"))
    return found


def options_of_files(paths: List[str]) -> Dict[str, Set[str]]:
    """Option codes of the selects of YAML activity files: {select concept: {codes}}."""
    found: Dict[str, Set[str]] = {}
    for node in _yaml_nodes(paths):
        if node.get("name") and node.get("options"):
            codes = found.setdefault(_key(node["name"]), set())
            for option in node["options"] or []:
                name = option.get("name") if isinstance(option, dict) else option
                if name:
                    key = _key(name)
                    codes.add(key.partition("|")[2] or key)
    return found


def _required_files(folder, config, intervention):
    from tricc_og.runner import intervention_inputs

    known = {i.id: i for i in config.interventions}
    for rid in intervention.requires or []:
        required = known.get(str(rid))
        if required is None:
            logger.error(f"{E_REQUIRES_UNKNOWN}: intervention {intervention.id} requires unknown {rid!r}")
            continue
        for files in intervention_inputs(folder, config, required).values():
            yield files


def required_concepts(folder, config, intervention) -> Set[str]:
    found = set()
    for files in _required_files(folder, config, intervention):
        found |= concepts_of_files(files)
    return found


def required_options(folder, config, intervention) -> Dict[str, Set[str]]:
    """Option codes of the required interventions' selects (read from the encounter)."""
    found: Dict[str, Set[str]] = {}
    for files in _required_files(folder, config, intervention):
        for select, codes in options_of_files(files).items():
            found.setdefault(select, set()).update(codes)
    return found


def _activity_requires(project, containers) -> Set[str]:
    from tricc_og.builders.terminology import find_concept

    found = set()
    for container in containers:
        for ref in (container.attributes or {}).get("requires") or []:
            code = ref.get("code") if isinstance(ref, dict) else str(ref)
            if getattr(project, "terminology", None) and find_concept(project, code) is None:
                logger.error(f"{E_REQUIRES_UNKNOWN}: {container.scv()} requires {code!r}, not a project concept")
                continue
            found.add(_key(code))
    return found


def _read_node(project, container, scv) -> TriccTask:
    from tricc_og.builders.datadictionnary import add_concept
    from tricc_og.visitors.tricc_project import add_flow

    system, sep, code = scv.partition("|")
    if not sep:
        system, code = "default", scv
    read = TriccTask(code=f"enc_{code}", system=system, display=code)
    if read.scv() in container.graph:
        return container.graph.nodes[read.scv()]["data"]
    read.display_type = TriccRefMixin(system="tricc_type", code=TriccNodeType.input)
    read.attributes.update({
        "archetype": TriccRefMixin(system="tricc_type", code="populate").scv(),
        "context": "encounter",
        "source": scv,
    })
    read.concept = add_concept(project.code_systems, system, read.code, code, {
        "archetype": read.attributes["archetype"], "display_type": "hidden", "context": "encounter",
    })
    container.graph.add_node(read.scv(), data=read)
    start = next(iter(container.starts), container)
    add_flow(container.graph, container, start.scv(), read.scv())
    return read


def apply_requires(project, containers: List[TriccActivity]) -> int:
    required = set((project.attributes or {}).get("required_concepts") or ()) | _activity_requires(
        project, containers
    )
    if not required or not containers:
        return 0
    from tricc_og.visitors.node_expression import _type_code, is_calculate, is_rhombus

    collected = set()
    asked = {}  # concept -> the inputs that ask it again (not repeats)
    for container in containers:
        container_repeat = (container.attributes or {}).get("repeat") is not None
        for scv, data in container.graph.nodes(data=True):
            node = data.get("data")
            if isinstance(node, TriccTask) and not isinstance(node, (TriccActivity, TriccSequence)):
                key = scv.split("::")[0].split("#")[0]
                collected.add(key)
                is_repeat = container_repeat or (node.attributes or {}).get("repeat") is not None
                kind = _type_code(node)
                if (not is_repeat and not is_calculate(node) and not is_rhombus(node)
                        and kind not in ("populate", "hidden", "note")):
                    asked.setdefault(key, []).append(node)
    first = containers[0]
    reads: Dict[str, TriccTask] = {}

    def rewrite(expr):
        if isinstance(expr, list):
            return [rewrite(e) for e in expr]
        if isinstance(expr, TriccReference):
            key = _key(expr.value)
            if key not in required:
                return expr
            if key not in reads:
                reads[key] = _read_node(project, first, key)
            read = TriccReference(reads[key].scv())
            if key in collected:
                return TriccOperation(TriccOperator.COALESCE, [expr, read])
            return read
        if isinstance(expr, TriccOperation):
            reference = [rewrite(r) for r in expr.reference]
            if any(a is not b for a, b in zip(reference, expr.reference)):
                return TriccOperation(expr.operator, reference)
        return expr

    for container in containers:
        for _, data in list(container.graph.nodes(data=True)):
            node = data.get("data")
            if node is None or node in reads.values():
                continue
            for attr in CALCULATION_ATTR:
                value = getattr(node, attr, None)
                if isinstance(value, (TriccOperation, TriccReference)):
                    setattr(node, attr, rewrite(value))
        for _, _, data in container.graph.edges(data=True):
            if isinstance(data.get("condition"), (TriccOperation, TriccReference)):
                data["condition"] = rewrite(data["condition"])
    # Q3 (15): the encounter read is the first version; a question asked again (not a
    # repeat) is a later version that inherits it, pre-filled as oo GET_INHERITED_VALUE.
    # in the order the flow asks them (``asked``), not the hash order of a set
    for key in asked:
        if key not in required:
            continue
        if key not in reads:
            reads[key] = _read_node(project, first, key)
        for node in asked[key]:
            inherit = node.attributes.setdefault("inherit", [])
            if reads[key].scv() not in inherit:
                inherit.append(reads[key].scv())
    if reads:
        logger.info(f"{len(reads)} required concept(s) read from the encounter")
    return len(reads)
