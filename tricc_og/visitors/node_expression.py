"""Node relevance / calculation expressions.

Same functions as ``tricc_oo.visitors.tricc.get_node_expression`` /
``get_prev_node_expression``, wired to NetworkX ``in_edges`` and edge
``condition`` instead of ``prev_nodes``.
"""

from __future__ import annotations

import logging

from tricc_og.models.base import (
    TriccActivity,
    TriccBaseModel,
    TriccIntervention,
    TriccReference,
    TriccSegment,
    TriccSequence,
    TriccStatic,
)
from tricc_og.models.operation import (
    TriccOperation,
    TriccOperator,
    and_join,
    not_clean,
    or_join,
)
from tricc_og.models.tricc import TriccNodeType
from tricc_og.visitors.tricc_project import get_archetype

logger = logging.getLogger("default")

ONE_QUESTION_AT_A_TIME = False

CALCULATE_CODES = {
    str(TriccNodeType.calculate),
    str(TriccNodeType.count),
    str(TriccNodeType.add),
    str(TriccNodeType.output),
    "logic",
    str(TriccNodeType.bridge),
    str(TriccNodeType.operation),
}

DISPLAY_CALCULATE_CODES = {
    str(TriccNodeType.calculate),
    str(TriccNodeType.count),
    str(TriccNodeType.add),
    str(TriccNodeType.output),
    "logic",
    str(TriccNodeType.bridge),
}

SELECT_CODES = {
    str(TriccNodeType.select_one),
    str(TriccNodeType.select_multiple),
    str(TriccNodeType.select_yesno),
    "select_one yesno",
    str(TriccNodeType.not_available),
}

START_CODES = {
    str(TriccNodeType.start),
    str(TriccNodeType.activity_start),
}

END_CODES = {
    str(TriccNodeType.end),
    str(TriccNodeType.activity_end),
}


def _type_code(node):
    if isinstance(node, TriccSequence):
        return str(node.type) if node.type is not None else None
    display = getattr(node, "display_type", None)
    if display is not None and getattr(display, "code", None) is not None:
        return str(display.code)
    arch = get_archetype(node) if node is not None else None
    if arch is not None and getattr(arch, "code", None) is not None:
        return str(arch.code)
    return None


def is_start(node):
    if isinstance(node, (TriccActivity, TriccSegment, TriccIntervention)):
        return True
    return _type_code(node) in START_CODES


def is_rhombus(node):
    return _type_code(node) == str(TriccNodeType.rhombus)


def is_wait(node):
    return _type_code(node) == str(TriccNodeType.wait)


def is_exclusive(node):
    return _type_code(node) in (str(TriccNodeType.exclusive), "not", "exclusive")


def is_not_available(node):
    return _type_code(node) == str(TriccNodeType.not_available)


def is_select_option(node):
    return _type_code(node) == str(TriccNodeType.select_option)


def is_select_yesno(node):
    return _type_code(node) in (str(TriccNodeType.select_yesno), "select_one yesno")


def is_select(node):
    return _type_code(node) in SELECT_CODES


def is_calculate(node):
    return _type_code(node) in CALCULATE_CODES or (
        _type_code(node) in END_CODES and isinstance(node, TriccSequence)
    )


def is_display_calculate(node):
    return _type_code(node) in DISPLAY_CALCULATE_CODES


#: shown to the user: notes and the messages attached to a question
DISPLAY_CODES = {
    str(TriccNodeType.note),
    str(TriccNodeType.hint),
    str(TriccNodeType.help),
    "note",
    "hint-message",
    "help-message",
}

#: answered by the user
INPUT_CODES = SELECT_CODES | {
    str(TriccNodeType.decimal),
    str(TriccNodeType.integer),
    str(TriccNodeType.text),
    str(TriccNodeType.date),
    "quantity",
}

#: containers whose applicability is written as a calculate of its own
CONTAINER_CALCULATE_CODES = {"activity", "activity_end"}


