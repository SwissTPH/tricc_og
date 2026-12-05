"""Calls: calculate functions, decision tables, retrievals (migration/20).

oo binds a call when the walk instantiates the node that holds it
(feature/20261125-calculate-functions §2). og has no prev/next walk at that point, so
the transform walks the containers in **export order** and, inside one, in
**topological order**; a free-standing calculate (no edge into it) is placed just
before the first node that reads it, or at the end. That order is the "earlier" of the
spec.

A parameter left out of a call takes, in order (§2.3):

1. its **fallback concept** (DMN: the column ``concept``) when a node collects it
   **earlier** in that order — a reference to it, which in og reads the one node of
   that concept (versions merged, task 19);
2. the argument of the same parameter in the **latest earlier call** of the same
   function (DMN: same table and output), carried over **as written**;
3. its first **retrieval** (``#code``): a hidden read node (below);
4. no value (``null``).

A passed value is used as is; a passed ``null`` is no value and looks nothing up.
Every bound call is listed in ``project.attributes["data_needs"]`` (calculate,
function, parameter, step, source), the oo data needs report.

Functions come from the project CQL libraries (tricc.yaml ``libraries``):
``define function F(p Type, …) returns T: <body>`` with optional
``@param.p: fallback=<concept> retrievals=#a,#b`` tags in the comment above. A call is
expanded inline: the body with each parameter replaced by its bound value.

Retrievals (feature/20261109, 20261125 §3): ``"#code"`` and ``Retrieve('code')`` read a
dictionary entry; ``Retrieve('concept', window[, field])`` is an implied read. Each
distinct read becomes **one hidden read node per container** (archetype ``populate``,
``context`` history/encounter), hung off the container start: reused, never copied per
use. Export name ``r_<code>``; implied reads ``r_<concept>_<window>[_<field>]``.
"""

from __future__ import annotations

import copy
import glob
import logging
import os
import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

import networkx as nx

from tricc_og.builders.cql_to_operation import transform_cql_to_operation
from tricc_og.builders.decision_table import (
    BUILTIN_ALIASES,
    DecisionTableError,
    call_arguments,
    call_name,
    expand_table_calls,
    split_named,
)
from tricc_og.models.base import (
    CALCULATION_ATTR,
    TriccActivity,
    TriccReference,
    TriccRefMixin,
    TriccSequence,
    TriccStatic,
    TriccTask,
)
from tricc_og.models.operation import TriccOperation, TriccOperator
from tricc_og.models.tricc import TriccNodeType

logger = logging.getLogger("default")

NULL = TriccOperation(TriccOperator.NULL, [])


# ------------------------------------------------------------------ functions


@dataclass
class FunctionParam:
    name: str
    type: str = "string"
    fallback: Optional[str] = None
    retrievals: List[str] = field(default_factory=list)


@dataclass
class FunctionSignature:
    name: str
    params: List[FunctionParam] = field(default_factory=list)
    returns: Optional[str] = None
    body: Any = None
    source: str = ""


_DEFINE_RE = re.compile(
    r"(?:/\*(?P<doc>(?:(?!\*/).)*)\*/\s*)?"
    r"define\s+function\s+(?P<name>\"[^\"]+\"|\w+)\s*\((?P<params>[^)]*)\)\s*"
    r"(?:returns\s+(?P<returns>\w+)\s*)?:\s*(?P<body>.*?)(?=(?:/\*(?:(?!\*/).)*\*/\s*)?define\s|\Z)",
    re.S,
)
_TAG_RE = re.compile(r"@param\.(\w+)\s*:\s*(.*)")


def parse_library(text: str, source: str = "") -> Dict[str, FunctionSignature]:
    functions = {}
    for match in _DEFINE_RE.finditer(text):
        name = match.group("name").strip('"')
        params = []
        for part in [p.strip() for p in match.group("params").split(",") if p.strip()]:
            pname, _, ptype = part.partition(" ")
            params.append(FunctionParam(pname.strip('"'), ptype.strip() or "string"))
        for tag in _TAG_RE.finditer(match.group("doc") or ""):
            param = next((p for p in params if p.name.lower() == tag.group(1).lower()), None)
            if param is None:
                logger.error(f"E_FUNCTION_PARAM_UNKNOWN: {name}: @param.{tag.group(1)} names no parameter")
                continue
            for item in tag.group(2).split():
                key, _, value = item.partition("=")
                if key == "fallback":
                    param.fallback = value
                elif key == "retrievals":
                    param.retrievals = [v for v in value.split(",") if v]
        body_text = match.group("body").strip()
        body = transform_cql_to_operation(body_text, context=f"function {name}") if body_text else None
        if name in functions:
            logger.error(f"E_FUNCTION_TWICE: {name} is defined twice")
        functions[name] = FunctionSignature(name, params, match.group("returns"), body, source)
    return functions


