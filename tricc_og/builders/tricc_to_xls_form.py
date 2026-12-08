import logging
import re
from typing import Dict, Set

import pandas as pd

from tricc_og.builders.utils import clean_name, remove_html
from tricc_og.models.lang import SingletonLangClass
from tricc_og.visitors.tricc_project import (
    _strip_scv_suffix,
    is_ready_to_process,
    get_concept_from_project,
    get_system_from_scv,
    get_code_from_scv,
    get_instance_from_scv,
    get_repeat_from_scv,
    reference_to_scv,
    get_archetype
)

from tricc_og.models.base import (
    TriccActivity,
    TriccStatic,
    TriccReference,
    TriccBaseModel,
    TriccRefMixin,
    TriccSequence,
    TriccSegment,
    TriccIntervention,
)
from tricc_og.models.operation import TriccOperation, TriccOperator, and_join as op_and_join
from tricc_og.visitors.node_expression import (
    get_applicability_expression,
    get_node_expression,
    is_select_yesno,
)
from tricc_og.models.tricc import TriccNodeType


from tricc_og.models.paterns import TriccPaterns
from tricc_og.strategies.export.base_export_strategy import BaseExportStrategy
logger = logging.getLogger("default")

langs = SingletonLangClass()

TRICC_SELECT_MULTIPLE_CALC_EXPRESSION = (
    "count-selected(${{{0}}}) - number(selected(${{{0}}},'opt_none'))"
)
TRICC_SELECT_MULTIPLE_CALC_NONE_EXPRESSION = "selected(${{{0}}},'opt_none')"
TRICC_CALC_EXPRESSION = "${{{0}}}>0"
TRICC_CALC_NOT_EXPRESSION = "${{{0}}}=0"
TRICC_EMPTY_EXPRESSION = "coalesce(${{{0}}},'') != ''"
TRICC_SELECTED_EXPRESSION = 'selected(${{{0}}}, "{1}")'
TRICC_SELECTED_NEGATE_EXPRESSION = (
    'count-selected(${{{0}}})>0 and not(selected(${{{0}}}, "{1}"))'
)
TRICC_REF_EXPRESSION = "${{{0}}}"
# XLSForm rejects a calculate with an empty calculation. A node that only marks
# "the flow reached me" stores 1 and carries its path in ``relevance`` instead.
TRICC_REACHED_CALCULATION = "1"
TRICC_NEGATE = "not({})"
TRICC_NUMBER = "number({})"
TRICC_AND_EXPRESSION = "{0} and {1}"
VERSION_SEPARATOR = "_Vv_"
#: same collection asked once, value inherited
INSTANCE_SEPARATOR = "_Ii_"
#: deliberate re-ask, no inheritance from the previous repeat
REPEAT_SEPARATOR = "_Rr_"
NODE_ID = '7636'

GROUP_SUFFIX = "_grp"


def group_export_name(cur_group, groups):
    """Name of the ``begin group`` row for a container.

    The container also gets a calculate under its plain name (its applicability),
    so the group is suffixed: two survey rows may not share a name.
    """
    name = get_export_name(cur_group) + GROUP_SUFFIX
    key = cur_group.scv() if hasattr(cur_group, "scv") else get_export_name(cur_group)
    if groups.get(key):
        name = name + INSTANCE_SEPARATOR + str(groups[key])
    return name


def get_group_relevance(strategy, cur_group):
    """Relevance of a container group: its own expression, else its applicability.

    Falling back on ``${container}>=1`` keeps the group hidden whenever the
    activity was not reached, instead of showing an empty page.
    """
    expression = getattr(cur_group, "expression", None)
    if expression:
        serialized = strategy.get_tricc_operation_expression(expression)
        if serialized:
            return serialized
    if not hasattr(cur_group, "scv"):
        return None
    return strategy.get_tricc_operation_expression(
        TriccOperation(TriccOperator.ISTRUE, [cur_group])
    )


def start_group(
    strategy, cur_group, groups, df_survey, df_calculate, relevance=False, **kargs
):
    key = cur_group.scv() if hasattr(cur_group, "scv") else get_export_name(cur_group)
    if key in groups:
        groups[key] += 1
    else:
        groups[key] = 0
    name = group_export_name(cur_group, groups)
    relevance = get_group_relevance(strategy, cur_group)
    attrs = getattr(cur_group, "attributes", None) or {}
    # asGroup: false — the activity is not a section of its own: the group stays, as
    # the carrier of the activity relevance, but without a label or a page.
    # page: false — a section, not a page of its own (oo 20261120-questionnaire-pages).
    inline = attrs.get("as_group") is False
    on_page = not inline and attrs.get("page") is not False

    ## group
    values = []
    for column in SURVEY_MAP:
        if column == "type":
            values.append("begin group")
        elif column == "name":
            values.append(name)
        elif column == "appearance":
            values.append("field-list" if on_page else "")
        elif column == "relevance":
            values.append(relevance)
        elif inline and column.startswith("label"):
            values.append("")
        else:
            values.append(get_xfrom_trad(cur_group, column, SURVEY_MAP))
    df_survey.loc[len(df_survey)] = values


def end_group(cur_group, groups, df_survey, **kargs):

    values = []
    for column in SURVEY_MAP:
        if column == "type":
            values.append("end group")
        elif column == "relevance":
            values.append("")
        elif column in ("name"):
            values.append(group_export_name(cur_group, groups))
        else:
            values.append(get_xfrom_trad(cur_group, column, SURVEY_MAP))
    df_survey.loc[len(df_survey)] = values

    # waltk thought the node,
    # if node has group, open the group (and parent group)
    # check process the next_node with the same group first, then process the other

    # if node has another group (not current) close the group
    # if node is an activity close  the group

    # during tricc object building/ or par of the stategy
    # static calculte node with same name:
    # follow same approach as the dynamic
    # if reference not in used_saves
    #   , then create calculate node reference_1 # and save is used_saves 'reference' : 1
    # else create calculate node reference_(used_saves['reference']+1) # and update used_saves['reference'] += 1
    # once done, walkthrough again and remame  reference_(used_saves['reference']) to reference and create the other save


