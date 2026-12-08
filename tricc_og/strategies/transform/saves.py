"""``save:`` calculates (oo ``generate_save_calculate``), mapped onto node reuse.

A node with ``save: X`` (X not its own name) writes its value into concept X; other
pages read ``"X"``. oo creates one ``autosave`` calculate **per saving node** and
chains them as versions (the last one ORs the previous). og keeps one node per concept:
**one calculate X for all its savers**, whose expression is

- ``OR(ISTRUE(saver) …)`` when the savers are questions with a yes/no or coded
  answer (oo counts the selected terms, so a save is true when any saver holds);
- ``COALESCE(saver …)`` otherwise (a value: the first saver that has one).

The calculate has no in-edge, so the export places it like any isolated calculate
(oo ``activity.calculates``). It runs after the segment instances so the savers are
referenced by their final scv. A concept that is already authored as a node is left
alone: the save would shadow it.
"""

from __future__ import annotations

import logging
from typing import Dict, List

from tricc_og.models.base import (
    TriccActivity,
    TriccReference,
    TriccRefMixin,
    TriccSequence,
    TriccTask,
)
from tricc_og.models.operation import TriccOperation, TriccOperator

logger = logging.getLogger("default")

BOOLEAN_SAVERS = {"select_yesno", "select_one yesno", "yesno", "select_one", "select_multiple",
                  "not_available",
                  "select_accept"}


def save_target(node) -> str:
    """scv of the concept a node saves into, or '' when it does not save."""
    from tricc_og.visitors.tricc_project import reference_to_scv

    save = (node.attributes or {}).get("save")
    if not save or not isinstance(save, str):
        return ""
    target = reference_to_scv(save.strip().strip('"'))
    return target if target != node.scv() else ""


def _display(node) -> str:
    code = getattr(getattr(node, "display_type", None), "code", "") or ""
    return str(getattr(code, "value", code))


def apply_save_calculates(project, containers: List[TriccActivity]) -> int:
    savers: Dict[str, List] = {}
    home: Dict[str, TriccActivity] = {}
    authored = set()
    for container in containers:
        for scv, data in container.graph.nodes(data=True):
            node = data.get("data")
            if node is None or isinstance(node, (TriccActivity, TriccSequence)):
                continue
            authored.add(scv.split("::")[0].split("#")[0])
            target = save_target(node)
            if target:
                savers.setdefault(target, []).append(node)
                home.setdefault(target, container)
    created = 0
    for target, nodes in savers.items():
        if target in authored:
            logger.info(f"save {target}: the concept is authored as a node; saves ignored")
            continue
        system, sep, code = target.partition("|")
        if not sep:
            system, code = "default", target
        unique = list({n.scv(): n for n in nodes}.values())
        refs = [TriccReference(n.scv()) for n in unique]
        if all(_display(n) in BOOLEAN_SAVERS for n in unique):
            terms = [TriccOperation(TriccOperator.ISTRUE, [r]) for r in refs]
            expression = terms[0] if len(terms) == 1 else TriccOperation(TriccOperator.OR, terms)
        else:
            expression = refs[0] if len(refs) == 1 else TriccOperation(TriccOperator.COALESCE, refs)
        calc = TriccTask(code=code, system=system, display=f"save: {code}")
        calc.display_type = TriccRefMixin(system="tricc_type", code="calculate")
        calc.attributes["archetype"] = TriccRefMixin(system="tricc_type", code="logic").scv()
        calc.attributes["saved_from"] = [n.scv() for n in unique]
        calc.expression = expression
        home[target].graph.add_node(calc.scv(), data=calc)
        created += 1
    if created:
        logger.info(f"{created} save calculate(s) created")
    return created
