"""Decision tables (tricc_oo feature/20261123-decision-tables, -dmn-named-overrides).

A table file ``tables/<id>.yaml``::

    id: diazepam
    hit_policy: first          # first | unique | rule_order
    inputs:  [{name: weight, concept: weight, type: decimal}, …]
    outputs: [{name: dose, type: string}]
    rules:
      - [">= 20", "-", "2.5"]

is read in any expression with ``DMN('diazepam', in1, in2)``, ``DMNFirst``, ``DMNList``,
``DMN('diazepam.dose', …)`` (an output by name), a trailing ``Tuple{input: value}``
(named arguments, ``null`` = no value), the built-in alias ``DrugDosage(table, age,
weight)`` and the project ``aliases``. An input left out is read from its column
``concept``.

The call is expanded into ordinary operations — ``IFS`` for first / unique,
``LIST_IF`` for rule_order — so every exporter handles it and the walk waits on the
inputs through plain references. Literal arguments are folded at build time.

Input cells are the FEEL unary-test subset oo accepts: ``-`` (any), ``null`` /
``not(null)``, ``< <= > >= =`` with a value, a bare value, ranges ``[a..b)``, ``(a..b]``,
lists ``a, b``, quoted text and ``true`` / ``false``.

Not ported: quantity columns with UCUM units (``ucumvert``), ODK secondary instances
for long tables, the built-in WHO z-score tables (og keeps its ``ZSCORE`` operator).
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

import yaml

from tricc_og.models.base import CALCULATION_ATTR, TriccReference, TriccStatic
from tricc_og.models.operation import TriccOperation, TriccOperator

logger = logging.getLogger("default")

TABLE_FUNCTIONS = ("DMN", "DMNFirst", "DMNList")
HIT_POLICIES = ("first", "unique", "rule_order")
NUMERIC_TYPES = ("integer", "decimal", "number", "quantity")


class DecisionTableError(ValueError):
    def __init__(self, code: str, message: str):
        super().__init__(f"{code}: {message}")
        self.code = code


@dataclass
class TableColumn:
    name: str
    type: str = "string"
    concept: Optional[str] = None
    retrievals: List[str] = field(default_factory=list)
    unit: Optional[str] = None


@dataclass
class DecisionTable:
    id: str
    inputs: List[TableColumn] = field(default_factory=list)
    outputs: List[TableColumn] = field(default_factory=list)
    rules: List[List[str]] = field(default_factory=list)
    hit_policy: str = "first"
    title: Optional[str] = None

    def output_index(self, name: Optional[str]) -> Optional[int]:
        if not name:
            return 0 if self.outputs else None
        for i, column in enumerate(self.outputs):
            if column.name == name:
                return i
        return None


@dataclass
class FunctionAlias:
    function: str = "DMN"
    args: List[str] = field(default_factory=list)


BUILTIN_ALIASES: Dict[str, FunctionAlias] = {
    "DrugDosage": FunctionAlias(function="DMN", args=["table", "age", "weight"]),
}


# ------------------------------------------------------------------ reading


def _columns(raw, path, key) -> List[TableColumn]:
    columns = []
    for item in raw or []:
        if isinstance(item, str):
            item = {"name": item}
        if not isinstance(item, dict) or not item.get("name"):
            raise DecisionTableError("E_DMN_TABLE", f"{path}: every {key} needs a name")
        retrievals = item.get("retrievals") or []
        columns.append(TableColumn(
            name=str(item["name"]), type=str(item.get("type") or "string"),
            concept=item.get("concept"), unit=item.get("unit"),
            retrievals=[retrievals] if isinstance(retrievals, str) else list(retrievals),
        ))
    return columns


def decode_table(doc: Any, path: str = "<table>") -> DecisionTable:
    if not isinstance(doc, dict) or not doc.get("id"):
        raise DecisionTableError("E_DMN_TABLE", f"{path}: a table needs an id")
    policy = str(doc.get("hit_policy") or "first")
    if policy not in HIT_POLICIES:
        raise DecisionTableError("E_DMN_TABLE", f"{path}: hit_policy {policy!r} is not one of {HIT_POLICIES}")
    table = DecisionTable(
        id=str(doc["id"]), title=doc.get("title"), hit_policy=policy,
        inputs=_columns(doc.get("inputs"), path, "input"),
        outputs=_columns(doc.get("outputs"), path, "output"),
    )
    width = len(table.inputs) + len(table.outputs)
    for i, row in enumerate(doc.get("rules") or []):
        cells = ["" if c is None else str(c) for c in (row or [])]
        if len(cells) != width:
            raise DecisionTableError(
                "E_DMN_TABLE", f"{path}: row {i + 1} has {len(cells)} cells, the table has {width} columns"
            )
        table.rules.append(cells)
    return table


def decode_aliases(value: Any) -> Dict[str, FunctionAlias]:
    out = {}
    for name, raw in (value or {}).items():
        rec = raw if isinstance(raw, dict) else {}
        function = rec.get("function") or "DMN"
        if function not in TABLE_FUNCTIONS:
            logger.warning(f"alias {name!r}: {function!r} is not a table function, skipped")
            continue
        out[str(name)] = FunctionAlias(function=function, args=[str(a) for a in rec.get("args") or []])
    return out


def load_decision_tables(project, files, config=None) -> Dict[str, DecisionTable]:
    """Read the tables listed in ``tricc.yaml`` onto ``project.decision_tables``."""
    for path in files:
        try:
            with open(path, encoding="utf-8") as handle:
                table = decode_table(yaml.safe_load(handle), path)
        except (OSError, yaml.YAMLError, DecisionTableError) as exc:
            logger.error(f"decision table {path}: {exc}")
            continue
        if table.id in project.decision_tables:
            logger.error(f"E_DMN_TABLE_TWICE: table {table.id} defined twice ({path})")
            continue
        for row in table.rules:  # parse once, report bad cells at load
            for cell, column in zip(row, table.inputs):
                try:
                    parse_cell(cell, column.type)
                except DecisionTableError as exc:
                    logger.error(f"decision table {table.id}: {exc}")
        project.decision_tables[table.id] = table
    aliases = decode_aliases(getattr(config, "aliases", None) if config is not None else None)
    project.attributes["table_aliases"] = {**BUILTIN_ALIASES, **aliases}
    return project.decision_tables


# ------------------------------------------------------------------ cells


@dataclass(frozen=True)
class CellTest:
    """``any``, ``null`` (``negated``), ``compare`` (op, value), ``range``, ``list``."""

    kind: str
    negated: bool = False
    op: str = "="
    value: Any = None
    low: Any = 0
    high: Any = 0
    low_in: bool = True
    high_in: bool = False
    items: Tuple["CellTest", ...] = ()


_NUMBER = re.compile(r"^-?\d+(?:\.\d+)?$")
_RANGE = re.compile(r"^([\[\(\]])\s*(-?\d+(?:\.\d+)?)\s*\.\.\s*(-?\d+(?:\.\d+)?)\s*([\]\)\[])$")
_COMPARE = re.compile(r"^(<=|>=|<|>|=)\s*(.+)$")


def _value(text: str, column_type: str):
    text = text.strip()
    if len(text) >= 2 and text[0] == text[-1] == '"':
        return text[1:-1]
    if text in ("true", "false"):
        return text == "true"
    if _NUMBER.match(text):
        return float(text) if "." in text else int(text)
    if column_type in NUMERIC_TYPES:
        raise DecisionTableError("E_DMN_CELL", f"{text!r} is not a number")
    return text


def _split_list(text: str) -> List[str]:
    parts, depth, quoted, current = [], 0, False, ""
    for char in text:
        if char == '"':
            quoted = not quoted
        elif not quoted and char in "[(":
            depth += 1
        elif not quoted and char in "])":
            depth -= 1
        if char == "," and depth == 0 and not quoted:
            parts.append(current)
            current = ""
        else:
            current += char
    parts.append(current)
    return [p.strip() for p in parts]


def parse_cell(cell: str, column_type: str = "string") -> CellTest:
    text = str(cell).strip()
    if text in ("", "-"):
        return CellTest("any")
    if text == "null":
        return CellTest("null")
    if text.replace(" ", "") == "not(null)":
        return CellTest("null", negated=True)
    parts = _split_list(text)
    if len(parts) > 1:
        return CellTest("list", items=tuple(parse_cell(p, column_type) for p in parts))
    match = _RANGE.match(text)
    if match:
        low_b, low, high, high_b = match.groups()
        return CellTest(
            "range", low=_value(low, "decimal"), high=_value(high, "decimal"),
            low_in=low_b == "[", high_in=high_b == "]",
        )
    match = _COMPARE.match(text)
    if match:
        return CellTest("compare", op=match.group(1), value=_value(match.group(2), column_type))
    return CellTest("compare", op="=", value=_value(text, column_type))


def parse_output(text: str, column_type: str):
    text = str(text).strip()
    if len(text) >= 2 and text[0] == text[-1] == '"':
        return text[1:-1]
    if column_type in NUMERIC_TYPES and _NUMBER.match(text):
        return float(text) if "." in text else int(text)
    if column_type == "boolean" and text in ("true", "false"):
        return text == "true"
    return text


def cell_matches(test: CellTest, value) -> bool:
    """Static evaluation of a cell on a literal argument (None = no value)."""
    if test.kind == "any":
        return True
    if test.kind == "null":
        return (value is not None) if test.negated else (value is None)
    if value is None:
        return False
    if test.kind == "list":
        return any(cell_matches(t, value) for t in test.items)
    try:
        if test.kind == "range":
            low_ok = value >= test.low if test.low_in else value > test.low
            high_ok = value <= test.high if test.high_in else value < test.high
            return low_ok and high_ok
        return {
            "=": lambda a, b: a == b, "<": lambda a, b: a < b, "<=": lambda a, b: a <= b,
            ">": lambda a, b: a > b, ">=": lambda a, b: a >= b,
        }[test.op](value, test.value)
    except TypeError:
        return False


# ------------------------------------------------------------------ calls

_NULL = object()


def _is_null(value) -> bool:
    return value is _NULL or (isinstance(value, TriccOperation) and value.operator == TriccOperator.NULL)


def call_name(op, aliases) -> Optional[str]:
    if not isinstance(op, TriccOperation):
        return None
    if op.operator == TriccOperator.DRUG_DOSAGE:
        return "DrugDosage"
    if op.operator == TriccOperator.NATIVE and op.reference and isinstance(op.reference[0], str):
        name = op.reference[0]
        if name in TABLE_FUNCTIONS or name in aliases:
            return name
    return None


def call_arguments(op) -> List[Any]:
    if op.operator == TriccOperator.NATIVE:
        return list(op.reference[1:])
    return list(op.reference)


def split_named(args) -> Tuple[List[Any], List[Tuple[str, Any]]]:
    """Positional arguments and the pairs of a trailing ``Tuple{…}``."""
    if args and isinstance(args[-1], TriccOperation) and args[-1].operator == TriccOperator.TUPLE:
        ref = args[-1].reference
        named = [(str(ref[i].value), ref[i + 1]) for i in range(0, len(ref) - 1, 2)]
        return args[:-1], named
    for arg in args:
        if isinstance(arg, TriccOperation) and arg.operator == TriccOperator.TUPLE:
            raise DecisionTableError("E_CALL_TUPLE_POSITION", "the Tuple of named arguments must come last")
    return args, []


def bind_call(name, args, tables, aliases, binder=None):
    """(table, output index, policy, values by input) for one call.

    ``binder`` (task 20, ``strategies/transform/calls.py``) chooses the value of a
    left-out input (fallback concept, earlier call, retrieval) and records the passed
    ones; without it a left-out input reads its column concept.
    """
    positional, named = split_named(list(args))
    if name in TABLE_FUNCTIONS:
        function, table_arg = name, (positional[0] if positional else None)
        bound = [(None, a) for a in positional[1:]]
    else:
        alias = aliases[name]
        function = alias.function
        table_at = alias.args.index("table") if "table" in alias.args else 0
        if len(positional) > len(alias.args):
            raise DecisionTableError(
                "E_CALL_ARITY", f"{name} takes {len(alias.args)} arguments ({', '.join(alias.args)})"
            )
        table_arg = positional[table_at] if table_at < len(positional) else None
        bound = [(alias.args[i], a) for i, a in enumerate(positional) if i != table_at]
    if not (isinstance(table_arg, TriccStatic) and isinstance(table_arg.value, str)):
        raise DecisionTableError("E_DMN_TABLE_NOT_STATIC", f"{name}: the table must be a text literal")
    table_id, _, output = table_arg.value.partition(".")
    table = resolve_table(table_id, tables)
    if table is None:
        known = ", ".join(sorted(tables)) or "none"
        raise DecisionTableError("E_DMN_TABLE_UNKNOWN", f"{name}: no table {table_id!r} (known: {known})")
    out_at = table.output_index(output or None)
    if out_at is None:
        raise DecisionTableError("E_DMN_TABLE_UNKNOWN", f"{name}: table {table_id!r} has no output {output!r}")
    names = [c.name for c in table.inputs]
    values: Dict[str, Any] = {}
    position = 0
    for key, value in bound:
        if key is None:
            if position >= len(names):
                raise DecisionTableError("E_CALL_ARITY", f"{name}: table {table_id!r} has {len(names)} inputs")
            key = names[position]
            position += 1
        if key not in names:
            raise DecisionTableError("E_CALL_ARG_UNKNOWN", f"{name}: table {table_id!r} has no input {key!r}")
        values[key] = value
    for key, value in named:
        if key not in names:
            raise DecisionTableError("E_CALL_ARG_UNKNOWN", f"{name}: table {table_id!r} has no input {key!r}")
        if key in values:
            raise DecisionTableError("E_CALL_ARG_TWICE", f"{name}: input {key!r} given twice")
        values[key] = value
    key = f"{table_id}.{table.outputs[out_at].name}" if table.outputs else table_id
    for column in table.inputs:
        if column.name in values:
            if binder is not None:
                binder.passed(key, column.name, values[column.name])
        elif binder is not None:
            value = binder.left_out(key, column.name, column.concept, column.retrievals)
            values[column.name] = _NULL if value is None else value
        else:
            # a left-out input is read from its column concept
            values[column.name] = TriccReference(column.concept) if column.concept else _NULL
    policy = table.hit_policy
    if function == "DMNFirst":
        policy = "first"
    elif function == "DMNList":
        policy = "rule_order"
    return table, out_at, policy, [values[c.name] for c in table.inputs]


def resolve_table(table_id, tables):
    """The project's table ``table_id``, else the built-in WHO table of that id (or None)."""
    table = (tables or {}).get(table_id)
    if table is None:
        from tricc_og.builders.anthro import builtin_table

        table = builtin_table(table_id)
    return table