def load_libraries(project, paths: List[str]) -> int:
    functions = project.attributes.setdefault("functions", {})
    for path in paths:
        with open(path, encoding="utf-8") as handle:
            for name, sig in parse_library(handle.read(), path).items():
                if name in functions:
                    logger.error(f"E_FUNCTION_TWICE: {name} is defined in {functions[name].source} and {path}")
                functions[name] = sig
    return len(functions)


PARAM_EXT = "http://tricc.org/fhir/StructureDefinition/function-parameter"
BODY_EXT = "http://tricc.org/fhir/StructureDefinition/function-body"


def dictionary_functions(project) -> Dict[str, FunctionSignature]:
    """Functions described in the calculate dictionary (concept extensions, §1)."""
    found = {}
    for code, concept in (getattr(project, "terminology", None) or {}).items():
        extensions = concept.get("extension") or []
        params, body = [], None
        for ext in extensions:
            if ext.get("url") == PARAM_EXT:
                sub = {}
                retrievals = []
                for item in ext.get("extension") or []:
                    if item.get("url") == "retrieval":
                        retrievals.append(item.get("valueCode"))
                    elif item.get("url") == "fallback":
                        sub["fallback"] = (item.get("valueCoding") or {}).get("code")
                    else:
                        sub[item.get("url")] = item.get("valueString") or item.get("valueCode")
                params.append(FunctionParam(sub.get("name"), sub.get("type") or "string",
                                            sub.get("fallback"), retrievals))
            elif ext.get("url") == BODY_EXT:
                text = (ext.get("valueExpression") or {}).get("expression")
                if text:
                    body = transform_cql_to_operation(text, context=f"function {code}")
        if params or body is not None:
            data_type = next((p.get("valueCode") for p in concept.get("property") or []
                              if p.get("code") == "dataType"), None)
            found[code] = FunctionSignature(code, params, data_type, body, "dictionary")
    return found


def link_functions(library: Dict[str, FunctionSignature], dictionary: Dict[str, FunctionSignature]):
    """A library function and a dictionary concept with the same code are one function."""
    merged = dict(dictionary)
    for name, lib in library.items():
        entry = merged.get(name)
        if entry is None:
            merged[name] = lib
            continue
        if entry.body is not None and lib.body is not None:
            logger.error(f"E_FUNCTION_TWICE: {name} has a body in the dictionary and in {lib.source}")
        if entry.params and [p.name.lower() for p in entry.params] != [p.name.lower() for p in lib.params]:
            logger.error(f"E_FUNCTION_SIGNATURE_MISMATCH: {name}: parameters differ between dictionary and library")
            merged[name] = lib
            continue
        params = []
        for i, lp in enumerate(lib.params):
            dp = entry.params[i] if i < len(entry.params) else None
            if dp and lp.fallback and dp.fallback and lp.fallback != dp.fallback:
                logger.error(f"E_FUNCTION_SIGNATURE_MISMATCH: {name}.{lp.name}: fallbacks differ")
            params.append(FunctionParam(
                lp.name, lp.type,
                lp.fallback or (dp.fallback if dp else None),
                lp.retrievals or (dp.retrievals if dp else []),
            ))
        merged[name] = FunctionSignature(
            name, params, lib.returns or entry.returns,
            lib.body if lib.body is not None else entry.body, f"dictionary+{lib.source}",
        )
    return merged


def function_call(op, functions) -> Optional[FunctionSignature]:
    if (
        isinstance(op, TriccOperation)
        and op.operator == TriccOperator.NATIVE
        and op.reference
        and isinstance(op.reference[0], str)
    ):
        return functions.get(op.reference[0])
    return None


