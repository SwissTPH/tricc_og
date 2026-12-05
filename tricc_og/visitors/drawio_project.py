import logging
import re
import html2text
from tricc_og.models.base import (
    TriccBaseModel,
    TriccRefMixin,
    TriccSequence,
    to_scv_type,
    TriccReference,
    TriccStatic,
)
from tricc_og.models.operation import TriccOperator, TriccOperation

from tricc_og.models.tricc import TriccNodeType
from tricc_og.builders.utils import generate_id
from tricc_og.builders.cql_to_operation import transform_cql_to_operation
logger = logging.getLogger(__name__)
## Process edges


def process_nodes(project):
    for elm, data in project.graph.nodes(data=True):
        if elm.value_type == to_scv_type(TriccNodeType.select_yesno):
            get_yesno_options(project, elm)


def get_yesno_options(project, select_node):
    for k, v in {1: 'yes', 2: 'no'}.items():
        option = TriccBaseModel(
                code=v,
                system=select_node.get_name(),
                value_type=TriccRefMixin(
                    system="tricc_type",
                    code=str(TriccNodeType.select_option)
                ),
                label=project.get_keyword_trad(v),
                attributes={
                    "id": generate_id(),
                },
            )
        # FIXME attributtes
            
def process_yesno_edge(project, u, v, attrs):
    if 'label' in attrs:
        if attrs['label'] == project.get_keyword_trad('yes'):
            pass
    else:
        logger.error(f"edge between {u} and {v} in context {attrs['context']} does not have a label")


def process_factor_edge(activity, source, target, factor):
    factor = float(factor.replace(',', '.'))
    if factor != 1:
        calc_id = generate_id(f"calc_factor_{factor}")
        ref = TriccReference(source.get_name())
        op = TriccOperation(TriccOperator.MULTIPLIED, [ref, TriccStatic(factor)])
        calc = TriccBaseModel(
            id=calc_id,
            label=f"factor {factor}",
            value_type=to_scv_type(TriccNodeType.calculate),
            expression_reference=op,
            reference=[ref],
            activity=getattr(source, 'activity', None),
            group=getattr(source, 'group', None),
        )
        return calc
    return None


def process_condition_edge(project, activity, source, target, label_html_free):
    node_ref = f'"{source.get_name()}"'
    if "$this" in label_html_free:
        operation = parse_expression(project, activity, "", expression=label_html_free.replace("$this", node_ref))
    else:
        operation = parse_expression(project, activity, label_html_free, expression=node_ref)
    return operation

def _node_type_code(node):
    if isinstance(node, TriccSequence):
        return str(node.type) if node.type is not None else None
    display = getattr(node, "display_type", None)
    if display is not None and getattr(display, "code", None) is not None:
        return str(display.code)
    return None


def _is_exclusive_node(node):
    code = _node_type_code(node)
    return code in (str(TriccNodeType.exclusive), "not", "exclusive")


def process_exclusive_edge(activity, source, target, label):
    """Interpret a No/non edge as ISFALSE(source). Conditions live on edges in og."""
    if _is_exclusive_node(source) or _is_exclusive_node(target):
        logger.warning(
            f"Edge between {source.get_name()} and {target.get_name()} "
            f"with label '{label}' could not be interpreted: "
            "No after or before a exclusive/negate node"
        )
        return None
    return TriccOperation(TriccOperator.ISFALSE, [source])


def parse_expression(project,  activity, label=None, expression=None):
    if label and label.strip().startswith(('<', '>', '=', '!=', '<=', '>=')):
        expression = f"{expression} {label}"
    if expression:
        operation = transform_cql_to_operation(expression, label or activity)
        if isinstance(operation, TriccReference):
            if label or activity:
                # handle as in oo
                pass
            else:
                operation = TriccOperation(
                    operator=TriccOperator.ISTRUE,
                    reference=[operation],
                )
        return operation
    return None
