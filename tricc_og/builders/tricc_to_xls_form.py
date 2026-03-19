import logging
import re

from tricc_og.builders.utils import clean_name, remove_html
from tricc_og.models.lang import SingletonLangClass
from tricc_og.visitors.tricc_project import (
    is_ready_to_process,
    get_system_from_scv,
    get_code_from_scv,
    get_archetype
)

from tricc_og.models.base import (
    TriccActivity,
    TriccStatic,
    TriccReference,
    TriccBaseModel,
    TriccRefMixin
)
from tricc_og.models.operation import TriccOperation, TriccOperator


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
TRICC_NEGATE = "not({})"
TRICC_NUMBER = "number({})"
TRICC_AND_EXPRESSION = "{0} and {1}"
VERSION_SEPARATOR = "_Vv_"
INSTANCE_SEPARATOR = "_Ii_"
NODE_ID = '7636'

def start_group(
    strategy, cur_group, groups, df_survey, df_calculate, relevance=False, **kargs
):
    name = cur_group.scv()
    if name in groups:
        groups[name] += 1
        name = name + INSTANCE_SEPARATOR + str(groups[name])

    else:
        groups[name] = 0
    relevance = None
    if hasattr(cur_group, "expression") and cur_group.expression:
        relevance = strategy.get_tricc_operation_expression(cur_group.expression)

    ## group
    values = []
    for column in SURVEY_MAP:
        if column == "type":
            values.append("begin group")
        elif column == "name":
            values.append(name)
        elif column == "appearance":
            values.append("field-list")
        elif column == "relevance":
            values.append(relevance)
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
            value = get_attr_if_exists(cur_group, column, SURVEY_MAP)

            if get_export_name(cur_group) in groups:
                value = value + "_" + str(groups[get_export_name(cur_group)])
            values.append(value)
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
    TriccRefMixin(system='tricc_type', code='activity').scv(): "calculate",
    TriccRefMixin(system='tricc_type', code='process_start').scv(): "calculate",
    TriccRefMixin(system='tricc_type', code='link_throw').scv(): "",  # should not be implemenbed
    TriccRefMixin(system='tricc_type', code='link_catch').scv(): "",
    TriccRefMixin(system='tricc_type', code='logic').scv(): "calculate",
    TriccRefMixin(system='tricc_type', code='exclusive').scv(): "calculate",
    TriccRefMixin(system='tricc_type', code='inclusive').scv(): "calculate",
    TriccRefMixin(system='tricc_type', code='wait').scv(): "calculate",
    TriccRefMixin(system='tricc_type', code='output').scv(): "calculate",
    TriccRefMixin(system='tricc_type', code='escalated_end').scv(): "escalated_end",
    TriccRefMixin(system='tricc_type', code='activity_end').scv(): "activity_end",
    TriccRefMixin(system='tricc_type', code='calculate').scv(): "calculate",
    TriccRefMixin(system='tricc_type', code='count').scv(): "count",
    TriccRefMixin(system='tricc_type', code='add').scv(): "add",
    TriccRefMixin(system='tricc_type', code='operation').scv(): "",
    TriccRefMixin(system='tricc_type', code='note').scv(): "note",
    TriccRefMixin(system='tricc_type', code='container_hint_media').scv(): "",
    TriccRefMixin(system='tricc_type', code='hint').scv(): "hint",
    TriccRefMixin(system='tricc_type', code='help').scv(): "help",
    TriccRefMixin(system='tricc_type', code='select_multiple').scv(): "select_multiple",
    TriccRefMixin(system='tricc_type', code='select_one').scv(): "select_one",
    TriccRefMixin(system='tricc_type', code='select_yesno').scv(): "select_one",
    TriccRefMixin(system='tricc_type', code='decimal').scv(): "decimal",
    TriccRefMixin(system='tricc_type', code='integer').scv(): "integer",
    TriccRefMixin(system='tricc_type', code='text').scv(): "text",
    TriccRefMixin(system='tricc_type', code='date').scv(): "date",
    TriccRefMixin(system='tricc_type', code='select_option').scv(): "",
    TriccRefMixin(system='tricc_type', code='not_available').scv(): "",
    TriccRefMixin(system='tricc_type', code='quantity').scv(): "",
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

CHOICE_MAP = {"list_name": "list_name", "value": "name", **langs.get_trads_map("label")}


TRAD_MAP = ["label", "constraint_message", "required_message", "hint", "help"]



def get_xfrom_trad(node, column, maping, clean_html=False):
    arr = column.split("::")
    column = arr[0]
    trad = arr[1] if len(arr) == 2 else None
    value = get_attr_if_exists(node, column, maping)
    if clean_html and isinstance(value, str):
        value = remove_html(value)
    if column in TRAD_MAP:
        value = langs.get_trads(value, trad=trad)

    return value


def get_attr_if_exists(node, column, map_array):
    if column in map_array:
        mapping = map_array[column]
        if isinstance(mapping, Dict) and node.tricc_type in map_array[column]:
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