ODK_TRICC_TYPE_MAP = {
    'activity': "calculate",
    'process_start': "calculate",
    'link_throw': "",  # should not be implemenbed
    'link_catch': "",
    'logic': "calculate",
    'exclusive': "calculate",
    'inclusive': "calculate",
    'wait': "calculate",
    'output': "calculate",
    'escalated_end': "escalated_end",
    'activity_end': "activity_end",
    'calculate': "calculate",
    'count': "count",
    'add': "add",
    'operation': "",
    'note': "note",
    'container_hint_media': "",
    'hint': "hint",
    'help': "help",
    'select_multiple': "select_multiple",
    'select_one': "select_one",
    'select_one yesno': "select_one",
    'decimal': "decimal",
    'integer': "integer",
    'text': "text",
    'date': "date",
    'select_option': "",
    'not_available': "select_one",
    'quantity': "",
    'rhombus': "",
    'goto': "",
    'start': "",
    'activity_start': "calculate",
    'link_in': "",
    'link_out': "",
    'end': "calculate",
    'bridge': "calculate",
    'context': "",
    'help-message': "note",
    'hint-message': "note",
}

GROUP_TRICC_TYPE = [TriccRefMixin(system='tricc_type', code='process_start]').scv()]

SURVEY_MAP = {
    "type": ODK_TRICC_TYPE_MAP,
    "name": "name",
    **langs.get_trads_map("label"),
    **langs.get_trads_map("hint"),
    **langs.get_trads_map("help"),
    "default": "default",
    "appearance": "appearance",
    "constraint": "constraint",
    **langs.get_trads_map("constraint_message"),
    "relevance": "relevance",
    "disabled": "disabled",
    "required": "required",
    **langs.get_trads_map("required_message"),
    "read only": "read only",
    "calculation": "expression",
    "repeat_count": "repeat_count",
    "media::image": "image",
}

OPERATOR_MAP = {
    "EQUAL" : '='
}

CHOICE_MAP = {
    "list_name": "list_name",
    "value": "name",
    **langs.get_trads_map("label"),
    "media::image": "image",
}


def empty_survey_df():
    """Empty survey sheet; object dtype keeps mixed XLSForm cell values on pandas 3."""
    return pd.DataFrame({col: pd.Series(dtype=object) for col in SURVEY_MAP})


def survey_row(**fields):
    """Build a survey row aligned to SURVEY_MAP columns."""
    row = {col: "" for col in SURVEY_MAP}
    for key, value in fields.items():
        if key in row:
            row[key] = "" if value is None else value
        elif key == "label" and "label" not in row:
            for col in row:
                if col == "label" or col.startswith("label::"):
                    row[col] = "" if value is None else value
    return [row[col] for col in SURVEY_MAP]


def empty_choice_df():
    """Empty choices sheet; object dtype keeps mixed XLSForm cell values on pandas 3."""
    return pd.DataFrame({col: pd.Series(dtype=object) for col in CHOICE_MAP})


def choice_row(**fields):
    """Build a choices row aligned to CHOICE_MAP columns."""
    row = {col: "" for col in CHOICE_MAP}
    for key, value in fields.items():
        if key in row:
            row[key] = "" if value is None else value
        elif key == "label":
            for col in row:
                if col == "label" or col.startswith("label::"):
                    row[col] = "" if value is None else value
    return [row[col] for col in CHOICE_MAP]


TRAD_MAP = ["label", "constraint_message", "required_message", "hint", "help"]



def get_xfrom_trad(node, column, maping, clean_html=False):
    arr = column.split("::")
    column = arr[0]
    trad = arr[1] if len(arr) == 2 else None
    value = get_attr_if_exists(node, column, maping)
    if clean_html and isinstance(value, str):
        value = remove_html(value)
    if column in TRAD_MAP and trad:
        value = langs.get_trads(value, trad=trad)

    return value


def get_attr_if_exists(node, column, map_array):
    if column in map_array:
        mapping = map_array[column]
        if isinstance(mapping, dict) and node.tricc_type in map_array[column]:
            tricc_type = map_array[column][node.tricc_type]
            if tricc_type[:6] == "select":
                return tricc_type + " " + node.list_name
            else:
                return tricc_type
        elif hasattr(node, map_array[column]):
            value = getattr(node, map_array[column])
            if column == "name":
                if issubclass(value.__class__, (TriccBaseModel)):
                    return get_export_name(value)
                else:
                    return get_export_name(node)
            elif value is not None:
                return str(value) if not isinstance(value, dict) else value
            else:
                return ""
        elif column == "choice_filter":
            return generate_choice_filter(strategy, node)
        else:
            return ""
    elif hasattr(node, column) and getattr(node, column) is not None:
        value = getattr(node, column)
        return str(value) if not isinstance(value, dict) else value
    else:
        return ""



def get_diagnostic_line(node):
    label = langs.get_trads(node.display, force_dict=True)
    empty = langs.get_trads("", force_dict=True)
    return [
        "select_one yes_no",
        "cond_" + get_export_name(node),
        *list(label.values()),
        *list(empty.values()),  # hint
        *list(empty.values()),  # help
        "",  # default
        "",  #'appearance', clean_name
        "",  #'constraint',
        *list(empty.values()),  #'constraint_message'
        TRICC_CALC_EXPRESSION.format(get_export_name(node)),  #'relevance'
        "",  #'disabled'
        "1",  #'required'
        *list(empty.values()),  #'required message'
        "",  #'read only'
        "",  #'expression'
        "",  #'repeat_count'
        "",  #'image'
    ]


def get_diagnostic_start_group_line():
    label = langs.get_trads("List of diagnostics", force_dict=True)
    empty = langs.get_trads("", force_dict=True)
    return [
        "begin group",
        "l_diag_list25",
        *list(label.values()),
        *list(empty.values()),  # hint
        *list(empty.values()),  # help
        "",  # default
        "field-list",  #'appearance',
        "",  #'constraint',
        *list(empty.values()),  #'constraint_message'
        "",  #'relevance'
        "",  #'disabled'
        "",  #'required'
        *list(empty.values()),  #'required message'
        "",  #'read only'
        "",  #'expression'
        "",  #'repeat_count'
        "",  #'image'
    ]


def get_diagnostic_add_line(diags, df_choice):
    for diag in diags:
        df_choice.loc[len(df_choice)] = [
            "tricc_diag_add",
            get_export_name(diag),
            *list(langs.get_trads(diag.display, True).values()),
            "",
        ]
    label = langs.get_trads("Add a missing diagnostic", force_dict=True)
    empty = langs.get_trads("", force_dict=True)
    return [
        "select_multiple tricc_diag_add",
        "new_diag",
        *list(label.values()),
        *list(empty.values()),  # hint
        *list(empty.values()),  # help
        "",  # default
        "minimal",  #'appearance',
        "",  #'constraint',
        *list(empty.values()),  #'constraint_message',
        "",  #'relevance'
        "",  #'disabled'
        "",  #'required'
        *list(empty.values()),  #'required message'
        "",  #'read only'
        "",  #'expression'
        "",  #'repeat_count'
        "",  #'image'
    ]


