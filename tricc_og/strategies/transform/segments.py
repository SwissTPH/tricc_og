"""Segment-level instances (migration/19).

The user's design rule for tricc_og:

- **Unlooping concerns segments only.** A node cannot be shared between segments, so a
  node reached from several segments gets one instance per segment.
- **Inside a segment a node is reused**, not copied per use: an activity used in several
  places is one activity with several entries, its context the OR of the entry
  conditions (``_merge_duplicate_rows`` in the XLSForm export already does that OR).

tricc_oo creates an instance for every use and skips "already captured" ones at walk
time (fix/20260914-skip-display-not-path). og maps that onto segments:

1. Segments are taken in process order. Each segment **owns** the containers it reaches
   through resolved gotos. A container already owned by an earlier segment is **copied**
   for the later one (``instance = k``, k the segment ordinal); its subgraph is copied
   with it, nested containers included.
2. A concept authored in several segments (same system/code/version/repeat) gets
   ``instance = k`` in segment k; the first segment keeps no suffix.
3. **Display skip, not path skip**: a later instance of an *input* is not asked again once
   an earlier one has a value. Only the printed widget gets that condition
   (``attributes["skip_if_captured"]``, used by the XLSForm row relevance); the path
   through the node is unchanged, so what follows it is not hidden.
4. **Inherited value**: in segment k, a reference to such a concept reads
   ``COALESCE(x::k, …, x)`` — the newest instance at or before k that has a value.
5. **No inheritance across repeats** (04): instances are per (concept, repeat). A read
   takes the instances of its own repeat (none: the base collection), and a skip lists
   only earlier instances of the same repeat. ``GetRepeatedValue`` reads another repeat.
   A ``repeat=-1`` slot (``attributes["repeat_local"]``) is local: never instanced,
   skipped or inherited.
"""

from __future__ import annotations

import logging
from typing import Dict, List, Optional, Tuple

import networkx as nx

from tricc_og.models.base import (
    CALCULATION_ATTR,
    TriccActivity,
    TriccReference,
    TriccSegment,
    TriccSequence,
    TriccTask,
    to_scv_str,
)
from tricc_og.models.operation import TriccOperation, TriccOperator

logger = logging.getLogger("default")

#: display types that are asked (a widget a skip can hide)
NON_INPUT_DISPLAY = {"calculate", "hidden", "message", "note", "input", "select_accept"}
NON_INPUT_ARCHETYPES = {"populate", "logic", "display", "sequence"}


def base_repeat(repeat) -> Optional[int]:
    """``None`` for the base collection: an omitted repeat means 1 (``_suffix_export_name``)."""
    try:
        repeat = int(repeat) if repeat is not None else None
    except (TypeError, ValueError):
        return None
    return None if repeat in (None, 0, 1) else repeat


def concept_key(node) -> Tuple:
    """(system, code, version, repeat): instances are per repeat, never across (04).

    Repeat 1 and no repeat are the same base collection (one survey field), so they
    share a key.
    """
    return (node.system, node.code, node.version, base_repeat(node.repeat))


def reference_key(ref: TriccReference):
    """(system, code, repeat) of an authored reference, both spellings (``a.b`` and ``a|b``).

    A reference names its repeat only through an scv suffix (``weight#2``); without
    one it reads the base collection. Another repeat is read with ``GetRepeatedValue``.
    """
    from tricc_og.models.base import SCV_INSTANCE_MARKER, SCV_REPEAT_MARKER
    from tricc_og.visitors.tricc_project import reference_to_scv

    text = reference_to_scv(str(ref.value).strip('"'))
    text, _, repeat = text.partition(SCV_REPEAT_MARKER)
    text = text.split(SCV_INSTANCE_MARKER)[0]
    repeat = base_repeat(repeat or None)
    system, sep, code = text.partition("|")
    if not sep:
        return ("default", text, repeat)
    return (system, code.split("|")[0], repeat)


def _segments_in_order(project) -> List[TriccSegment]:
    ordered = []
    for process in project.order or list(project.segments):
        for segment in project.segments.get(process, []):
            if segment not in ordered:
                ordered.append(segment)
    for segs in project.segments.values():
        for segment in segs:
            if segment not in ordered:
                ordered.append(segment)
    return ordered


def _container_nodes(container) -> List[Tuple[str, TriccActivity]]:
    return [
        (scv, data["data"])
        for scv, data in container.graph.nodes(data=True)
        if isinstance(data.get("data"), TriccActivity) and data["data"] is not container
    ]


def _is_input(node) -> bool:
    if not isinstance(node, TriccTask):
        return False
    display = getattr(getattr(node, "display_type", None), "code", None)
    archetype = str((node.attributes or {}).get("archetype") or "")
    if archetype.rsplit("|", 1)[-1] in NON_INPUT_ARCHETYPES:
        return False
    return str(display) not in NON_INPUT_DISPLAY


def copy_for_segment(container: TriccActivity, ordinal: int) -> TriccActivity:
    """A copy of ``container`` for segment ``ordinal``: every node gets that instance.

    Containers inside it are left as they are; the caller copies them when the
    segment's walk reaches them, so a nested activity shared by two segments is also
    split, while two uses inside one segment share the copy.
    """
    copy = container.model_copy()
    copy.attributes = dict(container.attributes or {})
    copy.attributes["segment_instance_of"] = container.scv()
    copy.instance = ordinal
    copy.graph = nx.MultiDiGraph()
    copy.starts = set()
    mapping = {}
    for scv, data in container.graph.nodes(data=True):
        node = data.get("data")
        if node is None:
            continue
        if scv == container.scv():
            new = copy
        elif isinstance(node, TriccActivity):
            new = node
        else:
            new = node.model_copy()
            new.attributes = dict(node.attributes or {})
            new.instance = ordinal
        mapping[scv] = new.scv()
        copy.graph.add_node(new.scv(), data=new)
    for source, target, data in container.graph.edges(data=True):
        edge = dict(data)
        if edge.get("activity") == container.scv():
            edge["activity"] = copy.scv()
        copy.graph.add_edge(mapping[source], mapping[target], **edge)
    copy.starts.add(copy)
    return copy