def get_export_name(node):
    if isinstance(node, str):
        return clean_name(node)
    elif isinstance(node, TriccStatic):
        return str(node.value)
    return clean_name(node.scv())


def get_list_names(list):
    names = []
    for elm in list:
        if issubclass(elm.__class__, (TriccReference, TriccBaseModel)):
            names.append(get_export_name(elm))
        elif isinstance(elm, str):
            names.append(elm)
    return names

def convert_basic(node):
    name = clean_name(node.scv())
    label = node.display
    archetype = get_archetype(node).scv()
    odk_type = ODK_TRICC_TYPE_MAP.get(getattr(node, 'display_type', None),'calculate')
    return (name, label, odk_type)


def convert_note(G, node, processed_nodes, strategy, df_survey, df_choices, **kwargs):
    survey_row = convert_generic(
        G, node, processed_nodes, strategy, df_survey,
        df_choices, **kwargs
    )
            
# Create helper to generate relevance from path in graph 
# for Activity end the relevance will be the expression if there is no expression 

def convert_calculate(G, node, processed_nodes, out_strategy, df_survey, **kwargs):
    name, label, x = convert_basic(node)
    data_condition = convert_expression(node.expression, node.context, G, node, processed_nodes, out_strategy, **kwargs )

    df_survey.loc[len(df_survey)] = [
        'calculate',
        name,
        label,
        '',  # hint
        '',  # help
        '',  # default
        '',  # 'appearance', clean_name
        '',  # 'constraint', 
        '',  # 'constraint_message'
        '',  # 'relevance'
        '',  # 'disabled'
        '',  # 'required'
        '',  # 'required message'
        '',  # 'read only'
        data_condition,  # 'expression'
        '',  # 'repeat_count'
        ''  # 'image'  
    ]

def convert(
    G,
    node,
    processed_nodes,
    df_survey,
    df_choices,
    stashed_nodes,
    out_strategy,
    **kwargs
):
    if is_ready_to_process(G, node, processed_nodes, stashed_nodes):
        archetype = get_archetype(node).scv()
        display_type = getattr(node,'display_type', None)
        if display_type and display_type in  TRICC_BUILDERS:
            TRICC_BUILDERS[display_type](G, node, processed_nodes, out_strategy, df_survey=df_survey, df_choices=df_choices)
            return True
        elif archetype and archetype in  TRICC_BUILDERS:
            TRICC_BUILDERS[archetype](G, node, processed_nodes, out_strategy, df_survey=df_survey, df_choices=df_choices)
            return True
        elif not archetype:
            logger.error(f"{node.scv()}: missing type")
            exit()
        else:
            logger.error(f"{node.scv()}: no converter for {archetype}")
            exit()

def get_value(processed_nodes, ref, strategy, prev=None):

    if isinstance(ref, (TriccReference)):
        svc = processed_nodes.get_latest_matching_str(
            ref.value.split('::')[0]
        )
        return strategy.get_tricc_operation_operand(TriccReference(svc))
    elif ref == '$this':
        if prev:
            return TriccReference(prev)
        else:
            return strategy.get_tricc_operation_operand(ref)
    else:
        return strategy.get_tricc_operation_operand(ref)
#Move to base export strategy?
def convert_expression(expression, activity, G, node, processed_nodes, out_strategy, prev=None, **kwargs ):
    if isinstance(activity, TriccActivity):
        activity_operation = TriccOperation(TriccOperator.ISTRUE, [clean_name(activity.scv())])
        activity_expression = out_strategy.get_tricc_operation_expression(activity_operation)
    else:
        activity_expression = None
    if expression:
        references = [
            convert_expression(
                exp,
                None,
                G,
                node,
                processed_nodes,
                out_strategy,
                **kwargs
            ) if isinstance(
                    exp,
                    TriccOperation
            ) else get_value(processed_nodes, exp, out_strategy, prev) for exp in expression.reference
        ]
        expression = out_strategy.get_tricc_operation_expression(expression)
    if activity_expression and expression:
        and_operation = TriccOperation(TriccOperator.AND, [activity_expression, expression])
        return out_strategy.get_tricc_operation_expression(and_operation)
    elif expression:
        return expression
    elif activity_expression:
        return activity_expression
    #  or f'{OPERATOR_MAP[operator]}' if not isinstance(exp, TriccStatic) else exp.value
    
#def get_latest_instance(expression, G, node, processed_nodes, **kwargs):
#    if isinstance(expression, TriccReference):
#        return get_latest_matching_str(f"{expression.value}::")
#    else:
#        return str(exp)

def get_relevance(G, node, processed_nodes, strategy, **kwargs):
    # TODO need 2 step approach of to provide the list of activity involved
    edges = G.in_edges(node.scv(), keys=True, data=True)
    expressions = list(filter(lambda x: x is not None, [
        convert_expression(
            data.get('condition', None),
            data['activity'],
            G,
            node,
            processed_nodes,
            strategy,
            prev=u,
            **kwargs) for u, v, k, data in edges
    ]))

    applicability_condition = convert_expression(
                node.applicability,
                None,
                G,
                node,
                processed_nodes,
                strategy,
                **kwargs
        ) if node.applicability else None
    in_condition = or_join(expressions, elm_and=applicability_condition)
    if applicability_condition and in_condition:
        return and_join([applicability_condition, in_condition])
    elif in_condition:
        return in_condition
    elif applicability_condition:
        return applicability_condition

 