def _and(items):
    return items[0] if len(items) == 1 else TriccOperation(TriccOperator.AND, items)


def _test_operation(test: CellTest, value):
    if test.kind == "null":
        return TriccOperation(TriccOperator.ISNOTNULL if test.negated else TriccOperator.ISNULL, [value])
    if test.kind == "list":
        return TriccOperation(TriccOperator.OR, [_test_operation(t, value) for t in test.items])
    if test.kind == "range":
        low = TriccOperator.MORE_OR_EQUAL if test.low_in else TriccOperator.MORE
        high = TriccOperator.LESS_OR_EQUAL if test.high_in else TriccOperator.LESS
        return _and([
            TriccOperation(low, [value, TriccStatic(test.low)]),
            TriccOperation(high, [value, TriccStatic(test.high)]),
        ])
    operator = {
        "=": TriccOperator.EQUAL, "<": TriccOperator.LESS, "<=": TriccOperator.LESS_OR_EQUAL,
        ">": TriccOperator.MORE, ">=": TriccOperator.MORE_OR_EQUAL,
    }[test.op]
    return TriccOperation(operator, [value, TriccStatic(test.value)])


def _static(value) -> Tuple[bool, Any]:
    if _is_null(value):
        return True, None
    if isinstance(value, TriccStatic):
        return True, value.value
    return False, None