def produces_survey_row(node):
    """Does this node become a row of the survey sheet?

    Only the display kinds do — a display calculate (calculate / count / add /
    output / logic / bridge, plus the applicability calculate of an activity) and
    a display node (note, message, question). Everything else is structure:
    rhombus, goto, start, end, link, edge, page, wait, option. Those are folded
    into the expressions of their neighbours and are *expected* to be absent, so
    the coverage report must not read them as a gap.
    """
    if is_display_calculate(node):
        return True
    code = _type_code(node)
    return code in DISPLAY_CODES or code in INPUT_CODES or code in CONTAINER_CALCULATE_CODES


def is_activity_end(node):
    return _type_code(node) in END_CODES


def is_container_or_start(node):
    return is_start(node)


def _activity_id(node):
    context = getattr(node, "context", None)
    if context is not None and hasattr(context, "scv"):
        return context.scv()
    return None


def _node_scv(node):
    if node is None:
        return None
    if hasattr(node, "scv"):
        return node.scv()
    return str(node)


def _graph_node(G, scv):
    if G is None or scv is None or scv not in G:
        return None
    return G.nodes[scv].get("data")


def iter_predecessors(G, node):
    """Yield ``(pred_node, edge_data)`` for NetworkX in-edges (oo ``prev_nodes``)."""
    if G is None or node is None:
        return
    scv = _node_scv(node)
    if scv is None or scv not in G:
        return
    for u, _v, _k, data in G.in_edges(scv, keys=True, data=True):
        pred = _graph_node(G, u)
        if pred is None:
            continue
        yield pred, data or {}


def add_sub_expression(array, sub):
    if isinstance(sub, (TriccOperation, TriccStatic)):
        not_sub = negate_term(sub)
        if not_sub in array:
            array.remove(not_sub)
            array.append(TriccStatic(True))
        else:
            array.append(sub)


def negate_term(expression):
    return not_clean(expression)


def get_required_node_expression(node):
    return TriccOperation(operator=TriccOperator.EXISTS, reference=[node])


def get_selected_option_expression(option_node, negate):
    select = getattr(option_node, "select", None)
    if select is None:
        select = option_node
    selected = TriccOperation(TriccOperator.SELECTED, [select, option_node])
    if negate:
        return TriccOperation(TriccOperator.NOT, [selected])
    return selected


def get_not_available_expression(node, negate=False):
    selected = TriccOperation(TriccOperator.SELECTED, [node, TriccStatic(1)])
    if negate:
        return TriccOperation(TriccOperator.NOT, [selected])
    return selected


def _cache_key(node, get_overall_exp, is_prev, negate):
    return (_node_scv(node), bool(get_overall_exp), bool(is_prev), bool(negate))


def get_node_expressions(G, node, processed_nodes, **kwargs):
    get_overall_exp = is_display_calculate(node) and not (
        _type_code(node) == str(TriccNodeType.bridge)
    )
    return get_node_expression(
        G,
        node,
        processed_nodes=processed_nodes,
        get_overall_exp=get_overall_exp,
        **kwargs,
    )


