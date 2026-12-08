"""Option codes written as identifiers: ``"Q" = "OPT"`` reads ``OPT`` as a code.

CQL quotes identifiers with ``"`` and literals with ``'``. Authors (and the TRICC
editor since Global ALMANACH 7e60c2d) write an answer code as an identifier:
``"CHE.B7.B8.B9.DE01" = "CHE.B7.B8.B9.DE03"``. The parser makes it a
``TriccReference``, which names no node (options are not graph nodes in og, they live
in the select's ``value_set``), so the export wrote ``${B7_B8_B9_DE03}`` and pyxform
rejected the form.

tricc_oo resolves it in ``process_reference`` step 3: a name that no node holds but that
is an option of a select referenced in the same expression is that option, exported as
its code. og does the same here, once, before the transform: the reference becomes the
literal code (``TriccStatic``) as the choice list holds it (``B7.B8.B9.DE03``). A name that
a node holds stays a reference (oo step 1 comes first).

An option concept read on its own, with no select in the expression
(``"CHE.B12S1.DE02" is true``, Global 7e60c2d, was ``'CHE.B12S1.DE02' in
"CHE.B10S1.DE05"``), is that option being selected: ``selected(select, code)``, OR-ed
when several selects offer it. ``is true`` / ``is false`` around it become the
selection / its negation.
"""

from __future__ import annotations

import logging
from typing import Dict, Iterable, List, Set

from tricc_og.models.base import CALCULATION_ATTR, TriccReference, TriccStatic
from tricc_og.models.operation import TriccOperation, TriccOperator

logger = logging.getLogger("default")


def _base(scv: str) -> str:
    return str(scv).split("::")[0].split("#")[0]


def _key(value) -> str:
    from tricc_og.visitors.tricc_project import reference_to_scv

    return _base(reference_to_scv(str(value).strip('"')))


def _code(key: str) -> str:
    return key.partition("|")[2] or key


def _value_set_codes(node) -> Set[str]:
    vs = (getattr(node, "attributes", None) or {}).get("value_set")
    codes = set()
    if not isinstance(vs, dict):
        return codes
    compose = vs.get("compose") or {}
    for include in (compose.get("include") or []) if isinstance(compose, dict) else []:
        if isinstance(include, dict):
            for concept in include.get("concept") or []:
                if isinstance(concept, dict) and concept.get("code"):
                    codes.add(str(concept["code"]))
    return codes


def _references(expr) -> List[TriccReference]:
    if isinstance(expr, TriccReference):
        return [expr]
    if isinstance(expr, TriccOperation):
        return [r for r in expr.get_references() if isinstance(r, TriccReference)]
    return []


def apply_option_codes(project, containers: Iterable) -> int:
    """Rewrite option codes written as identifiers into literal codes. Returns the count."""
    containers = list(containers)
    nodes: Set[str] = set()
    options: Dict[str, Set[str]] = {}
    for container in containers:
        for scv, data in container.graph.nodes(data=True):
            key = _base(scv)
            nodes.add(key)
            codes = _value_set_codes(data.get("data"))
            if codes:
                options.setdefault(key, set()).update(codes)
    # selects of a required intervention, read from the encounter (migration/20)
    for select, codes in ((project.attributes or {}).get("required_options") or {}).items():
        options.setdefault(select, set()).update(codes)
    if not options:
        return 0
    count = 0

    def rewrite(expr, codes):
        nonlocal count
        if isinstance(expr, TriccReference):
            key = _key(expr.value)
            if key not in nodes and (_code(key) in codes or key in codes):
                count += 1
                # the code as the choice list holds it (value_set codes carry no system)
                return TriccStatic(value=_code(key) if _code(key) in codes else key)
            return expr
        if isinstance(expr, TriccOperation):
            reference = [rewrite(r, codes) for r in expr.reference]
            if any(a is not b for a, b in zip(reference, expr.reference)):
                return TriccOperation(expr.operator, reference)
        if isinstance(expr, list):
            return [rewrite(e, codes) for e in expr]
        return expr

    owners: Dict[str, List[str]] = {}
    for select, codes in options.items():
        for code in codes:
            owners.setdefault(code, []).append(select)

    def option_owners(ref):
        key = _key(ref.value)
        if key in nodes:
            return []
        return owners.get(_code(key)) or owners.get(key) or []

    def selected(ref, selects):
        nonlocal count
        count += 1
        key = _key(ref.value)
        code = TriccStatic(value=_code(key) if _code(key) in owners else key)
        terms = [TriccOperation(TriccOperator.SELECTED, [TriccReference(s), code]) for s in sorted(selects)]
        return terms[0] if len(terms) == 1 else TriccOperation(TriccOperator.OR, terms)

    def as_selection(expr):
        """An option concept read alone is its selection."""
        if isinstance(expr, TriccReference):
            selects = option_owners(expr)
            return selected(expr, selects) if selects else expr
        if isinstance(expr, TriccOperation):
            ref = expr.reference[0] if len(expr.reference) == 1 else None
            if expr.operator in (TriccOperator.ISTRUE, TriccOperator.ISFALSE) and isinstance(ref, TriccReference):
                selects = option_owners(ref)
                if selects:
                    term = selected(ref, selects)
                    return term if expr.operator == TriccOperator.ISTRUE else TriccOperation(TriccOperator.NOT, [term])
            reference = [as_selection(r) for r in expr.reference]
            if any(a is not b for a, b in zip(reference, expr.reference)):
                return TriccOperation(expr.operator, reference)
        return expr

    def fix(expr):
        refs = _references(expr)
        codes = set()
        for r in refs:
            codes |= options.get(_key(r.value), set())
        if codes:
            expr = rewrite(expr, codes)
        return as_selection(expr)

    for container in containers:
        for _, data in container.graph.nodes(data=True):
            node = data.get("data")
            for attr in CALCULATION_ATTR:
                value = getattr(node, attr, None)
                if isinstance(value, (TriccOperation, TriccReference)):
                    new = fix(value)
                    if new is not value:
                        setattr(node, attr, new)
        for _, _, data in container.graph.edges(data=True):
            cond = data.get("condition")
            if isinstance(cond, (TriccOperation, TriccReference)):
                data["condition"] = fix(cond)
    if count:
        logger.info(f"{count} option code(s) written as identifiers read as codes")
    return count
