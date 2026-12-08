"""CQL and FHIRPath serializers for TriccOperation (parity with tricc_oo).

XLSForm stays on ``XLSFormStrategy``. Questionnaire enableWhen still uses
``FHIRStrategy.get_tricc_operation_expression`` (simpler FHIRPath). These
serializers match the oo unit-test contract in ``test_operation_expression``.
"""

from __future__ import annotations

from decimal import Decimal, InvalidOperation

from tricc_og.builders.utils import clean_name
from tricc_og.models.base import TriccReference, TriccStatic
from tricc_og.models.operation import TriccOperation, TriccOperator

_NUMERIC_LITERAL = __import__("re").compile(r"^-?\d+(\.\d+)?$")
_DECIMAL_ONE = Decimal("1.0")


def format_fhirpath_decimal(value) -> str:
    if isinstance(value, bool) or value is None:
        raise ValueError(f"not a decimal literal: {value!r}")
    try:
        number = value if isinstance(value, Decimal) else Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError) as exc:
        raise ValueError(f"not a decimal literal: {value!r}") from exc
    if number == number.to_integral_value():
        return format(number.quantize(_DECIMAL_ONE), "f")
    rendered = format(number, "f")
    whole, _, frac = rendered.partition(".")
    frac = frac.rstrip("0") or "0"
    return f"{whole}.{frac}"


def yes_no_literal(expr, originals=None, index=1):
    """A yes/no question is a FHIR ``boolean`` item: ``'yes'``/``'no'`` → ``true``/``false``
    (oo fix/20260902-select-operand-coded-equality)."""
    original = None
    if originals is not None and len(originals) > index:
        original = originals[index]
    value = getattr(original, "value", None) if isinstance(original, TriccStatic) else None
    if isinstance(value, str) and value.lower() in ("yes", "no"):
        return "true" if value.lower() == "yes" else "false"
    return expr


class _BaseSerializer:
    def serialize(self, expression):
        if isinstance(expression, TriccOperation):
            return self.expression(expression)
        return self.operand(expression)

    def expression(self, operation):
        if not hasattr(operation, "reference"):
            return self.operand(operation)
        refs = []
        originals = []
        for r in operation.reference:
            originals.append(r)
            if isinstance(r, list):
                refs.append(
                    [
                        self.expression(sr) if isinstance(sr, TriccOperation) else self.operand(sr)
                        for sr in r
                    ]
                )
            elif isinstance(r, TriccOperation):
                refs.append(self.expression(r))
            else:
                refs.append(self.operand(r))
        method = getattr(self, f"op_{operation.operator}", None)
        if method is None:
            raise NotImplementedError(
                f"{self.__class__.__name__} does not support operator '{operation.operator}'"
            )
        return method(refs, originals)