def convert_generic(
    G, node, processed_nodes, strategy, df_survey,
    df_choices, **kwargs
):
    name, label, odk_type = convert_basic(node)
    data_condition = get_relevance(
        G, node, processed_nodes, strategy, **kwargs
    )
    return [
        odk_type,
        name,
        label,
        '',  # hint
        '',  # help
        '',  # default
        '',  # 'appearance', clean_name
        '',  # 'constraint', 
        '',  # 'constraint_message'
        data_condition,  # 'relevance'
        '',  # 'disabled'
        '',  # 'required'
        '',  # 'required message'
        '',  # 'read only'
        '',  # 'expression'
        '',  # 'repeat_count'
        ''  # 'image'  
    ]
    


def add_options(node, df_choices):
    list_name = node.attributes.get(
        'option_list_name',
        clean_name("l_"+node.scv(with_instance=False))
    )
    list_name_exists = len(df_choices[df_choices['list_name'] == list_name])
    if list_name_exists:
        return list_name
    options = [
        att for k, att in node.attributes.items() if k.startswith('options_') 
    ]
    for o in options:
        df_choices.loc[len(df_choices)] = [
            list_name,  # "list_name"
            o.code,  # "name"
            o.display,  # "label"
        ]

    return list_name

def add_yes_no_options(df_choices):
    list_name = 'yes_no'
    if len(df_choices[df_choices['list_name'] == list_name])> 0:
        for o in [(1, 'Yes'), (-1, 'No')]:
            df_choices.loc[len(df_choices)] = [
                list_name,  # "list_name"
                o[0],  # "name"
                o[1],  # "label"
            ]
    return list_name

def convert_select_option(G, node, processed_nodes, strategy, df_choices, **kwargs):
    add_options(node, df_choices)



def convert_input(G, node, processed_nodes, strategy, df_survey, df_choices, **kwargs):
    df_survey.loc[len(df_survey)] = convert_generic(
        G, node, processed_nodes, strategy, df_survey,
        df_choices, **kwargs
    )


def convert_rhombus(G, node, processed_nodes, strategy, df_survey, df_choices, **kwargs):
    logger.warning("convert_rhombus not implemented")


def convert_goto(G, node, processed_nodes, strategy, df_survey, df_choices, **kwargs):
    logger.warning("convert_goto not implemented")


def convert_start(G, node, processed_nodes, strategy, df_survey, df_choices, **kwargs):
    logger.warning("convert_start not implemented")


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
    name, label, odk_type = convert_basic(node)
    data_condition = get_relevance(
        G, node, processed_nodes, strategy, **kwargs
    )
    df_survey.loc[len(df_survey)] = [
        odk_type,
        name,
        label,
        '',  # hint
        '',  # help
        '',  # default
        '',  # 'appearance', clean_name
        '',  # 'constraint', 
        '',  # 'constraint_message'
        '',  # 'relevance'
        '',  # 'disabled'
        '',  # 'required'
        '',  # 'required message'
        '',  # 'read only'
        data_condition,  # 'expression'
        '',  # 'repeat_count'
        ''  # 'image'
    ]


def convert_help_message(G, node, processed_nodes, strategy, df_survey, df_choices, **kwargs):
    logger.warning("convert_help_message not implemented")


def convert_hint_message(G, node, processed_nodes, strategy, df_survey, df_choices, **kwargs):
    logger.warning("convert_hint_message not implemented")


def convert_not(G, node, processed_nodes, strategy, df_survey, df_choices, **kwargs):
    logger.warning("convert_not not implemented")


def convert_end(G, node, processed_nodes, strategy, df_survey, df_choices, **kwargs):
    return convert_calculate(G, node, processed_nodes, strategy, df_survey, df_choices=df_choices, **kwargs)


def convert_activity_end(G, node, processed_nodes, strategy, df_survey, df_choices, **kwargs):
    return convert_calculate(G, node, processed_nodes, strategy, df_survey, df_choices=df_choices, **kwargs)


def convert_edge(G, node, processed_nodes, strategy, df_survey, df_choices, **kwargs):
    logger.warning("convert_edge not implemented")


def convert_page(G, node, processed_nodes, strategy, df_survey, df_choices, **kwargs):
    logger.warning("convert_page not implemented")


def convert_not_available(G, node, processed_nodes, strategy, df_survey, df_choices, **kwargs):
    logger.warning("convert_not_available not implemented")


def convert_quantity(G, node, processed_nodes, strategy, df_survey, df_choices, **kwargs):
    logger.warning("convert_quantity not implemented")


def convert_bridge(G, node, processed_nodes, strategy, df_survey, df_choices, **kwargs):
    logger.warning("convert_bridge not implemented")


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
}