def get_node_expression(
    G,
    in_node,
    processed_nodes,
    get_overall_exp=False,
    is_prev=False,
    negate=False,
    process=None,
    **kwargs,
):
    expression = None
    negate_expression = None
    node = in_node
    cache = kwargs.setdefault("_expr_cache", {})
    key = _cache_key(node, get_overall_exp, is_prev, negate)
    if key in cache:
        return cache[key]
    cache[key] = None

    if is_start(node):
        if is_prev and get_overall_exp and isinstance(node, (TriccActivity, TriccSegment)):
            expression = get_applicability_expression(node, processed_nodes, process, None)
        elif is_prev and get_overall_exp:
            activity = kwargs.get("export_root") or getattr(node, "context", None)
            if activity is not None:
                expression = get_node_expression(
                    G,
                    activity,
                    processed_nodes=processed_nodes,
                    get_overall_exp=True,
                    is_prev=is_prev,
                    negate=negate,
                    process=process,
                    **kwargs,
                )
                expression = get_applicability_expression(
                    activity, processed_nodes, process, expression
                )
        else:
            cache[key] = TriccStatic(True)
            return cache[key]

    elif is_wait(node):
        if is_prev:
            path = _rhombus_path(G, node)
            if path is not None:
                cache[key] = get_node_expression(
                    G,
                    path,
                    processed_nodes=processed_nodes,
                    get_overall_exp=get_overall_exp,
                    is_prev=True,
                    process=process,
                    **kwargs,
                )
                return cache[key]
            cache[key] = None
            return None
        cache[key] = None
        return None

    elif is_rhombus(node):
        expression = get_rhombus_terms(G, node, processed_nodes, process=process, **kwargs)
        negate_expression = not_clean(expression) if expression is not None else None
        path = _rhombus_path(G, node)
        prev_exp = None
        if path is not None:
            prev_exp = get_node_expression(
                G,
                path,
                processed_nodes=processed_nodes,
                get_overall_exp=get_overall_exp,
                is_prev=True,
                process=process,
                **kwargs,
            )
        else:
            # a rhombus reached from several places is one reused node: its context
            # is the OR of its entries (migration/19), not a single authored path
            entries = [
                get_node_expression(
                    G, pred, processed_nodes=processed_nodes, get_overall_exp=get_overall_exp,
                    is_prev=True, process=process, **kwargs,
                )
                for pred, _data in iter_predecessors(G, node)
            ]
            if len(entries) > 1 and all(e is not None for e in entries):
                if any(isinstance(e, TriccStatic) and e.value is True for e in entries):
                    prev_exp = None
                else:
                    prev_exp = or_join(entries)
        if prev_exp is not None and isinstance(prev_exp, TriccOperation):
            prev_exp = prev_exp.copy(keep_node=True)
        if prev_exp and expression:
            expression = and_join([prev_exp, expression])
            negate_expression = and_join([prev_exp, negate_expression])
        elif prev_exp:
            logger.error(f"useless rhombus {node.get_name()}")
            expression = prev_exp
            negate_expression = prev_exp

    elif is_prev and is_display_calculate(node):
        expression = TriccOperation(TriccOperator.ISTRUE, [node])
        prev_exp_overall = get_node_expression(
            G,
            node,
            processed_nodes=processed_nodes,
            get_overall_exp=False,
            is_prev=False,
            process=process,
            negate=negate,
            **kwargs,
        )
        if prev_exp_overall in (TriccStatic(True), TriccStatic(False)):
            expression = prev_exp_overall

    elif hasattr(node, "expression") and isinstance(node.expression, TriccOperation) and not is_prev:
        expression = node.expression

    elif is_prev and is_select_option(node):
        if negate:
            negate_expression = get_selected_option_expression(node, negate)
        else:
            expression = get_selected_option_expression(node, negate)

    elif is_prev and is_not_available(node):
        expression = get_not_available_expression(node, negate=False)
        if negate:
            negate_expression = get_not_available_expression(node, negate=True)

    elif is_calculate(node) or is_exclusive(node):
        if negate:
            negate_expression = get_calculation_terms(
                G,
                node,
                processed_nodes=processed_nodes,
                get_overall_exp=get_overall_exp,
                negate=True,
                process=process,
                **kwargs,
            )
        else:
            expression = get_calculation_terms(
                G,
                node,
                processed_nodes=processed_nodes,
                get_overall_exp=get_overall_exp,
                process=process,
                **kwargs,
            )

    elif (
        (not is_prev or not ONE_QUESTION_AT_A_TIME)
        and hasattr(node, "relevance")
        and isinstance(getattr(node, "relevance", None), (TriccOperation, TriccStatic))
        and getattr(node, "is_sequence_defined", False)
        and not get_overall_exp
    ):
        expression = node.relevance
    elif (
        ONE_QUESTION_AT_A_TIME
        and is_prev
        and not get_overall_exp
        and (getattr(node, "attributes", {}) or {}).get("required")
        and getattr(node, "is_sequence_defined", False)
    ):
        expression = get_required_node_expression(node)

    if expression is None and negate_expression is None:
        expression = get_prev_node_expression(
            G,
            node,
            processed_nodes=processed_nodes,
            get_overall_exp=get_overall_exp,
            process=process,
            **kwargs,
        )

    if negate:
        result = negate_expression if negate_expression is not None else (
            negate_term(expression) if expression is not None else None
        )
        if result is None:
            logger.critical("exclusive can not negate None from {}".format(node.get_name()))
        cache[key] = result
        return result
    cache[key] = expression
    return expression