def get_diagnostic_none_line(diags):
    relevance = ""
    for diag in diags:
        relevance += TRICC_CALC_EXPRESSION.format(get_export_name(diag)) + " or "
    label = langs.get_trads(
        "Aucun diagnostic trouvé par l'outil mais cela ne veut pas dire que le patient est en bonne santé",
        force_dict=True,
    )
    empty = langs.get_trads("", force_dict=True)
    return [
        "note",
        "l_diag_none25",
        *list(label.values()),
        *list(empty.values()),
        *list(empty.values()),
        "",  # default
        "",  #'appearance',
        "",  #'constraint',
        *list(empty.values()),
        negate_term(relevance[:-4]),  #'relevance'
        "",  #'disabled'
        "",  #'required'
        *list(empty.values()),
        "",  #'read only'
        "",  #'expression'
        "",  #'repeat_count'
        "",  #'image'  TRICC_NEGATE
    ]


def get_diagnostic_stop_group_line():
    label = langs.get_trads("", force_dict=True)
    return [
        "end group",
        "l_diag_list25",
        *list(label.values()),
        *list(label.values()),
        *list(label.values()),  # help
        "",  # default
        "",  #'appearance',
        "",  #'constraint',
        *list(label.values()),
        "",  #'relevance'
        "",  #'disabled'
        "",  #'required'
        *list(label.values()),
        "",  #'read only'
        "",  #'expression'
        "",  #'repeat_count'
        "",  #'image'
    ]


# if the node is "required" then we can take the fact that it has value for the next elements
def get_required_node_expression(node):
    return TRICC_EMPTY_EXPRESSION.format(get_export_name(node))


# Get a selected option
def get_selected_option_expression(option_node, negate):
    if negate:
        return TRICC_SELECTED_NEGATE_EXPRESSION.format(
            get_export_name(option_node.select), get_export_name(option_node)
        )
    else:
        return TRICC_SELECTED_EXPRESSION.format(
            get_export_name(option_node.select), get_export_name(option_node)
        )


# Function that add element to array is not None or ''
def add_sub_expression(array, sub):
    if sub is not None and sub not in array and sub != "":
        not_sub = negate_term(sub)
        if not_sub in array:
            # avoid having 2 conditions that are complete opposites
            array.remove(not_sub)
            array.append("true()")
        else:
            array.append(sub)
    elif sub is None:
        array.append("true()")


# function that make multipat  and
# @param argv list of expression to join with and
def and_join(argv):
    argv = add_bracket_to_list_elm(argv)
    if len(argv) == 0:
        return ""
    elif len(argv) == 1:
        raise ValueError("cannot have an and with only one operande")
    elif len(argv) == 2:
        return simple_and_join(argv[0], argv[1])
    else:
        return " and ".join(argv)


# function that make a 2 part and
# @param left part
# @param right part
def simple_and_join(left, right):
    expression = None

    # no term is considered as True
    left_issue = left is None or left == ""
    right_issue = right is None or right == ""
    left_neg = left == False or left == 0 or left == "0" or left == "false()"
    right_neg = right == False or right == 0 or right == "0" or right == "false()"
    if issubclass(left.__class__, (TriccReference, TriccBaseModel)):
        left = get_export_name(left)
    if issubclass(right.__class__, (TriccReference, TriccBaseModel)):
        right = get_export_name(right)

    if left_issue and right_issue:
        logger.error("and with both terms empty")
    elif left_neg or right_neg:
        return "false()"
    elif left_issue:
        logger.debug("and with empty left term")
        return right
    elif left == "1" or left == 1 or left == "true()":
        return right
    elif right_issue:
        logger.debug("and with empty right term")
        return left
    elif right == "1" or right == 1 or right == "true()":
        return left
    else:
        return f"{left} and {right}"


def or_join(list_or, elm_and=None):
    cleaned_list = clean_list_or(list_or, elm_and)
    if len(cleaned_list) == 1:
        return cleaned_list[0]
    if len(cleaned_list) > 1:
        return "(" + " or ".join(cleaned_list) + ")"


# function that make a 2 part NAND
# @param left part
# @param right part
def nand_join(left, right):
    # no term is considered as True
    left_issue = left is None or left == ""
    right_issue = right is None or right == ""
    left_neg = left == False or left == 0 or left == "0" or left == "false()"
    right_neg = right == False or right == 0 or right == "0" or right == "false()"
    if issubclass(left.__class__, (TriccReference, TriccBaseModel)):
        left = get_export_name(left)
    if issubclass(right.__class__, (TriccReference, TriccBaseModel)):
        right = get_export_name(right)
    if left_issue and right_issue:
        logger.error("and with both terms empty")
    elif left_issue:
        logger.debug("and with empty left term")
        return negate_term(right)
    elif left == "1" or left == 1 or left == "true()":
        return negate_term(right)
    elif right_issue:
        logger.debug("and with empty right term")
        return "false()"
    elif right == "1" or right == 1 or left_neg or right == "true()":
        return "false()"
    elif right_neg:
        return left
    else:
        return and_join([left, negate_term(right)])


# function that negate terms
# @param expression to negate
def negate_term(expression):
    if expression is None or expression == "":
        return "false()"
    elif expression == "false()":
        return "true()"
    elif expression == "true()":
        return "false()"

    elif is_single_fct("not", expression):
        return expression[4:-1]
    else:
        return TRICC_NEGATE.format((expression))


def safe_to_bool_logic(expression):
    if (
        " or " in expression
        or " and " in expression
        and not has_overall_brace(expression)
    ):
        return f"({expression})"
    return expression


def has_overall_brace(expression):
    expression = expression.strip()
    if not expression[0] == "(":
        return False
    if not expression[-1] == ")":
        return False
    count_braces = 1
    # ensure that the start brace don't close before the end
    for c in expression[1:-1]:
        if c == "(":
            count_braces += 1
        if c == ")":
            count_braces -= 1
        if count_braces == 0:
            return False
    return True


def is_single_fct(name, expression):
    if len(expression) > (len(name) + 2):
        return False
    if not expression.startswith(f"{name}("):
        return False
    elif not expression.endswith(f")"):
        return False
    count = 0
    for char in expression[4:-1]:
        if char == "(":
            count += 1
        elif char == ")":
            count += 1
        if count < 0:
            return False
    return True


# TODO need to be move in in strategy and generate TriccOpperation instead
# function that parse expression for rhombus
# @param list_or
# @param and elm use upst
def process_rhumbus_expression(label, operation):
    if operation in label:
        terms = label.split(operation)
        if len(terms) == 2:
            if operation == "==":
                operation = operation[0]
            # TODO check if number
            return operation + terms[1].replace("?", "").strip()