def expand_table(table: DecisionTable, values, out_at: int, policy: str):
    operands = []
    for value, column in zip(values, table.inputs):
        static, literal = _static(value)
        if static:
            operands.append((True, literal))
        elif column.type == "integer":
            # an integer column compares the whole part (age in months 11.9 is 11)
            operands.append((False, TriccOperation(TriccOperator.FLOOR, [value])))
        else:
            operands.append((False, value))
    out_type = table.outputs[out_at].type
    rows = []
    for row in table.rules:
        conditions, possible = [], True
        for (static, operand), cell, column in zip(operands, row, table.inputs):
            test = parse_cell(cell, column.type)
            if test.kind == "any":
                continue
            if static:
                if not cell_matches(test, operand):
                    possible = False
                    break
                continue
            conditions.append(_test_operation(test, operand))
        if possible:
            output = parse_output(row[len(table.inputs) + out_at], out_type)
            rows.append((_and(conditions) if conditions else None, TriccStatic(output)))
    if policy == "rule_order":
        if not rows:
            logger.warning(f"decision table {table.id!r}: no row can match these arguments")
        return TriccOperation(
            TriccOperator.LIST_IF, [[c, v] if c is not None else v for c, v in rows]
        )
    pairs = []
    for cond, value in rows:
        if cond is None:
            return TriccOperation(TriccOperator.IFS, [*pairs, value]) if pairs else value
        pairs.append([cond, value])
    if not pairs:
        logger.warning(f"decision table {table.id!r}: no row can match these arguments")
        return TriccStatic("")
    return TriccOperation(TriccOperator.IFS, pairs)