def _substitute(expr, values: Dict[str, Any]):
    if isinstance(expr, list):
        return [_substitute(e, values) for e in expr]
    if isinstance(expr, TriccReference):
        key = str(expr.value).strip('"').lower()
        if key in values:
            return copy.deepcopy(values[key])
        return expr
    if isinstance(expr, TriccOperation):
        return TriccOperation(expr.operator, [_substitute(r, values) for r in expr.reference])
    return expr


# ------------------------------------------------------------------ retrievals


def retrieval_read(op) -> Optional[Tuple[str, Optional[str], Optional[str], str]]:
    """(code or concept, window, field, context) when ``op`` is a retrieval, else None."""
    if isinstance(op, TriccReference):
        value = str(op.value).strip('"')
        if value.startswith("#"):
            if "@" in value:
                logger.error(
                    f"E_RETRIEVAL_QUOTED_IMPLIED: \"{value}\": write Retrieve('{value[1:].split('@')[0]}', …)"
                )
                return None
            return (value[1:], None, None, "dictionary")
        return None
    if (
        isinstance(op, TriccOperation)
        and op.operator == TriccOperator.NATIVE
        and op.reference
        and op.reference[0] == "Retrieve"
    ):
        args = op.reference[1:]
        literal = []
        for arg in args:
            if isinstance(arg, TriccStatic):
                literal.append(str(arg.value))
            elif isinstance(arg, TriccOperation) and arg.operator == TriccOperator.NULL:
                literal.append(None)
            else:
                logger.error(f"E_RETRIEVAL_STATIC: Retrieve arguments must be literals ({arg!r})")
                return None
        if len(literal) == 1:
            return (literal[0], None, None, "dictionary")
        window = literal[1]
        context = "encounter" if window == "encounter" else "history"
        fld = literal[2] if len(literal) > 2 and literal[2] != "value" else None
        return (literal[0], window, fld, context)
    return None


def retrieval_code(read) -> str:
    code, window, fld, context = read
    if context == "dictionary":
        name = f"r_{code}"
    else:
        name = f"r_{code}_{'any' if window is None else window}"
        if fld:
            name += f"_{fld}"
    return re.sub(r"[^A-Za-z0-9_]", "_", name)


def _retrieval_node(project, container, read) -> TriccTask:
    code = retrieval_code(read)
    system = getattr(getattr(project, "config", None), "retrieve_code_system", None) or "default"
    existing = [
        d["data"] for _, d in container.graph.nodes(data=True)
        if isinstance(d.get("data"), TriccTask) and d["data"].code == code
    ]
    if existing:
        return existing[0]
    node = TriccTask(code=code, system="default", display=read[0])
    node.display_type = TriccRefMixin(system="tricc_type", code=TriccNodeType.input)
    node.attributes.update({
        "archetype": TriccRefMixin(system="tricc_type", code="populate").scv(),
        "context": read[3] if read[3] != "dictionary" else "history",
        "retrieval": {"code": read[0], "window": read[1], "field": read[2],
                      "kind": read[3], "code_system": system},
    })
    from tricc_og.builders.datadictionnary import add_concept

    node.concept = add_concept(project.code_systems, "default", code, read[0], {
        "archetype": node.attributes["archetype"], "display_type": "hidden",
        "context": node.attributes["context"],
    })
    container.graph.add_node(node.scv(), data=node)
    start = next(iter(container.starts), container)
    from tricc_og.visitors.tricc_project import add_flow

    add_flow(container.graph, container, start.scv(), node.scv())
    return node


# ------------------------------------------------------------------ walk order


def _concept_key(text) -> str:
    from tricc_og.visitors.tricc_project import reference_to_scv

    scv = reference_to_scv(str(text).strip('"'))
    return scv.split("::")[0].split("#")[0]


def _references(expr) -> List[str]:
    out = []
    if isinstance(expr, list):
        for e in expr:
            out += _references(e)
    elif isinstance(expr, TriccReference):
        out.append(_concept_key(expr.value))
    elif isinstance(expr, TriccOperation):
        for r in expr.reference:
            out += _references(r)
    return out


_TEXT_REF = re.compile(r"\$\{([^}]+)\}")