# function that generate remove unsure condition
# @param list_or
# @param and elm use upstream
def clean_list_or(list_or, elm_and=None):
    if len(list_or) == 0:
        return []
    if "false()" in list_or:
        list_or.remove("false()")
    if "1" in list_or or 1 in list_or or "true()" in list_or:
        list_or = ["true()"]
        return list_or
    if elm_and is not None:
        if negate_term(elm_and) in list_or:
            # we remove x and not X
            list_or.remove(negate_term(elm_and))
        if elm_and in list_or:
            # we remove  x and x
            list_or.remove(elm_and)
    for exp_prev in list_or:
        if negate_term(exp_prev) in list_or:
            # if there is x and not(X) in an OR list them the list is always true
            list_or = ["true()"]
        if elm_and is not None:
            if negate_term(elm_and) in list_or:
                # we remove x and not X
                list_or.remove(negate_term(elm_and))
            else:
                if (
                    re.search(exp_prev, " and ") in list_or
                    and exp_prev.replace("and ", "and not") in list_or
                ):
                    right = exp_prev.split(" and ")[0]
                    list_or.remove(exp_prev)
                    list_or.remove(exp_prev.replace("and ", "and not"))
                    list_or.append(right)

                if negate_term(exp_prev) == elm_and or exp_prev == elm_and:
                    list_or.remove(exp_prev)

    return add_bracket_to_list_elm(list_or)


def add_bracket_to_list_elm(list_terms):
    cleaned = []
    for elm in list_terms:
        cleaned.append(safe_to_bool_logic(elm))
    return cleaned


def _odk_safe_name(name):
    """XLSForm names: only [0-9A-Za-z_]."""
    return clean_name(str(name))


BOOLEAN_EXPORT = {
    True: 1,
    False: 0,
    "true": 1,
    "false": 0,
}


def _export_static_value(value):
    """Literals: $this → '.', bools as 1/0, other strings quoted."""
    if value == "$this":
        return "."
    if isinstance(value, bool) or value in BOOLEAN_EXPORT:
        return BOOLEAN_EXPORT.get(value, 1 if value else 0)
    if isinstance(value, (int, float)):
        return value
    if isinstance(value, str):
        return xpath_literal(value)
    return value


def xpath_literal(text: str) -> str:
    """An XPath 1.0 string literal for any text (oo fix/20261125-xpath-text-literals).

    XPath has no escape: a text with ``'`` is quoted with ``"``, one with both is a
    ``concat()`` of pieces.
    """
    if "'" not in text:
        return f"'{text}'"
    if '"' not in text:
        return f'"{text}"'
    parts = text.split("'")
    return "concat(" + ", \"'\", ".join(f"'{p}'" for p in parts) + ")"


#: code -> systems whose fields get a ``<system>_`` prefix (set by ``set_export_systems``)
PREFIXED_SYSTEMS: Dict[str, Set[str]] = {}


def set_export_systems(containers) -> Dict[str, Set[str]]:
    """Give each concept of the form its own export name.

    The export name is the code without its system, so two concepts with one code in
    two systems (Global 7e60c2d: the question ``IN.B14S2.DE05`` and its save calculate
    ``CHE.B14S2.DE05``) became one field that read itself. For a code held in several
    systems, the system with the most nodes keeps the bare name (``B14S2_DE05``); the
    others are prefixed (``IN_B14S2_DE05``). Set once per transform.
    """
    systems: Dict[str, Dict[str, int]] = {}
    for container in containers:
        for _, data in container.graph.nodes(data=True):
            node = data.get("data")
            system, code = getattr(node, "system", None), getattr(node, "code", None)
            if not code or not system or system == "default" or node is container:
                continue
            counts = systems.setdefault(str(code), {})
            counts[str(system)] = counts.get(str(system), 0) + 1
    PREFIXED_SYSTEMS.clear()
    for code, counts in systems.items():
        if len(counts) > 1:
            keep = sorted(counts, key=lambda s: (-counts[s], s))[0]
            PREFIXED_SYSTEMS[code] = set(counts) - {keep}
            logger.warning(
                f"W_EXPORT_NAME: code {code!r} in systems {sorted(counts)}; "
                f"{', '.join(f'{s}_{code}' for s in sorted(PREFIXED_SYSTEMS[code]))} prefixed"
            )
    return PREFIXED_SYSTEMS


def _system_name(system, code):
    if system and str(system) in PREFIXED_SYSTEMS.get(str(code), ()):
        return f"{system}_{code}"
    return code


def get_export_name(node):
    """ODK survey name / operand literal. Concept code; $this becomes '.'."""
    if node is None:
        return ""
    if node == "$this":
        return "."
    if isinstance(node, bool):
        return 1 if node else 0
    if isinstance(node, (int, float)):
        return node
    if isinstance(node, TriccStatic):
        return _export_static_value(node.value)
    if isinstance(node, TriccReference):
        if node.value == "$this":
            return "."
        return get_reference_export_name(node.value)
    if isinstance(node, str):
        # a default-system scv has no "|": its code is the text before ::instance / #repeat
        code = get_code_from_scv(node) or _strip_scv_suffix(node)
        if "|" in node:
            code = _system_name(node.split("|")[0], code)
        return _suffix_export_name(
            _odk_safe_name(code),
            get_instance_from_scv(node),
            get_repeat_from_scv(node),
        )
    code = getattr(node, "code", None)
    if not code and hasattr(node, "scv"):
        scv = node.scv()
        code = get_code_from_scv(scv) or scv
    elif code:
        code = _system_name(getattr(node, "system", None), code)
    return _suffix_export_name(
        _odk_safe_name(str(code or node)),
        getattr(node, "instance", None),
        getattr(node, "repeat", None),
    )


def get_reference_export_name(value):
    """Export name of an authored reference.

    A reference keeps the dotted form it was written in (``etat.r.011``) while the
    field was named from the code alone, because ``get_elm_details`` takes the
    first dotted segment as the system. Only references get that split: a bare
    concept code such as ``r.006`` keeps all of its dots.
    """
    return get_export_name(reference_to_scv(value))


def _suffix_export_name(name, instance, repeat):
    """Distinguish instances and repeats, which are different survey fields.

    An instance is the same collection asked once (value inherited); a repeat is
    a deliberate re-ask with no inheritance. Both must therefore serialise to
    distinct names.
    """
    if instance not in (None, 0, 1, "0", "1"):
        name = f"{name}{INSTANCE_SEPARATOR}{instance}"
    # repeat 1 is the base collection (an omitted repeat means 1), so like
    # instance 1 it carries no suffix.
    if repeat not in (None, 0, 1, "0", "1"):
        name = f"{name}{REPEAT_SEPARATOR}{repeat}"
    return name