class CqlSerializer(_BaseSerializer):
    def operand(self, r):
        if isinstance(r, TriccOperation):
            return self.expression(r)
        if isinstance(r, TriccReference):
            code = str(r.value).replace("'", "\\'")
            return f"Helper.GetObservationValue('{code}')"
        if isinstance(r, TriccStatic):
            value = r.value
            if isinstance(value, bool):
                return "true" if value else "false"
            if isinstance(value, str):
                return f"'{value}'"
            return str(value)
        if isinstance(r, bool):
            return "true" if r else "false"
        if isinstance(r, str):
            return f"'{r}'"
        if isinstance(r, (int, float)):
            return str(r)
        raise NotImplementedError(f"CQL operand {type(r)} not supported")

    def op_equal(self, refs, originals=None):
        return f"{refs[0]} = {refs[1]}"

    def op_not_equal(self, refs, originals=None):
        return f"{refs[0]} != {refs[1]}"

    def op_and(self, refs, originals=None):
        return " and ".join(refs)

    def op_or(self, refs, originals=None):
        return " or ".join(refs)

    def op_not(self, refs, originals=None):
        return f"not {refs[0]}"

    def op_plus(self, refs, originals=None):
        return " + ".join(refs)

    def op_minus(self, refs, originals=None):
        if len(refs) > 1:
            return " - ".join(refs)
        return f"-{refs[0]}"

    def op_more(self, refs, originals=None):
        return f"{refs[0]} > {refs[1]}"

    def op_less(self, refs, originals=None):
        return f"{refs[0]} < {refs[1]}"

    def op_more_or_equal(self, refs, originals=None):
        return f"{refs[0]} >= {refs[1]}"

    def op_less_or_equal(self, refs, originals=None):
        return f"{refs[0]} <= {refs[1]}"

    def op_istrue(self, refs, originals=None):
        return f"({refs[0]} is true)"

    def op_isnottrue(self, refs, originals=None):
        return f"({refs[0]} is not true)"

    def op_isfalse(self, refs, originals=None):
        return f"({refs[0]} is false)"

    def op_isnotfalse(self, refs, originals=None):
        return f"({refs[0]} is not false)"

    def op_isnull(self, refs, originals=None):
        return f"({refs[0]} is null)"

    def op_isnotnull(self, refs, originals=None):
        return f"({refs[0]} is not null)"

    def op_exists(self, refs, originals=None):
        return f"({refs[0]} is not null)"

    def op_notexists(self, refs, originals=None):
        return f"({refs[0]} is null)"

    def op_selected(self, refs, originals=None):
        return f"({refs[1]} in {refs[0]})"

    def op_between(self, refs, originals=None):
        return f"({refs[0]} between {refs[1]} and {refs[2]})"

    def op_contains(self, refs, originals=None):
        return f"({refs[0]} contains {refs[1]})"

    def op_cast_number(self, refs, originals=None):
        return f"ToDecimal({refs[0]})"

    def op_cast_integer(self, refs, originals=None):
        return f"ToInteger({refs[0]})"

    def op_coalesce(self, refs, originals=None):
        return f"Coalesce({', '.join(refs)})"

    def op_if(self, refs, originals=None):
        return f"if {refs[0]} then {refs[1]} else {refs[2]}"

    def op_ifs(self, refs, originals=None):
        """Decision table first / unique hit: nested if (oo 20261123-decision-tables)."""
        branches = [r for r in refs if isinstance(r, list)]
        default = next((r for r in refs if not isinstance(r, list)), "null")
        expr = default
        for cond, value in reversed(branches):
            expr = f"if {cond} then {value} else {expr}"
        return expr

    def op_list_if(self, refs, originals=None):
        items = [
            f"if {r[0]} then {r[1]} else null" if isinstance(r, list) else str(r) for r in refs
        ]
        return "{" + ", ".join(items) + "}"

    def op_floor(self, refs, originals=None):
        return f"Floor({refs[0]})"

    def op_count(self, refs, originals=None):
        return f"Count({{{', '.join(refs)}}})"

    def op_concatenate(self, refs, originals=None):
        return " + ".join(refs)

    def op_parenthesis(self, refs, originals=None):
        return f"({refs[0]})"


def fhir_link_id(value) -> str:
    """linkId an authored reference or scv points at: the item ``get_export_name`` names.

    The base keeps the ``clean_name`` spelling references always had; the instance and
    repeat suffixes (``_Ii_<n>``, ``_Rr_<n>``) are kept, so ``COALESCE(x::2, x)`` reads
    two items rather than ``x`` twice (migration/04, 19).
    """
    from tricc_og.builders.tricc_to_xls_form import _suffix_export_name
    from tricc_og.visitors.tricc_project import get_instance_from_scv, get_repeat_from_scv

    text = str(value)
    base = text.split("::")[0].split("#")[0]
    return _suffix_export_name(
        clean_name(base), get_instance_from_scv(text), get_repeat_from_scv(text)
    )