def node_reads(node) -> List[str]:
    """Concepts a node reads: its expressions and the ``${x}`` of its texts."""
    out = []
    for attr in CALCULATION_ATTR:
        out += _references(getattr(node, attr, None))
    for text in (getattr(node, "display", None), (getattr(node, "attributes", None) or {}).get("hint")):
        if isinstance(text, str):
            out += [_concept_key(m) for m in _TEXT_REF.findall(text)]
    return out


def walk_order(container) -> List[Any]:
    graph = container.graph
    nodes = {scv: d.get("data") for scv, d in graph.nodes(data=True)}
    try:
        ordered = list(nx.topological_sort(graph))
    except nx.NetworkXUnfeasible:
        ordered = list(graph.nodes)
    start = next(iter(container.starts), container).scv()
    isolated = [s for s in ordered if s != start and graph.in_degree(s) == 0]
    main = [s for s in ordered if s not in isolated]
    result = [nodes[s] for s in main if nodes.get(s) is not None]
    for scv in isolated:
        node = nodes.get(scv)
        if node is None:
            continue
        key = _concept_key(scv)
        reader = next((i for i, n in enumerate(result) if key in node_reads(n)), None)
        if reader is None:
            result.append(node)
        else:
            result.insert(reader, node)
    return result


# ------------------------------------------------------------------ binding


class Binder:
    """State of the walk: what was collected, what earlier calls passed."""

    def __init__(self, project):
        self.project = project
        self.collected = set()
        self.earlier: Dict[Tuple[str, str], Any] = {}
        self.container = None
        self.calculate = None
        self.function = None
        self.records: List[Dict[str, Any]] = []

    def passed(self, key, name, value):
        source = "null" if _is_null(value) else "passed"
        if source == "passed":
            self.earlier[(key, name.lower())] = copy.deepcopy(value)
        self._record(key, name, source, _describe(value))

    def left_out(self, key, name, fallback, retrievals):
        if fallback and _concept_key(fallback) in self.collected:
            self._record(key, name, "form", fallback)
            return TriccReference(fallback)
        carried = self.earlier.get((key, name.lower()))
        if carried is not None:
            self._record(key, name, "earlier_call", _describe(carried))
            return copy.deepcopy(carried)
        for code in retrievals or []:
            read = retrieval_read(TriccReference(code if code.startswith("#") else f"#{code}"))
            if read and self.container is not None:
                node = _retrieval_node(self.project, self.container, read)
                self._record(key, name, "retrieval", code)
                return TriccReference(node.scv())
        self._record(key, name, "none", None)
        return None

    def _record(self, key, name, step, source):
        self.records.append({
            "calculate": self.calculate, "function": key, "parameter": name,
            "step": step, "source": source,
        })


def _is_null(value) -> bool:
    return isinstance(value, TriccOperation) and value.operator == TriccOperator.NULL


def _describe(value):
    if isinstance(value, TriccReference):
        return str(value.value)
    if isinstance(value, TriccStatic):
        return value.value
    return repr(value)


def expand_function_call(op, sig: FunctionSignature, binder: Binder):
    positional, named = split_named(call_arguments(op))
    if len(positional) > len(sig.params):
        raise DecisionTableError("E_CALL_ARITY", f"{sig.name} takes {len(sig.params)} arguments")
    values: Dict[str, Any] = {}
    for param, value in zip(sig.params, positional):
        values[param.name.lower()] = value
    for key, value in named:
        param = next((p for p in sig.params if p.name.lower() == key.lower()), None)
        if param is None:
            raise DecisionTableError("E_CALL_ARG_UNKNOWN", f"{sig.name} has no parameter {key!r}")
        if param.name.lower() in values:
            raise DecisionTableError("E_CALL_ARG_TWICE", f"{sig.name}: {key!r} given twice")
        values[param.name.lower()] = value
    for param in sig.params:
        k = param.name.lower()
        if k in values:
            binder.passed(sig.name, param.name, values[k])
        else:
            value = binder.left_out(sig.name, param.name, param.fallback, param.retrievals)
            values[k] = NULL if value is None else value
    if sig.body is None:
        raise DecisionTableError("E_FUNCTION_NO_BODY", f"{sig.name} has no body")
    return TriccOperation(TriccOperator.PARENTHESIS, [_substitute(sig.body, values)])