def get_applicability_expression(node, processed_nodes, process, expression=None):
    applicability = getattr(node, "applicability", None)
    if isinstance(applicability, (TriccStatic, TriccOperation, TriccReference)):
        if expression:
            expression = and_join([applicability, expression])
        else:
            expression = applicability
    return expression


def _rhombus_path(G, node):
    path = getattr(node, "path", None) or (getattr(node, "attributes", {}) or {}).get("path")
    if path is not None:
        if isinstance(path, str):
            return _graph_node(G, path) or path
        return path
    preds = [pred for pred, _data in iter_predecessors(G, node)]
    if len(preds) == 1:
        return preds[0]
    return None


def get_prev_node_expression(
    G,
    node,
    processed_nodes,
    get_overall_exp=False,
    excluded_name=None,
    process=None,
    **kwargs,
):
    if node is None:
        return None
    if hasattr(node, "expression_inputs") and len(node.expression_inputs) > 0:
        expression_inputs = list(node.expression_inputs)
    else:
        extra = (getattr(node, "attributes", {}) or {}).get("expression_inputs") or []
        expression_inputs = list(extra)

    node_act = _activity_id(node)
    prev_activities = {node_act: []}
    predecessors = list(iter_predecessors(G, node))
    for pred, data in predecessors:
        if is_container_or_start(pred) and not data.get("condition"):
            continue
        act_id = _activity_id(pred) or node_act
        if act_id not in prev_activities:
            prev_activities[act_id] = []
        if isinstance(pred, TriccActivity) and not isinstance(pred, (TriccSegment, TriccIntervention)):
            for a_prev, a_data in iter_predecessors(G, pred):
                if _activity_id(a_prev) == node_act:
                    prev_activities[node_act].append((a_prev, a_data))
        prev_activities[act_id].append((pred, data))

    for act_id, preds in prev_activities.items():
        act_expression_inputs = []
        none_sequence_defined_prev_node = len(predecessors) == 0
        last_pred = None
        for pred, data in preds:
            last_pred = pred
            none_sequence_defined_prev_node = (
                none_sequence_defined_prev_node
                and not getattr(pred, "is_sequence_defined", False)
            )
            if excluded_name is not None and (
                pred == excluded_name
                or (
                    isinstance(excluded_name, str)
                    and hasattr(pred, "code")
                    and pred.code == excluded_name
                )
            ):
                if not (
                    isinstance(excluded_name, str)
                    and hasattr(pred, "code")
                    and pred.code != excluded_name
                ):
                    continue
            cond = data.get("condition")
            if cond:
                path_exp = get_prev_node_expression(
                    G,
                    pred,
                    processed_nodes=processed_nodes,
                    get_overall_exp=get_overall_exp,
                    process=process,
                    **kwargs,
                )
                if path_exp and path_exp != TriccStatic(True):
                    sub = and_join([path_exp, cond])
                else:
                    sub = cond
            else:
                sub = get_node_expression(
                    G,
                    pred,
                    processed_nodes=processed_nodes,
                    get_overall_exp=get_overall_exp,
                    is_prev=True,
                    process=process,
                    **kwargs,
                ) or TriccStatic(True)
            if node_act != act_id or get_overall_exp:
                add_sub_expression(act_expression_inputs, sub)
            else:
                add_sub_expression(expression_inputs, sub)
        if act_expression_inputs:
            act_sub = or_join(act_expression_inputs)
            pred_activity = getattr(last_pred, "context", None) if last_pred is not None else None
            if (
                pred_activity is not None
                and getattr(pred_activity, "relevance", None)
                and pred_activity.relevance != TriccStatic(True)
            ):
                act_relevance = TriccOperation(TriccOperator.ISTRUE, [pred_activity])
            else:
                act_relevance = TriccStatic(True)
            if act_sub == TriccStatic(True):
                act_sub = act_relevance
            elif act_relevance != TriccStatic(True) and none_sequence_defined_prev_node:
                act_sub = and_join(
                    [
                        TriccOperation(TriccOperator.ISTRUE, [pred_activity]),
                        act_sub,
                    ]
                )
            add_sub_expression(expression_inputs, act_sub)

    if expression_inputs:
        return or_join(expression_inputs)
    return TriccStatic(True)