def get_list_names(list):
    names = []
    for elm in list:
        if issubclass(elm.__class__, (TriccReference, TriccBaseModel)):
            names.append(get_export_name(elm))
        elif isinstance(elm, str):
            names.append(elm)
    return names

def convert_basic(node):
    name = get_export_name(node)
    label = node.display
    display_type = getattr(node, 'display_type', None)
    code = display_type.code if display_type else 'calculate'
    odk_type = ODK_TRICC_TYPE_MAP.get(code)
    if not odk_type:
        # "Question with no type" is a hard XLSForm error, so an unmapped display
        # type still has to land on something printable.
        odk_type = "note" if label else "calculate"
        logger.warning(
            f"{node.scv()}: display type '{code}' has no XLSForm mapping, "
            f"exported as {odk_type}"
        )
    return (name, label, odk_type)


def convert_note(G, node, processed_nodes, strategy, df_survey, df_choices, **kwargs):
    survey_row = convert_generic(
        G, node, processed_nodes, strategy, df_survey,
        df_choices, **kwargs
    )
    if survey_row:
        df_survey.loc[len(df_survey)] = survey_row
            
# Create helper to generate relevance from path in graph 
# for Activity end the relevance will be the expression if there is no expression 

def calculate_sheet(strategy, df_survey, **kwargs):
    """Frame that lands at the **root** of the survey.

    A calculate nested in a group is only evaluated while that group is relevant,
    so every calculate is collected apart and appended after the last ``end group``
    (see ``XLSFormStrategy._with_calculates_on_survey``).
    """
    dest = kwargs.get("df_calculate")
    if dest is None:
        dest = getattr(strategy, "df_calculate", None)
    return df_survey if dest is None else dest


def add_reached_marker(
    G, node, processed_nodes, strategy, df_survey, odk_type="calculate",
    optional=False, **kwargs
):
    """Emit a calculate holding 1 while the flow reaches ``node``.

    Bridges, rhombus and activity applicability all share this shape: the path
    condition goes in ``relevance`` and the value is the constant 1, so anything
    downstream can test ``${name}>=1``. XLSForm forbids an empty calculation, so
    the constant is what keeps the row valid when the node has no expression.

    The row goes to the root of the form, never inside the container group: an
    activity's applicability is read from outside that group.
    """
    name, label, _ = convert_basic(node)
    relevance = get_relevance(G, node, processed_nodes, strategy, **kwargs) or ""
    if optional and strategy is not None:
        # Kept only if something ends up pointing at it; see
        # XLSFormStrategy._prune_unreferenced_markers.
        strategy.optional_marker_names.add(name)
    dest = calculate_sheet(strategy, df_survey, **kwargs)
    dest.loc[len(dest)] = survey_row(
        type=odk_type,
        name=name,
        label=label or "",
        relevance=relevance,
        calculation=TRICC_REACHED_CALCULATION,
    )
    return True


def convert_calculate(G, node, processed_nodes, out_strategy, df_survey, **kwargs):
    name, label, x = convert_basic(node)
    data_condition = convert_expression(
        node.expression, node.context, G, node, processed_nodes, out_strategy, **kwargs
    ) or ''
    relevance = get_relevance(G, node, processed_nodes, out_strategy, **kwargs) or ''
    if not str(data_condition).strip():
        # No own expression: the node is a "reached here" marker, same shape as a
        # bridge. Dropping it left every ${name} that referenced it dangling.
        data_condition = TRICC_REACHED_CALCULATION
    dest = calculate_sheet(out_strategy, df_survey, **kwargs)
    dest.loc[len(dest)] = survey_row(
        type="calculate",
        name=name,
        label=label or "",
        relevance=relevance,
        calculation=data_condition,
    )

def _builder_key(ref):
    if ref is None:
        return None
    if hasattr(ref, "scv"):
        return ref.scv()
    return str(ref)


ARCHETYPE_ALIASES = {
    "logic": "calculate",
    "display": "note",
    "segment": "start",
    "intervention": "start",
}


def builder_for(node):
    display_type = getattr(node, "display_type", None)
    keys = []
    if display_type is not None:
        keys.append(_builder_key(display_type))
        code = getattr(display_type, "code", None)
        if code:
            keys.append(TriccRefMixin(system="tricc_type", code=code).scv())
    arch = get_archetype(node)
    if arch:
        keys.append(arch.scv())
        code = getattr(arch, "code", None)
        if code in ARCHETYPE_ALIASES:
            keys.append(TriccRefMixin(system="tricc_type", code=ARCHETYPE_ALIASES[code]).scv())
        if code:
            keys.append(TriccRefMixin(system="tricc_type", code=code).scv())
    for key in keys:
        if key and key in TRICC_BUILDERS:
            return TRICC_BUILDERS[key]
    return None


def convert(
    G,
    node,
    processed_nodes,
    df_survey,
    df_choices,
    stashed_nodes,
    out_strategy,
    force=False,
    **kwargs
):
    """Convert `node`; `force` emits it even if the walk never reached it."""
    if force or is_ready_to_process(G, node, processed_nodes, stashed_nodes):
        builder = builder_for(node)
        if builder:
            before = len(df_survey)
            builder(
                G, node, processed_nodes, out_strategy,
                df_survey=df_survey, df_choices=df_choices, **kwargs
            )
            # A question's help box is expanded into an opt-in select and the
            # note it reveals, placed right after the question - only for nodes
            # that actually printed a row (calculates go to df_calculate).
            if len(df_survey) > before:
                inject_node_help(
                    G, node, processed_nodes, out_strategy,
                    df_survey, df_choices, **kwargs
                )
            return True
        logger.warning(
            f"{node.scv()}: no converter for {get_archetype(node)} "
            f"display_type={getattr(node, 'display_type', None)}; skipping"
        )
        return True

def convert_expression(expression, activity, G, node, processed_nodes, out_strategy, prev=None, **kwargs ):
    export_root = kwargs.get("export_root")
    wrap_activity = (
        isinstance(activity, TriccActivity)
        and export_root is not None
        and activity is not export_root
        and getattr(activity, "scv", lambda: None)() != getattr(export_root, "scv", lambda: None)()
    )
    parts = []
    if wrap_activity:
        parts.append(TriccOperation(TriccOperator.ISTRUE, [activity]))
    if expression not in (None, "", TriccStatic(True), True):
        parts.append(expression)
    if not parts:
        return None
    combined = op_and_join(parts) if len(parts) > 1 else parts[0]
    return _serialize_operation(out_strategy, combined)