def _expand(expr, project, binder, tables, aliases, functions):
    if isinstance(expr, list):
        return [_expand(e, project, binder, tables, aliases, functions) for e in expr]
    read = retrieval_read(expr)
    if read is not None and binder.container is not None:
        node = _retrieval_node(project, binder.container, read)
        return TriccReference(node.scv())
    if not isinstance(expr, TriccOperation):
        return expr
    reference = [_expand(r, project, binder, tables, aliases, functions) for r in expr.reference]
    changed = any(a is not b for a, b in zip(reference, expr.reference))
    current = TriccOperation(expr.operator, reference) if changed else expr
    sig = function_call(current, functions)
    if sig is not None:
        return expand_function_call(current, sig, binder)
    if tables and call_name(current, aliases):
        return expand_table_calls(current, tables, aliases, binder)
    return current


def _has_call(expr, tables, aliases, functions) -> bool:
    if isinstance(expr, list):
        return any(_has_call(e, tables, aliases, functions) for e in expr)
    if retrieval_read(expr) is not None:
        return True
    if isinstance(expr, TriccOperation):
        if function_call(expr, functions) or (tables and call_name(expr, aliases)):
            return True
        return any(_has_call(r, tables, aliases, functions) for r in expr.reference)
    return False


def _drop_unread_free_calculates(project, containers, tables, aliases, functions) -> None:
    """oo §2.5: a free-standing calculate holding a call that nobody reads is dropped,
    unless its value is recorded (``save``, or a concept of the project terminology)."""
    from tricc_og.builders.terminology import find_concept

    read = set()
    for container in containers:
        for _, data in container.graph.nodes(data=True):
            node = data.get("data")
            if node is not None:
                read.update(node_reads(node))
        for _, _, data in container.graph.edges(data=True):
            read.update(_references(data.get("condition")))
    for container in containers:
        start = next(iter(container.starts), container).scv()
        for scv in list(container.graph.nodes):
            node = container.graph.nodes[scv].get("data")
            if (
                scv == start
                or not isinstance(node, TriccTask)
                or container.graph.in_degree(scv)
                or container.graph.out_degree(scv)
                or not _has_call(getattr(node, "expression", None), tables, aliases, functions)
                or _concept_key(scv) in read
                or (node.attributes or {}).get("save")
            ):
                continue
            try:
                recorded = find_concept(project, node.code) is not None
            except Exception:
                recorded = False
            if not recorded:
                logger.info(f"{scv}: free-standing calculate read by nobody and not recorded; dropped")
                container.graph.remove_node(scv)


def apply_calls(project, containers: List[TriccActivity]) -> int:
    tables = getattr(project, "decision_tables", None) or {}
    aliases = (project.attributes or {}).get("table_aliases") or dict(BUILTIN_ALIASES)
    functions = link_functions((project.attributes or {}).get("functions") or {}, dictionary_functions(project))
    project.attributes["functions"] = functions
    _drop_unread_free_calculates(project, containers, tables, aliases, functions)
    binder = Binder(project)
    count = 0
    seen = set()
    for container in containers:
        binder.container = container
        for node in walk_order(container):
            if node is None or node is container or id(node) in seen:
                continue
            seen.add(id(node))
            binder.calculate = node.scv()
            for attr in CALCULATION_ATTR:
                value = getattr(node, attr, None)
                if value is None or isinstance(value, str):
                    continue
                if not _has_call(value, tables, aliases, functions):
                    continue
                try:
                    setattr(node, attr, _expand(value, project, binder, tables, aliases, functions))
                    count += 1
                except DecisionTableError as exc:
                    logger.error(f"{node.scv()}.{attr}: {exc}")
            if isinstance(node, TriccTask) and not isinstance(node, TriccSequence):
                binder.collected.add(_concept_key(node.scv()))
        binder.calculate = None
        for _, _, data in container.graph.edges(data=True):
            condition = data.get("condition")
            if condition is not None and not isinstance(condition, str) and _has_call(
                condition, tables, aliases, functions
            ):
                try:
                    data["condition"] = _expand(condition, project, binder, tables, aliases, functions)
                    count += 1
                except DecisionTableError as exc:
                    logger.error(f"{container.scv()} edge: {exc}")
    project.attributes["data_needs"] = binder.records
    return count
