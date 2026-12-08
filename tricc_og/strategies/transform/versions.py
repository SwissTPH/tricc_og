"""Versions of a concept merged onto the reused node (oo ``get_version_inheritance``).

oo: nodes that share a name (and repeat) are **versions**; each later version merges
the earlier ones (``merge_expressions``): a boolean is true when any version is
(``OR(expr, ISTRUE(prev) …)``), any other value takes the latest version that has one
(``COALESCE(latest, …, earliest)``).

og keeps **one node per concept per segment** (migration/19). After the segment
instances, nodes with the same scv are the same concept in the same segment, so:

- same name on one page: the loader keeps one node and records the other formulas in
  ``attributes["versions"]``;
- same name on several pages of one segment: one node per page, same scv.

Here every formula of a concept is collected in walk order (containers in export
order, then authored order) and the merged expression is set on each of its nodes, so
whichever survey row ``_merge_duplicate_rows`` keeps carries all versions.
Inputs are not merged: a question asked twice in one segment is reused, not versioned.
"""

from __future__ import annotations

import logging
from typing import Dict, List

from tricc_og.models.base import TriccActivity, TriccSequence, TriccTask
from tricc_og.models.operation import TriccOperation, TriccOperator
from tricc_og.strategies.transform.segments import _is_input

logger = logging.getLogger("default")


def _is_boolean(node, expressions) -> bool:
    data_type = str((node.attributes or {}).get("data_type") or "")
    if data_type.rsplit("|", 1)[-1] == "boolean":
        return True
    return all(
        isinstance(e, TriccOperation) and e.get_datatype() == "boolean" for e in expressions
    )


def merge_versions(expressions: List, boolean: bool):
    """Latest version first, as oo's ``merge_expressions``."""
    latest_first = list(reversed(expressions))
    if boolean:
        return TriccOperation(
            TriccOperator.OR,
            [latest_first[0]]
            + [TriccOperation(TriccOperator.ISTRUE, [e]) if not isinstance(e, TriccOperation)
               or e.get_datatype() != "boolean" else e for e in latest_first[1:]],
        )
    return TriccOperation(TriccOperator.COALESCE, latest_first)


def apply_versions(project, containers: List[TriccActivity]) -> int:
    nodes: Dict[str, List[TriccTask]] = {}
    formulas: Dict[str, List] = {}
    for container in containers:
        for scv, data in container.graph.nodes(data=True):
            node = data.get("data")
            if not isinstance(node, TriccTask) or isinstance(node, (TriccActivity, TriccSequence)):
                continue
            if _is_input(node):
                continue
            seen = nodes.setdefault(scv, [])
            if any(n is node for n in seen):
                continue
            seen.append(node)
            for version in [node] + list((node.attributes or {}).get("versions") or []):
                expression = getattr(version, "expression", None)
                if expression is None or isinstance(expression, str):
                    continue
                known = formulas.setdefault(scv, [])
                if not any(repr(expression) == repr(k) for k in known):
                    known.append(expression)
    merged = 0
    for scv, expressions in formulas.items():
        if len(expressions) < 2:
            continue
        group = nodes[scv]
        expression = merge_versions(expressions, _is_boolean(group[0], expressions))
        for node in group:
            node.expression = expression
            node.attributes["version_count"] = len(expressions)
        merged += 1
        logger.info(f"{scv}: {len(expressions)} versions merged")
    return merged