def _serialize_operation(strategy, expression):
    if expression is None or expression == TriccStatic(True) or expression is True:
        return None
    if isinstance(expression, str):
        return expression
    if isinstance(expression, TriccOperation):
        out = strategy.get_tricc_operation_expression(expression)
    else:
        out = strategy.get_tricc_operation_operand(expression)
    if out in (None, "", "1", 1, "true()", "True"):
        return None
    return out


def get_relevance(G, node, processed_nodes, strategy, **kwargs):
    """Serialize oo ``get_node_expression`` (in_edges + edge condition)."""
    if G is None or node is None or not hasattr(node, "scv"):
        return None
    cache = kwargs.setdefault("_relevance_cache", {})
    scv = node.scv()
    if scv in cache:
        return cache[scv]
    cache[scv] = None
    expr = get_node_expression(G, node, processed_nodes, **kwargs)
    expr = get_applicability_expression(node, processed_nodes, None, expr)
    result = _serialize_operation(strategy, expr)
    skip = (getattr(node, "attributes", None) or {}).get("skip_if_captured")
    if skip:
        # Display skip, not path skip (migration/19, oo fix 20260914): an input already
        # captured in an earlier segment is not asked again. Only this row gets the
        # condition; the path expression the successors read is left alone.
        # The strategy writes it in its own language (FHIR: enableWhenExpression).
        hook = getattr(strategy, "skip_if_captured_expression", None)
        not_captured = (
            hook(skip) if hook else " and ".join(f"${{{get_export_name(s)}}} = ''" for s in skip)
        )
        result = f"({result}) and {not_captured}" if result else not_captured
    cache[scv] = result
    return result

 
def convert_generic(
    G, node, processed_nodes, strategy, df_survey,
    df_choices, **kwargs
):
    name, label, odk_type = convert_basic(node)
    data_condition = get_relevance(
        G, node, processed_nodes, strategy, **kwargs
    ) or ''
    attrs = getattr(node, "attributes", {}) or {}
    required = attrs.get("required") or ""
    if required in (True, "true", "1"):
        required = "1"
    elif required in (False, "false", "0"):
        required = "0"
    return survey_row(
        type=odk_type,
        name=name,
        label=label or "",
        hint=_attached_concept_text(strategy, node, "hint") or attrs.get("hint") or "",
        help=_attached_concept_text(strategy, node, "help") or "",
        relevance=data_condition,
        required=required,
        **({"media::image": attrs.get("image") or attrs.get("data:image") or ""} if "media::image" in SURVEY_MAP else {}),
    )
    


def add_options(node, df_choices):
    """Add options to df_choices supporting DrawIO value_set (prioritized per user request) 
    and legacy options_* attributes from MC. This aligns the XLS export with the 
    DrawIO input approach in drawio_to_tricc.py where node.attributes['value_set'] 
    contains the FHIR ValueSet with compose.include.concept list of {code, display}."""
    attributes = getattr(node, 'attributes', {}) or {}
    if 'value_set' in attributes and isinstance(attributes['value_set'], dict):  # DrawIO approach prioritized
        vs = attributes['value_set']
        list_name = vs.get('name') or "l_" + node.scv(with_instance=False)
    else:
        list_name = attributes.get(
            'option_list_name',
            "l_" + node.scv(with_instance=False)
        )
    # A value_set name is an scv ("etat|c.004"), and an authored option_list_name is
    # free text; both reach the survey `type` and the choices sheet, so they go
    # through the same charset as every other name.
    list_name = _odk_safe_name(list_name)

    list_name_exists = len(df_choices[df_choices['list_name'] == list_name]) > 0
    if list_name_exists:
        return list_name

    if 'value_set' in attributes and isinstance(attributes['value_set'], dict):
        vs = attributes['value_set']
        compose = vs.get('compose', {})
        includes = compose.get('include', []) if isinstance(compose, dict) else []
        for include_item in includes:
            if isinstance(include_item, dict):
                concepts = include_item.get('concept', [])
                for concept in concepts:
                    if isinstance(concept, dict):
                        code = concept.get('code', '')
                        display = concept.get('display', code)
                        if code:
                            image = (
                                concept.get("image")
                                or concept.get("data:image")
                                or ""
                            )
                            df_choices.loc[len(df_choices)] = [
                                list_name,
                                code,  # "name"
                                display,  # "label"
                                image,
                            ]
    else:
        # legacy for MC options_*
        options = [
            att for k, att in attributes.items() if k.startswith('options_') 
        ]
        for o in options:
            df_choices.loc[len(df_choices)] = [
                list_name,  # "list_name"
                getattr(o, 'code', ''),  # "name"
                getattr(o, 'display', ''),  # "label"
                getattr(o, 'image', '') or (getattr(o, 'attributes', {}) or {}).get('image', ''),
            ]

    return list_name

def add_yes_no_options(df_choices):
    list_name = 'yes_no'
    if len(df_choices[df_choices['list_name'] == list_name]) == 0:
        for o in [(1, 'Yes'), (-1, 'No')]:
            df_choices.loc[len(df_choices)] = [
                list_name,  # "list_name"
                o[0],  # "name"
                o[1],  # "label"
                "",
            ]
    return list_name

def convert_select_option(G, node, processed_nodes, strategy, df_choices, **kwargs):
    add_options(node, df_choices)



def convert_input(G, node, processed_nodes, strategy, df_survey, df_choices, **kwargs):
    row = convert_generic(
        G, node, processed_nodes, strategy, df_survey,
        df_choices, **kwargs
    )
    # Align with DrawIO input approach: populate from value_set if present (fixes dh_choices/df_choices not receiving options)
    # This ensures select_one/select_multiple get correct "type list_name" and choices sheet is filled from ValueSet concepts
    attributes = getattr(node, 'attributes', {}) or {}
    list_name = None
    if 'value_set' in attributes or any(k.startswith('options_') for k in attributes):
        list_name = add_options(node, df_choices)
    elif is_select_yesno(node):
        # A yes/no select carries no value_set of its own; without the shared list
        # it exported as a bare "select_one", which is not a valid XLSForm type.
        list_name = add_yes_no_options(df_choices)
    inherit = attributes.get("inherit")
    if inherit and hasattr(strategy, "inherited_value_expression"):
        # a later version of a required concept: pre-filled with the encounter value
        # (oo GET_INHERITED_VALUE on an input; 15, Q3)
        row[list(SURVEY_MAP).index("calculation")] = strategy.inherited_value_expression(
            [f"${{{get_reference_export_name(scv)}}}" for scv in inherit]
        )
    odk_type = row[0]
    if isinstance(odk_type, str) and odk_type.startswith(('select_one', 'select_multiple')):
        if list_name:
            row[0] = f"{odk_type} {list_name}"
        else:
            logger.warning(f"{node.scv()}: select with no choice list, exported as text")
            row[0] = "text"
    df_survey.loc[len(df_survey)] = row