def get_activity_end_terms(G, node, processed_nodes, process=None, **kwargs):
    end_nodes = node.get_end_nodes() if hasattr(node, "get_end_nodes") else []
    expression_inputs = []
    for end_node in end_nodes:
        add_sub_expression(
            expression_inputs,
            get_node_expression(
                G,
                end_node,
                processed_nodes=processed_nodes,
                get_overall_exp=False,
                is_prev=True,
                process=process,
                **kwargs,
            ),
        )
    return or_join(expression_inputs)


def _cast_number(term):
    if isinstance(term, TriccOperation) and term.operator in (
        TriccOperator.CAST_NUMBER,
        TriccOperator.CAST_INTEGER,
    ):
        return term
    return TriccOperation(TriccOperator.CAST_NUMBER, [term])


def get_none_option(node):
    attributes = getattr(node, "attributes", {}) or {}
    vs = attributes.get("value_set")
    if isinstance(vs, dict):
        compose = vs.get("compose", {})
        includes = compose.get("include", []) if isinstance(compose, dict) else []
        for include_item in includes:
            if not isinstance(include_item, dict):
                continue
            for concept in include_item.get("concept", []) or []:
                if not isinstance(concept, dict):
                    continue
                code = concept.get("code", "")
                if code == "opt_none" or concept.get("is_none"):
                    return code
    return None


def get_count_terms(G, node, processed_nodes, get_overall_exp, negate=False, process=None, **kwargs):
    terms = []
    for pred, _data in iter_predecessors(G, node):
        term = get_count_terms_details(
            G, pred, processed_nodes, get_overall_exp, negate, process, **kwargs
        )
        if term:
            terms.append(term)
    if len(terms) == 1:
        return _cast_number(terms[0])
    if len(terms) > 0:
        return TriccOperation(TriccOperator.PLUS, [_cast_number(term) for term in terms])
    return None


def get_count_terms_details(
    G, prev_node, processed_nodes, get_overall_exp, negate=False, process=None, **kwargs
):
    if is_select_yesno(prev_node):
        return TriccOperation(TriccOperator.ISTRUE, [prev_node])
    if is_select(prev_node) and not is_not_available(prev_node):
        if negate:
            return None
        opt_none = get_none_option(prev_node)
        if opt_none:
            operation_none = TriccOperation(
                TriccOperator.SELECTED, [prev_node, TriccStatic(opt_none)]
            )
        else:
            operation_none = TriccOperation(
                TriccOperator.SELECTED, [prev_node, TriccStatic("opt_none")]
            )
        return TriccOperation(
            TriccOperator.MINUS,
            [
                TriccOperation(TriccOperator.COUNT, [prev_node]),
                TriccOperation(TriccOperator.CAST_NUMBER, [operation_none]),
            ],
        )
    if is_not_available(prev_node):
        return get_not_available_expression(prev_node)
    if is_select_option(prev_node):
        return get_selected_option_expression(prev_node, negate)
    if negate:
        return TriccOperation(
            TriccOperator.CAST_NUMBER,
            [
                TriccOperation(
                    TriccOperator.NATIVE,
                    [
                        TriccOperation(
                            TriccOperator.CAST_NUMBER,
                            [
                                get_node_expression(
                                    G,
                                    prev_node,
                                    processed_nodes=processed_nodes,
                                    get_overall_exp=get_overall_exp,
                                    is_prev=True,
                                    process=process,
                                    **kwargs,
                                )
                            ],
                        ),
                        TriccStatic("0"),
                    ],
                )
            ],
        )
    return TriccOperation(
        TriccOperator.CAST_NUMBER,
        [
            get_node_expression(
                G,
                prev_node,
                processed_nodes=processed_nodes,
                get_overall_exp=get_overall_exp,
                is_prev=True,
                process=process,
                **kwargs,
            )
        ],
    )