def apply_segment_instances(project, containers: List[TriccActivity]) -> List[TriccActivity]:
    """Split what several segments share; returns the containers to export."""
    segments = [s for s in _segments_in_order(project) if s in containers]
    if len(segments) < 2:
        return containers
    by_scv = {c.scv(): c for c in containers}
    owner: Dict[str, int] = {}
    copies: Dict[Tuple[str, int], TriccActivity] = {}
    owned: Dict[int, List[TriccActivity]] = {}
    for ordinal, segment in enumerate(segments, start=1):
        owned[ordinal] = []
        queue = [segment]
        seen = set()
        while queue:
            container = queue.pop(0)
            if container.scv() in seen:
                continue
            seen.add(container.scv())
            owned[ordinal].append(container)
            owner.setdefault(container.scv(), ordinal)
            for scv, child in _container_nodes(container):
                child = by_scv.get(child.scv(), child)
                if isinstance(child, TriccSegment):
                    continue  # a goto to another segment is a jump, not ownership
                first = owner.get(child.scv())
                if first is None or first == ordinal:
                    owner.setdefault(child.scv(), ordinal)
                    queue.append(child)
                    continue
                key = (child.scv(), ordinal)
                if key not in copies:
                    copies[key] = copy_for_segment(child, ordinal)
                    by_scv[copies[key].scv()] = copies[key]
                    owner[copies[key].scv()] = ordinal
                    project.activities[copies[key].scv()] = copies[key]
                    logger.info(f"{child.scv()} is reached from segment {ordinal} too: instance {ordinal}")
                new = copies[key]
                nx.relabel_nodes(container.graph, {scv: new.scv()}, copy=False)
                container.graph.nodes[new.scv()]["data"] = new
                queue.append(new)

    # concepts authored in several segments: instance k in segment k
    first_segment: Dict[Tuple, int] = {}
    instances: Dict[Tuple, Dict[int, str]] = {}
    for ordinal in sorted(owned):
        for container in owned[ordinal]:
            relabel = {}
            for scv, data in container.graph.nodes(data=True):
                node = data.get("data")
                if node is None or isinstance(node, (TriccActivity, TriccSequence)):
                    continue
                if (node.attributes or {}).get("repeat_local"):
                    continue  # repeat=-1: asked wherever it is, never inherited (04)
                key = concept_key(node)
                first = first_segment.setdefault(key, ordinal)
                if first != ordinal and node.instance in (None, 0, 1):
                    node.instance = ordinal
                    relabel[scv] = node.scv()
                instances.setdefault(key, {})[node.instance or 1] = node.scv()
            if relabel:
                nx.relabel_nodes(container.graph, relabel, copy=False)
    shared = {k: v for k, v in instances.items() if len(v) > 1}
    project.attributes["segment_instances"] = {
        to_scv_str(*k[:3], repeat=k[3]): v for k, v in shared.items()
    }
    if not shared:
        return list(by_scv.values()) if copies else containers

    # a read takes the key of its own repeat: (system, code, repeat), never another one
    by_code = {}
    for key, numbers in shared.items():
        by_code.setdefault((key[0], key[1], key[3]), []).append((key, numbers))

    for ordinal, owned_containers in owned.items():
        for container in owned_containers:
            for _, data in container.graph.nodes(data=True):
                node = data.get("data")
                if node is None or isinstance(node, TriccActivity):
                    continue
                key = concept_key(node)
                numbers = shared.get(key)
                if numbers and _is_input(node) and (node.instance or 1) > 1:
                    node.attributes["skip_if_captured"] = [
                        numbers[n] for n in sorted(numbers) if n < (node.instance or 1)
                    ]
                if ordinal > 1:
                    for attr in CALCULATION_ATTR:
                        value = getattr(node, attr, None)
                        if isinstance(value, (TriccOperation, TriccReference)):
                            setattr(node, attr, _inherited_reads(value, by_code, ordinal))
            if ordinal > 1:
                for _, _, edge in container.graph.edges(data=True):
                    if isinstance(edge.get("condition"), (TriccOperation, TriccReference)):
                        edge["condition"] = _inherited_reads(edge["condition"], by_code, ordinal)
    logger.info(f"{len(shared)} concept(s) have one instance per segment")
    return list(by_scv.values())


def _inherited_reads(expr, by_code, ordinal):
    """References in segment ``ordinal`` read the newest instance up to that segment."""
    if isinstance(expr, list):
        return [_inherited_reads(e, by_code, ordinal) for e in expr]
    if isinstance(expr, TriccReference):
        matches = by_code.get(reference_key(expr))
        if not matches:
            return expr
        _, numbers = matches[0]
        chain = [numbers[n] for n in sorted(numbers, reverse=True) if n <= ordinal]
        if len(chain) < 2:
            return expr
        return TriccOperation(TriccOperator.COALESCE, [TriccReference(scv) for scv in chain])
    if isinstance(expr, TriccOperation):
        if expr.operator == TriccOperator.GET_REPEATED_VALUE:
            # names one repeat by its concept and slot; the serializers read the
            # concept as a plain reference
            return expr
        reference = [_inherited_reads(r, by_code, ordinal) for r in expr.reference]
        if any(a is not b for a, b in zip(reference, expr.reference)):
            return TriccOperation(expr.operator, reference)
    return expr