def convert_rhombus(G, node, processed_nodes, strategy, df_survey, df_choices, **kwargs):
    # A rhombus is normally inlined into the relevance of its successors rather
    # than printed. Some paths still reference it by name though, which left
    # ${stored_*} undefined, so the row is written and dropped again later if
    # nothing points at it.
    return add_reached_marker(
        G, node, processed_nodes, strategy, df_survey, optional=True, **kwargs
    )


def convert_goto(G, node, processed_nodes, strategy, df_survey, df_choices, **kwargs):
    return True


def convert_start(G, node, processed_nodes, strategy, df_survey, df_choices, **kwargs):
    return True


def convert_activity_start(G, node, processed_nodes, strategy, df_survey, df_choices, **kwargs):
    return convert_calculate(G, node, processed_nodes, strategy, df_survey, df_choices=df_choices, **kwargs)


def convert_link_in(G, node, processed_nodes, strategy, df_survey, df_choices, **kwargs):
    logger.warning("convert_link_in not implemented")


def convert_link_out(G, node, processed_nodes, strategy, df_survey, df_choices, **kwargs):
    logger.warning("convert_link_out not implemented")


def convert_count(G, node, processed_nodes, strategy, df_survey, df_choices, **kwargs):
    return convert_calculate(G, node, processed_nodes, strategy, df_survey, df_choices=df_choices, **kwargs)


def convert_add(G, node, processed_nodes, strategy, df_survey, df_choices, **kwargs):
    return convert_calculate(G, node, processed_nodes, strategy, df_survey, df_choices=df_choices, **kwargs)


def convert_container_hint_media(G, node, processed_nodes, strategy, df_survey, df_choices, **kwargs):
    logger.warning("convert_container_hint_media not implemented")


def convert_activity(
    G, node, processed_nodes, strategy, df_survey,
    df_choices, **kwargs
):
    # The activity calculate is what children test through ISTRUE(activity), i.e.
    # ${activity}>=1, so it must follow the same reached-marker shape.
    return add_reached_marker(
        G, node, processed_nodes, strategy, df_survey, **kwargs
    )


def _attached_concept_text(strategy, node, key):
    """Resolve a `hint`/`help` attribute to the text it points at.

    A draw.io hint/help box is parsed as a concept of its own and the question
    only keeps a reference to it (see `set_attach_attr`), so the raw attribute
    is an id. Printing that id in the column is never right; fall back to the
    attribute itself only when it is inline text rather than a known concept.
    """
    ref = (getattr(node, "attributes", None) or {}).get(key)
    if not ref or not isinstance(ref, str):
        return ""
    project = getattr(strategy, "project", None)
    if project is None:
        return ""
    concept = get_concept_from_project(project, get_code_from_scv(ref) or ref)
    if concept is None:
        return ""
    return concept.get("display") or ""


def extract_help_title(message):
    """Split a leading ``[title]`` / ``**[title]**`` off a help message.

    Authors write the help box as "[title]<br><br>body": the title labels the
    opt-in choice and the body becomes the note that opting in reveals.
    Returns (title or None, body).
    """
    if not isinstance(message, str) or not message:
        return None, ""
    plain = remove_html(message)
    for opener, closer in (("**[", "]**"), ("[", "]")):
        if plain.startswith(opener):
            end = plain.find(closer, len(opener))
            if end != -1:
                return plain[len(opener):end].strip(), plain[end + len(closer):].strip()
    return None, plain.strip()


def _more_info_counter(df_choices):
    """How many more_info lists exist already - each help gets its own."""
    if len(df_choices) == 0 or "list_name" not in df_choices:
        return 0
    return int(df_choices["list_name"].astype(str).str.startswith("more_info").sum())


def get_more_info_select(strategy, base_name, relevance, list_name):
    return survey_row(
        type=f"select_one {list_name}",
        name=f"{base_name}_optin",
        label=strategy.get_empty_label(),
        relevance=relevance,
    )


def get_more_info_message(strategy, base_name, message):
    return survey_row(
        type="note",
        name=base_name,
        label=message,
        relevance=f"${{{base_name}_optin}} = 1",
    )


def get_more_info_choice(strategy, list_name, title=None):
    return choice_row(
        list_name=list_name,
        value="1",
        label=title or "More information",
    )


def inject_more_info(strategy, base_name, relevance, message, df_survey, df_choices):
    """Emit a help message as an opt-in select plus the note it reveals.

    Each help gets its own single-option list (`more_info_<n>`) so the option
    can be labelled with that help's own title.
    """
    title, stripped_message = extract_help_title(message)
    if not stripped_message:
        return False
    list_name = f"more_info_{_more_info_counter(df_choices)}"
    df_survey.loc[len(df_survey)] = get_more_info_select(
        strategy, base_name, relevance, list_name
    )
    df_survey.loc[len(df_survey)] = get_more_info_message(
        strategy, base_name, stripped_message
    )
    df_choices.loc[len(df_choices)] = get_more_info_choice(strategy, list_name, title)
    return True


def inject_node_help(G, node, processed_nodes, strategy, df_survey, df_choices, **kwargs):
    """Expand the help attached to `node`, right after the node's own row."""
    message = _attached_concept_text(strategy, node, "help")
    if not message:
        return False
    return inject_more_info(
        strategy,
        f"{get_export_name(node)}_more_info",
        get_relevance(G, node, processed_nodes, strategy, **kwargs) or "",
        message,
        df_survey,
        df_choices,
    )


def convert_help_message(G, node, processed_nodes, out_strategy, df_survey, df_choices, **kwargs):
    """A standalone help box that reached the walk as a node of its own."""
    inject_more_info(
        out_strategy,
        get_export_name(node),
        get_relevance(G, node, processed_nodes, out_strategy, **kwargs) or "",
        node.display or "",
        df_survey,
        df_choices,
    )
    return True


def convert_hint_message(G, node, processed_nodes, strategy, df_survey, df_choices, **kwargs):
    logger.warning("convert_hint_message not implemented")


def convert_not(G, node, processed_nodes, strategy, df_survey, df_choices, **kwargs):
    return convert_calculate(G, node, processed_nodes, strategy, df_survey, df_choices=df_choices, **kwargs)


def convert_end(G, node, processed_nodes, strategy, df_survey, df_choices, **kwargs):
    return True


def convert_activity_end(G, node, processed_nodes, strategy, df_survey, df_choices, **kwargs):
    return convert_calculate(G, node, processed_nodes, strategy, df_survey, df_choices=df_choices, **kwargs)