class FhirpathSerializer(_BaseSerializer):
    """FHIRPath matching tricc_oo ``convert_expression_to_fhirpath`` for references."""

    def operand(self, r):
        if isinstance(r, TriccOperation):
            return self.expression(r)
        if isinstance(r, TriccReference):
            link = "." if r.value == "$this" else fhir_link_id(r.value)
            return f"%resource.repeat(item).where(linkId='{link}').answer"
        if isinstance(r, TriccStatic):
            value = r.value
            if isinstance(value, bool):
                return "true" if value else "false"
            if isinstance(value, (int, float, Decimal)):
                return format_fhirpath_decimal(value)
            if isinstance(value, str):
                return f"'{value}'"
            return str(value)
        if isinstance(r, bool):
            return "true" if r else "false"
        if isinstance(r, str):
            return f"'{r}'"
        if isinstance(r, (int, float, Decimal)):
            return format_fhirpath_decimal(r)
        raise NotImplementedError(f"FHIRPath operand {type(r)} not supported")

    def _is_ref(self, original):
        return isinstance(original, TriccReference)

    def _wrap_value(self, expr, original):
        if self._is_ref(original):
            return f"{expr}.where($this.exists()).value"
        return expr

    def _numeric(self, expr, original):
        if self._is_ref(original):
            return f"({self._wrap_value(expr, original)}).toDecimal()"
        if _NUMERIC_LITERAL.fullmatch(str(expr).strip()):
            try:
                return format_fhirpath_decimal(expr)
            except ValueError:
                return expr
        return expr

    def _scalar(self, expr, original):
        if self._is_ref(original):
            return self._wrap_value(expr, original)
        if _NUMERIC_LITERAL.fullmatch(str(expr).strip()):
            try:
                return format_fhirpath_decimal(expr)
            except ValueError:
                return expr
        return expr

    def op_equal(self, refs, originals=None):
        originals = originals or []
        left = self._wrap_value(refs[0], originals[0] if originals else None)
        right = yes_no_literal(
            self._scalar(refs[1], originals[1] if len(originals) > 1 else None), originals, 1
        )
        return f"{left} = {right}"

    def op_not_equal(self, refs, originals=None):
        originals = originals or []
        left = self._wrap_value(refs[0], originals[0] if originals else None)
        right = yes_no_literal(
            self._scalar(refs[1], originals[1] if len(originals) > 1 else None), originals, 1
        )
        return f"{left} != {right}"

    def op_and(self, refs, originals=None):
        return " and ".join(refs)

    def op_or(self, refs, originals=None):
        return " or ".join(refs)

    def op_not(self, refs, originals=None):
        return f"({refs[0]}).not()"

    def op_plus(self, refs, originals=None):
        originals = originals or []
        parts = [self._numeric(e, originals[i] if i < len(originals) else None) for i, e in enumerate(refs)]
        return " + ".join(parts)

    def op_minus(self, refs, originals=None):
        originals = originals or []
        parts = [self._numeric(e, originals[i] if i < len(originals) else None) for i, e in enumerate(refs)]
        if len(parts) > 1:
            return " - ".join(parts)
        return f"-{parts[0]}" if parts else ""

    def _numbers(self, refs, originals):
        originals = originals or []
        return [self._numeric(e, originals[i] if i < len(originals) else None)
                for i, e in enumerate(refs)]

    # arithmetic: a missing answer gives an empty result, not an error (FHIRPath
    # propagates empty through + - * / and mod)
    def op_multiplied(self, refs, originals=None):
        return "(" + " * ".join(self._numbers(refs, originals)) + ")"

    def op_divided(self, refs, originals=None):
        a, b = self._numbers(refs, originals)[:2]
        return f"({a} / {b})"

    def op_modulo(self, refs, originals=None):
        a, b = self._numbers(refs, originals)[:2]
        return f"({a} mod {b})"

    def op_round(self, refs, originals=None):
        return f"({self._numbers(refs, originals)[0]}).round()"

    def op_abs(self, refs, originals=None):
        return f"({self._numbers(refs, originals)[0]}).abs()"

    def op_more(self, refs, originals=None):
        return self._cmp(">", refs, originals)

    def op_less(self, refs, originals=None):
        return self._cmp("<", refs, originals)

    def op_more_or_equal(self, refs, originals=None):
        return self._cmp(">=", refs, originals)

    def op_less_or_equal(self, refs, originals=None):
        return self._cmp("<=", refs, originals)

    def _cmp(self, operator, refs, originals):
        originals = originals or []
        left = self._numeric(refs[0], originals[0] if originals else None)
        right = self._numeric(refs[1], originals[1] if len(originals) > 1 else None)
        return f"{left} {operator} {right}"

    def op_istrue(self, refs, originals=None):
        originals = originals or []
        left = self._wrap_value(refs[0], originals[0] if originals else None)
        return f"({left} = true)"

    def op_isnottrue(self, refs, originals=None):
        originals = originals or []
        left = self._wrap_value(refs[0], originals[0] if originals else None)
        return f"({left} != true)"

    def op_isfalse(self, refs, originals=None):
        originals = originals or []
        left = self._wrap_value(refs[0], originals[0] if originals else None)
        return f"({left} = false)"

    def op_isnotfalse(self, refs, originals=None):
        originals = originals or []
        left = self._wrap_value(refs[0], originals[0] if originals else None)
        return f"({left} != false)"

    def op_isnull(self, refs, originals=None):
        return f"{refs[0]}.empty()"

    def op_isnotnull(self, refs, originals=None):
        return f"{refs[0]}.exists()"

    def op_exists(self, refs, originals=None):
        return f"{refs[0]}.exists()"

    def op_notexists(self, refs, originals=None):
        return f"{refs[0]}.empty()"

    def op_selected(self, refs, originals=None):
        return f"{refs[0]}.where($this.value.code = {refs[1]}).exists()"

    def op_contains(self, refs, originals=None):
        return f"{refs[0]}.where($this.value.code = {refs[1]}).exists()"

    def op_between(self, refs, originals=None):
        originals = originals or []
        value = self._numeric(refs[0], originals[0] if originals else None)
        low = self._numeric(refs[1], originals[1] if len(originals) > 1 else None)
        high = self._numeric(refs[2], originals[2] if len(originals) > 2 else None)
        return f"({value} >= {low} and {value} <= {high})"

    def op_cast_number(self, refs, originals=None):
        return f"{refs[0]}.toDecimal()"

    def op_cast_integer(self, refs, originals=None):
        return f"{refs[0]}.toInteger()"

    def op_coalesce(self, refs, originals=None):
        originals = originals or []
        wrapped = [self._scalar(e, originals[i] if i < len(originals) else None) for i, e in enumerate(refs)]
        return f"({ '|'.join(wrapped) }).where($this.exists()).first()"

    def op_if(self, refs, originals=None):
        return f"iif({refs[0]}, {refs[1]}, {refs[2]})"

    def op_get_repeated_value(self, refs, originals=None):
        """``GetRepeatedValue(concept, slot)``: the item of that repeat, as in XLSForm.

        A repeated capture is the item ``<concept>_Rr_<slot>``; slot 1 is the base item.
        """
        originals = list(originals or [])
        if len(originals) < 2:
            return "{}"
        concept = str(getattr(originals[0], "value", originals[0]))
        slot = getattr(originals[1], "value", originals[1])
        try:
            slot = int(str(slot).strip().strip("'\""))
        except (TypeError, ValueError):
            return "{}"
        link = fhir_link_id(concept.split("::")[0].split("#")[0])
        if slot not in (0, 1):
            link = f"{link}_Rr_{slot}"
        return f"%resource.repeat(item).where(linkId='{link}').answer.value"

    def op_native(self, refs, originals=None):
        name = str(refs[0]).strip("'") if refs else ""
        if name == "GetContentVersion":
            # the content release is the Questionnaire version
            return "%questionnaire.version"
        raise NotImplementedError(f"FHIRPath function {name!r} is not supported")

    def op_null(self, refs, originals=None):
        return "{}"

    def op_length(self, refs, originals=None):
        originals = originals or []
        return f"({self._scalar(refs[0], originals[0] if originals else None)}).length()"

    def op_case(self, refs, originals=None):
        """Searched CASE (``[test, result]`` pairs, then an else) or a value CASE."""
        if refs and isinstance(refs[0], list):
            return self.op_ifs(refs, originals)
        if not refs:
            return "{}"
        value, rest = refs[0], refs[1:]
        default = rest[-1] if len(rest) % 2 else "{}"
        pairs = [rest[i:i + 2] for i in range(0, len(rest) - len(rest) % 2, 2)]
        expr = default
        for when, result in reversed(pairs):
            expr = f"iif({value} = {when}, {result}, {expr})"
        return expr

    def op_ifs(self, refs, originals=None):
        branches = [r for r in refs if isinstance(r, list)]
        default = next((r for r in refs if not isinstance(r, list)), "{}")
        expr = default
        for cond, value in reversed(branches):
            expr = f"iif({cond}, {value}, {expr})"
        return expr

    def op_list_if(self, refs, originals=None):
        items = [f"iif({r[0]}, {r[1]}, {{}})" if isinstance(r, list) else str(r) for r in refs]
        return "(" + " | ".join(items) + ")" if items else "{}"

    def op_floor(self, refs, originals=None):
        return f"({refs[0]}).select($this.floor())"

    def op_count(self, refs, originals=None):
        if len(refs) > 1:
            return f"{{{', '.join(refs)}}}.count()"
        return f"{refs[0]}.count()"

    def op_concatenate(self, refs, originals=None):
        originals = originals or []
        parts = [self._wrap_value(e, originals[i] if i < len(originals) else None) for i, e in enumerate(refs)]
        return " & ".join(parts)

    def op_parenthesis(self, refs, originals=None):
        return f"({refs[0]})"