def get_add_terms(G, node, processed_nodes, get_overall_exp=False, negate=False, process=None, **kwargs):
    if negate:
        logger.warning("negate not supported for Add node {}".format(node.get_name()))
    terms = []
    for pred, _data in iter_predecessors(G, node):
        code = _type_code(pred)
        if code in (str(TriccNodeType.decimal), str(TriccNodeType.integer), str(TriccNodeType.count)):
            terms.append(TriccOperation(TriccOperator.COALESCE, [pred, TriccStatic(0)]))
        else:
            terms.append(
                TriccOperation(
                    TriccOperator.CAST_NUMBER,
                    [
                        get_node_expression(
                            G,
                            pred,
                            processed_nodes=processed_nodes,
                            get_overall_exp=get_overall_exp,
                            is_prev=True,
                            process=process,
                            **kwargs,
                        )
                    ],
                )
            )
    if not terms:
        return None
    operation = terms[0]
    for term in terms[1:]:
        operation = TriccOperation(TriccOperator.PLUS, [operation, term])
    return operation


def get_rhombus_terms(G, node, processed_nodes, get_overall_exp=False, negate=False, process=None, **kwargs):
    expression = getattr(node, "expression", None)
    if isinstance(expression, (TriccOperation, TriccReference, TriccStatic)):
        return expression
    if isinstance(expression, str) and expression != "":
        return expression
    reference = getattr(node, "reference", None)
    if reference is None:
        logger.warning("missing expression for rhombus {}".format(node.get_name()))
        return None
    if isinstance(reference, set):
        reference = list(reference)
    if not isinstance(reference, list):
        reference = [reference]
    if len(reference) == 1:
        ref = reference[0]
        if isinstance(ref, TriccActivity):
            return get_activity_end_terms(G, ref, processed_nodes, process=process, **kwargs)
        if is_display_calculate(ref):
            return get_node_expression(
                G,
                ref,
                processed_nodes=processed_nodes,
                get_overall_exp=True,
                is_prev=True,
                process=process,
                **kwargs,
            )
        if isinstance(ref, (TriccBaseModel, TriccReference, TriccStatic, TriccOperation)):
            return ref
    logger.warning("missing expression for rhombus {}".format(node.get_name()))
    return None


def get_calculation_terms(
    G, node, processed_nodes, get_overall_exp=False, negate=False, process=None, **kwargs
):
    expression = None
    code = _type_code(node)
    if code == str(TriccNodeType.add):
        return get_add_terms(
            G, node, processed_nodes, get_overall_exp, negate, process=process, **kwargs
        )
    if code == str(TriccNodeType.count):
        return get_count_terms(
            G, node, processed_nodes, get_overall_exp, negate, process=process, **kwargs
        )
    if is_rhombus(node):
        return get_rhombus_terms(
            G,
            node,
            processed_nodes=processed_nodes,
            get_overall_exp=get_overall_exp,
            negate=negate,
            process=process,
            **kwargs,
        )
    if is_wait(node):
        return None
    if is_start(node) and get_overall_exp:
        activity = kwargs.get("export_root") or node
        return get_prev_node_expression(
            G,
            activity,
            processed_nodes=processed_nodes,
            get_overall_exp=get_overall_exp,
            process=process,
            **kwargs,
        )
    if is_start(node) or is_activity_end(node):
        return None
    if is_exclusive(node):
        preds = [pred for pred, _data in iter_predecessors(G, node)]
        if len(preds) == 1:
            node_to_negate = preds[0]
            if is_exclusive(node_to_negate):
                logger.critical("2 exclusives cannot be on a row")
                return None
            return get_node_expression(
                G,
                node_to_negate,
                processed_nodes=processed_nodes,
                get_overall_exp=get_overall_exp,
                is_prev=True,
                negate=True,
                process=process,
                **kwargs,
            )
        logger.critical("exclusive node {} has no or too many parents".format(node.get_name()))
        return None

    if isinstance(getattr(node, "expression", None), (TriccOperation, TriccStatic)):
        expression = node.expression
    if expression is None:
        expression = get_prev_node_expression(
            G,
            node,
            processed_nodes=processed_nodes,
            get_overall_exp=get_overall_exp,
            process=process,
            **kwargs,
        )
    if negate:
        return negate_term(expression)
    return expression