def convert_edge(G, node, processed_nodes, strategy, df_survey, df_choices, **kwargs):
    logger.warning("convert_edge not implemented")


def convert_page(G, node, processed_nodes, strategy, df_survey, df_choices, **kwargs):
    logger.warning("convert_page not implemented")


def add_not_available_option(node, df_choices):
    """Single-option select_one, value ``1`` (oo SelectNotAvailable)."""
    attributes = getattr(node, "attributes", {}) or {}
    list_name = _odk_safe_name(
        attributes.get("option_list_name")
        or attributes.get("list_name")
        or "l_" + get_export_name(node)
    )
    if len(df_choices[df_choices["list_name"] == list_name]) == 0:
        df_choices.loc[len(df_choices)] = [
            list_name,
            "1",
            node.display or "Not available",
            "",
        ]
    return list_name


def convert_not_available(G, node, processed_nodes, strategy, df_survey, df_choices, **kwargs):
    row = convert_generic(
        G, node, processed_nodes, strategy, df_survey, df_choices, **kwargs
    )
    list_name = add_not_available_option(node, df_choices)
    odk_type = row[0] if row else "select_one"
    if isinstance(odk_type, str) and odk_type.startswith("select"):
        row[0] = f"select_one {list_name}"
    else:
        row[0] = f"select_one {list_name}"
    df_survey.loc[len(df_survey)] = row
    return True


def convert_quantity(G, node, processed_nodes, strategy, df_survey, df_choices, **kwargs):
    logger.warning("convert_quantity not implemented")


def convert_bridge(G, node, processed_nodes, strategy, df_survey, df_choices, **kwargs):
    return add_reached_marker(
        G, node, processed_nodes, strategy, df_survey, **kwargs
    )


def convert_wait(G, node, processed_nodes, strategy, df_survey, df_choices, **kwargs):
    pass


def convert_operation(G, node, processed_nodes, strategy, df_survey, df_choices, **kwargs):
    logger.warning("convert_operation not implemented")


def convert_context(G, node, processed_nodes, strategy, df_survey, df_choices, **kwargs):
    logger.warning("convert_context not implemented")


def generate_choice_filter(strategy, node):
    if isinstance(node, TriccNodeSelectOption) and node.relevance and node.relevance != TriccStatic(True):
        return gen_operation_hash(node.relevance)
    if not isinstance(node, (TriccNodeSelectMultiple, TriccNodeSelectOne)):
        return
    relevances = {}
    for o in node.options.values():
        if o.relevance and o.relevance != TriccStatic(True):
            key = gen_operation_hash(o.relevance)
            if key not in relevances:
                relevances[key] = o.relevance
    if relevances:
        basic = "string-length(choice_filter)=0"
        # TODO remove when the bug regarding filter + image will be fixed
        if any(i.image is not None for i in node.options.values()):
            basic = TriccOperation(TriccOperator.AND, ["string-length(choice_filter)=0", node.relevance])

        choice_filter = TriccOperation(TriccOperator.OR, [basic])
        for k, op in relevances.items():
            choice_filter.append(
                TriccOperation(
                    TriccOperator.AND,
                    [
                        TriccOperation(
                            TriccOperator.EQUAL,
                            [
                                "choice_filter",
                                TriccStatic(k),
                            ],
                        ),
                        op,
                    ],
                )
            )
        return strategy.get_tricc_operation_expression(choice_filter)


TRICC_BUILDERS = {
    
    TriccRefMixin(system='tricc_type', code='note').scv(): convert_note,
    TriccRefMixin(system='tricc_type', code='calculate').scv(): convert_calculate,
    TriccRefMixin(system='tricc_type', code='output').scv(): convert_calculate,
    TriccRefMixin(system='tricc_type', code='input').scv(): convert_input,
    # TriccRefMixin(system='tricc_type', code='select_multiple').scv(): convert_select_multiple,
    # TriccRefMixin(system='tricc_type', code='select_one').scv(): convert_select_one,
    # TriccRefMixin(system='tricc_type', code='select_yesno').scv(): convert_select_yesno,
    # TriccRefMixin(system='tricc_type', code='select_option').scv(): convert_select_option,
    # TriccRefMixin(system='tricc_type', code='decimal').scv(): convert_decimal,
    # TriccRefMixin(system='tricc_type', code='integer').scv(): convert_integer,
    # TriccRefMixin(system='tricc_type', code='text').scv(): convert_text,
    # TriccRefMixin(system='tricc_type', code='date').scv(): convert_date,
    # TriccRefMixin(system='tricc_type', code='quantity').scv(): convert_quantity,

    TriccRefMixin(system='tricc_type', code='rhombus').scv(): convert_rhombus,  # fetch data
    TriccRefMixin(system='tricc_type', code='goto').scv(): convert_goto,  #: start the linked activity within the target activity
    TriccRefMixin(system='tricc_type', code='start').scv(): convert_start,  #: main start of the algo
    TriccRefMixin(system='tricc_type', code='activity_start').scv(): convert_activity_start,  #: start of an activity (link in)
    TriccRefMixin(system='tricc_type', code='link_in').scv(): convert_link_in,
    TriccRefMixin(system='tricc_type', code='link_out').scv(): convert_link_out,
    TriccRefMixin(system='tricc_type', code='count').scv(): convert_count,  #: count the number of valid input
    TriccRefMixin(system='tricc_type', code='add').scv(): convert_add,  # add counts
    TriccRefMixin(system='tricc_type', code='container_hint_media').scv(): convert_container_hint_media,  # DEPRECATED
    TriccRefMixin(system='tricc_type', code='activity').scv(): convert_activity,
    # TriccRefMixin(system='tricc_type', code='help').scv(): convert_help_message,
    # TriccRefMixin(system='tricc_type', code='hint').scv(): convert_hint_message,
    TriccRefMixin(system='tricc_type', code='exclusive').scv(): convert_not,
    TriccRefMixin(system='tricc_type', code='end').scv(): convert_end,
    TriccRefMixin(system='tricc_type', code='activity_end').scv(): convert_activity_end,
    TriccRefMixin(system='tricc_type', code='edge').scv(): convert_edge,
    TriccRefMixin(system='tricc_type', code='page').scv(): convert_page,
    TriccRefMixin(system='tricc_type', code='not_available').scv(): convert_not_available,
    TriccRefMixin(system='tricc_type', code='bridge').scv(): convert_bridge,
    TriccRefMixin(system='tricc_type', code='wait').scv(): convert_wait,
    TriccRefMixin(system='tricc_type', code='operation').scv(): convert_operation,
    TriccRefMixin(system='tricc_type', code='context').scv(): convert_context,

    TriccRefMixin(system='tricc_type', code='help-message').scv(): convert_help_message,
}