def expand_table_calls(expr, tables, aliases, binder=None):
    """``expr`` with every table call replaced by its expansion (children first)."""
    if isinstance(expr, list):
        return [expand_table_calls(e, tables, aliases, binder) for e in expr]
    if not isinstance(expr, TriccOperation):
        return expr
    reference = [expand_table_calls(r, tables, aliases, binder) for r in expr.reference]
    name = call_name(expr, aliases)
    if name is None:
        if any(a is not b for a, b in zip(reference, expr.reference)):
            return TriccOperation(expr.operator, reference)
        return expr
    probe = TriccOperation(expr.operator, reference)
    table, out_at, policy, values = bind_call(name, call_arguments(probe), tables, aliases, binder)
    return expand_table(table, values, out_at, policy)


def contains_table_call(expr, aliases) -> bool:
    if isinstance(expr, list):
        return any(contains_table_call(e, aliases) for e in expr)
    if not isinstance(expr, TriccOperation):
        return False
    return call_name(expr, aliases) is not None or any(
        contains_table_call(r, aliases) for r in expr.reference
    )


def expand_project_tables(project, containers) -> int:
    """Expand the table calls of every node and edge condition of ``containers``.

    Runs in the transform, after gotos and blocks are resolved, so a rendered block
    copy is covered. A bad call is reported (``E_DMN_*`` / ``E_CALL_*``) and left as
    authored. Returns the number of expressions expanded.
    """
    tables = getattr(project, "decision_tables", None) or {}
    if not tables:
        # no table in the project: legacy DRUG_DOSAGE keeps its own export
        return 0
    aliases = (project.attributes or {}).get("table_aliases") or dict(BUILTIN_ALIASES)
    count = 0
    seen = set()

    def expand(expr, where):
        nonlocal count
        if not contains_table_call(expr, aliases):
            return expr
        try:
            expanded = expand_table_calls(expr, tables, aliases)
        except DecisionTableError as exc:
            logger.error(f"{where}: {exc}")
            return expr
        count += 1
        return expanded

    for container in containers:
        for _, data in container.graph.nodes(data=True):
            node = data.get("data")
            if node is None or id(node) in seen:
                continue
            seen.add(id(node))
            for attr in CALCULATION_ATTR:
                value = getattr(node, attr, None)
                if value is not None:
                    new = expand(value, f"{node.scv()}.{attr}")
                    if new is not value:
                        setattr(node, attr, new)
        for _, _, data in container.graph.edges(data=True):
            condition = data.get("condition")
            if condition is not None:
                data["condition"] = expand(condition, f"edge condition in {container.scv()}")
    return count
