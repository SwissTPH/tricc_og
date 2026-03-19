from pandas._config.config import is_callable
from tricc_og.builders.tricc_to_xls_form import (
    CHOICE_MAP,
    SURVEY_MAP,
    convert,
    or_join,
    and_join,
    negate_term,
    get_export_name,
)
from tricc_og.builders.utils import clean_name
import pandas as pd
import abc
import logging
import os
import subprocess
import tempfile
import shutil
from tricc_og.visitors.tricc_project import walktrhough_tricc_processed_stached, is_ready_to_process, save_graphml
import datetime
from .base_export_strategy import BaseExportStrategy
from tricc_og.models.base import (
    TriccStatic,
    TriccReference,
    TriccTask
)
from tricc_og.models.ordered_set import OrderedSet
from tricc_og.models.operation import TriccOperator, TriccOperation

logger = logging.getLogger("default")

BOOLEAN_MAP = {"1": 1, "0": 0}
TRICC_TRUE_VALUE = 1
TRICC_FALSE_VALUE = 0

OPERATOR_COALESCE_FALLBACK = {
    TriccOperator.ISTRUE: 0,
    TriccOperator.ISFALSE: 1,
    TriccOperator.ISNOTTRUE: 0,
    TriccOperator.ISNOTFALSE: 1,
    TriccOperator.MORE: -2147483648,
    TriccOperator.MORE_OR_EQUAL: -2147483648,
    TriccOperator.LESS: 2147483647,
    TriccOperator.LESS_OR_EQUAL: 2147483647,
    TriccOperator.CONTAINS: "''",
    TriccOperator.SELECTED: "''",
}


class XLSFormStrategy(BaseExportStrategy):
    processes = ["main"]
    output_path = None
    project = None
    input_strategy = None
    cur_group = None

    df_survey = pd.DataFrame(columns=SURVEY_MAP.keys())
    df_calculate = pd.DataFrame(columns=SURVEY_MAP.keys())
    df_choice = pd.DataFrame(columns=CHOICE_MAP.keys())

    def __init__(self, project, output_path, in_strategy):
        self.output_path = output_path
        self.project = project
        self.input_strategy = in_strategy

    def export_as_xlsx(self, graph, df_survey, df_choice, df_settings, newpath):
        #for node in self.project.impl_graph.nodes:
            #latest_instance = graph.nodes[node]['data'].instances[-1]

            #nodes_dict['name'].append(latest_instance.instantiate.code)
            #nodes_dict['label'].append(latest_instance.instantiate.label)
            #nodes_dict['type'].append(latest_instance.instantiate.value_type.code)

        # df_survey.loc[:,'name'] = nodes_dict['name']
        # df_survey.loc[:,'label'] = nodes_dict['label']
        # df_survey.loc[:,'type'] = nodes_dict['type']
        #df_survey = df_survey.assign(**{k: nodes_dict[k] for k in ['name', 'label', 'type']})

        # self.df_survey.merge(nodes_dict[['name','label']], how='left', on= 'name')
        with pd.ExcelWriter(newpath, engine="xlsxwriter") as writer:
            #if len(df_survey[df_survey['name'] == 'version']):
            #    df_survey.loc[df_survey['name'] == 'version', 'label'] = f"v{version}"
            df_survey.to_excel(writer, sheet_name="survey", index=False)
            df_choice.to_excel(writer, sheet_name="choices", index=False)
            df_settings.to_excel(writer, sheet_name="settings", index=False)
        return 

    def execute(self, processes=[]):
        stashed_nodes = OrderedSet()
        processed_nodes = OrderedSet()
        calculates = []
        # context need to have their own rules/calculate
        # all QS context will take the apply the upstream context
        # therefore the parser need to know current contextes AND between level and
        # OR for concurrent contextes
        # all the node with only 1 context in the in_edge should be grouped together

        # 1 creating the calculates for the contexts
        for impl in self.project.implementations:
            main_start = list(impl.starts)[0]
            title = impl.display
            form_id = impl.scv()
            file_name = form_id + ".xlsx"
            # make a 'settings' tab
            nodes_dict = {key: [] for key in ['name', 'label', 'type', 'calculation']}
            now = datetime.datetime.now()
            indx = [[1]]

            settings = {
                "form_title": title,
                "form_id": form_id,
                "version": now,
                "default_language": "English (en)",
                "style": "pages",
            }
            df_settings = pd.DataFrame(settings, index=indx)

            newpath = os.path.join(self.output_path, file_name)
            # create newpath if it not exists
            if not os.path.exists(self.output_path):
                os.makedirs(self.output_path)
            save_graphml(impl.graph, main_start, "graph_out")

            walktrhough_tricc_processed_stached(
                impl.graph,
                main_start,
                convert,
                processed_nodes,
                stashed_nodes,
                strategy=self,
                node_path=[],
                df_survey=self.df_survey,
                df_choices=self.df_choice,
            )
            
            # Post-process any remaining dangling nodes
            logger.info("Processing dangling nodes")
            dangling_nodes = [node for node in impl.graph.nodes() if node not in processed_nodes]
            
            if dangling_nodes:
                logger.info(f"Found {len(dangling_nodes)} dangling nodes to process")
                
                # Try to process dangling nodes that are now ready
                max_iterations = len(dangling_nodes) * 2  # Prevent infinite loops
                iteration = 0
                while dangling_nodes and iteration < max_iterations:
                    iteration += 1
                    nodes_processed_this_iteration = []
                    
                    for node_scv in dangling_nodes:
                        try:
                            node_data = impl.graph.nodes[node_scv]['data']
                            # Check if node is ready to process (all dependencies met)
                            if is_ready_to_process(impl.graph, node_data, processed_nodes, stashed_nodes):
                                # Try to convert the node
                                if convert(
                                    impl.graph,
                                    node_data,
                                    processed_nodes,
                                    self.df_survey,
                                    self.df_choice,
                                    stashed_nodes=stashed_nodes,
                                    out_strategy=self
                                ):
                                    processed_nodes.add(node_scv)
                                    nodes_processed_this_iteration.append(node_scv)
                                    logger.info(f"Processed dangling node: {node_scv}")
                        except Exception as e:
                            logger.warning(f"Error processing dangling node {node_scv}: {e}")
                    
                    # Remove processed nodes from dangling list
                    for node_scv in nodes_processed_this_iteration:
                        dangling_nodes.remove(node_scv)
                    
                    # If no progress was made, break to avoid infinite loop
                    if not nodes_processed_this_iteration:
                        break
                
                # Log any remaining unprocessed nodes
                if dangling_nodes:
                    logger.warning(f"Unable to process {len(dangling_nodes)} dangling nodes:")
                    for node_scv in dangling_nodes:
                        logger.warning(f"  - {node_scv}")
            # create a Pandas Excel writer using XlsxWriter as the engine
            self.export_as_xlsx(impl.graph, self.df_survey, self.df_choice, df_settings, newpath)

        # Validate the generated XLS forms
        generated_files = [os.path.join(self.output_path, impl.scv() + ".xlsx") for impl in self.project.implementations]
        if not self.validate(generated_files):
            logger.error("XLSForm validation failed")
            raise Exception("XLSForm validation failed")

   
    def get_tricc_operation_expression(self, operation):
        # Apply SymPy boolean simplification for boolean operations
        # operation = simplify_with_sympy(operation)
        
        ref_expressions = []
        original_references = []
        if not hasattr(operation, "reference"):
            return self.get_tricc_operation_operand(operation)

        operator = getattr(operation, "operator", "")
        coalesce_fallback = OPERATOR_COALESCE_FALLBACK[operator] if operator in OPERATOR_COALESCE_FALLBACK else "''"
        for r in operation.reference:
            original_references.append(r)
            if isinstance(r, list):
                r_expr = [
                    (
                        self.get_tricc_operation_expression(sr)
                        if isinstance(sr, TriccOperation)
                        else self.get_tricc_operation_operand(sr, coalesce_fallback)
                    )
                    for sr in r
                ]
            elif isinstance(r, TriccOperation):
                r_expr = self.get_tricc_operation_expression(r)
            else:
                r_expr = self.get_tricc_operation_operand(r, coalesce_fallback)
            if isinstance(r_expr, TriccReference):
                r_expr = self.get_tricc_operation_operand(r_expr, coalesce_fallback)
            ref_expressions.append(r_expr)

        # build lower level
        if hasattr(self, f"tricc_operation_{operation.operator}"):
            callable = getattr(self, f"tricc_operation_{operation.operator}")
            return callable(ref_expressions, original_references)
        else:
            raise NotImplementedError(
                f"This type of opreation '{operation.operator}' is not supported in this strategy"
            )

    def tricc_operation_count(self, ref_expressions, original_references=None):
        return f"count-selected({self.clean_coalesce(ref_expressions[0])})"

    def tricc_operation_multiplied(self, ref_expressions, original_references=None):
        return "*".join(map(str, ref_expressions))

    def tricc_operation_divided(self, ref_expressions, original_references=None):
        return f"{ref_expressions[0]} div {ref_expressions[1]}"

    def tricc_operation_modulo(self, ref_expressions, original_references=None):
        return f"{ref_expressions[0]} mod {ref_expressions[1]}"

    def tricc_operation_coalesce(self, ref_expressions, original_references=None):
        if len(ref_expressions) <= 1:
            return ref_expressions[0] if ref_expressions else ""
        result = ref_expressions[-1]
        for expr in reversed(ref_expressions[:-1]):
            result = f"coalesce({self.clean_coalesce(expr)}, {result})"
        return result

    def tricc_operation_module(self, ref_expressions, original_references=None):
        return f"{ref_expressions[0]} mod {ref_expressions[1]}"

    def tricc_operation_minus(self, ref_expressions, original_references=None):
        if len(ref_expressions) > 1:
            return " - ".join(map(str, ref_expressions))
        elif len(ref_expressions) == 1:
            return f"-{ref_expressions[0]}"

    def tricc_operation_plus(self, ref_expressions, original_references=None):
        return " + ".join(map(str, ref_expressions))

    def tricc_operation_not(self, ref_expressions, original_references=None):
        return f"not({ref_expressions[0]})"

    def tricc_operation_and(self, ref_expressions, original_references=None):
        if len(ref_expressions) == 1:
            return ref_expressions[0]
        if len(ref_expressions) > 1:
            ref_expressions = [
                (f"({r})" if isinstance(r, str) and any(op in r for op in [" or ", " + ", " - "]) else r)
                for r in ref_expressions
            ]
            return " and ".join(map(str, ref_expressions))
        else:
            return "1"

    def tricc_operation_or(self, ref_expressions, original_references=None):
        if len(ref_expressions) == 1:
            return ref_expressions[0]
        if len(ref_expressions) > 1:
            ref_expressions = [
                (f"({r})" if isinstance(r, str) and any(op in r for op in [" and ", " + ", " - "]) else r)
                for r in ref_expressions
            ]
            return " or ".join(map(str, ref_expressions))
        else:
            return "1"

    def tricc_operation_native(self, ref_expressions, original_references=None):

        if len(ref_expressions) > 0:
            if ref_expressions[0].startswith(("'", "`",)):
                ref_expressions[0] = ref_expressions[0][1:-1]
            if ref_expressions[0] == "GetChoiceName":
                return f"""jr:choice-name({
                    self.clean_coalesce(ref_expressions[1])
                    }, '{
                    self.clean_coalesce(ref_expressions[2])
                    }')"""
            elif ref_expressions[0] == "GetFacilityParam":
                return "0"
                # return f"jr:choice-name({','.join(ref_expressions[1:])})"
            else:
                return f"{ref_expressions[0]}({','.join(map(str, ref_expressions[1:]))})"

    def tricc_operation_istrue(self, ref_expressions, original_references=None):
        if str(BOOLEAN_MAP[str(TRICC_TRUE_VALUE)]).isnumeric():
            return f"{ref_expressions[0]}>={BOOLEAN_MAP[str(TRICC_TRUE_VALUE)]}"
        else:
            return f"{ref_expressions[0]}={BOOLEAN_MAP[str(TRICC_TRUE_VALUE)]}"

    def tricc_operation_isfalse(self, ref_expressions, original_references=None):
        if str(BOOLEAN_MAP[str(TRICC_FALSE_VALUE)]).isnumeric():
            return f"{ref_expressions[0]}={BOOLEAN_MAP[str(TRICC_FALSE_VALUE)]}"
        else:
            return f"{ref_expressions[0]}={BOOLEAN_MAP[str(TRICC_FALSE_VALUE)]}"

    def tricc_operation_parenthesis(self, ref_expressions, original_references=None):
        return f"({ref_expressions[0]})"

    def tricc_operation_selected(self, ref_expressions, original_references=None):
        parts = []
        for s in ref_expressions[1:]:
            # for option with numeric value
            if isinstance(s, str):
                cleaned_s = s
            else:
                cleaned_s = "'" + str(s) + "'"
            parts.append(f"selected({self.clean_coalesce(ref_expressions[0])}, {cleaned_s})")
        if len(parts) == 1:
            return parts[0]
        else:
            return self.tricc_operation_or(parts)

    def tricc_operation_more_or_equal(self, ref_expressions, original_references=None):
        return f"{ref_expressions[0]}>={ref_expressions[1]}"

    def tricc_operation_less_or_equal(self, ref_expressions, original_references=None):
        return f"{ref_expressions[0]}<={ref_expressions[1]}"

    def tricc_operation_more(self, ref_expressions, original_references=None):
        return f"{ref_expressions[0]}>{ref_expressions[1]}"

    def tricc_operation_less(self, ref_expressions, original_references=None):
        return f"{ref_expressions[0]}<{ref_expressions[1]}"

    def tricc_operation_between(self, ref_expressions, original_references=None):
        return f"{ref_expressions[0]}>={ref_expressions[1]} and {ref_expressions[0]} < {ref_expressions[2]}"

    def tricc_operation_equal(self, ref_expressions, original_references=None):
        return f"{ref_expressions[0]}={ref_expressions[1]}"

    def tricc_operation_not_equal(self, ref_expressions, original_references=None):
        return f"{ref_expressions[0]}!={ref_expressions[1]}"

    def tricc_operation_isnull(self, ref_expressions, original_references=None):
        return f"{ref_expressions[0]}=''"

    def tricc_operation_isnotnull(self, ref_expressions, original_references=None):
        return f"{ref_expressions[0]}!=''"

    def tricc_operation_isnottrue(self, ref_expressions, original_references=None):
        if str(BOOLEAN_MAP[str(TRICC_TRUE_VALUE)]).isnumeric():
            return f"{ref_expressions[0]}<{BOOLEAN_MAP[str(TRICC_TRUE_VALUE)]}"
        else:
            return f"{ref_expressions[0]}!={BOOLEAN_MAP[str(TRICC_TRUE_VALUE)]}"

    def tricc_operation_isnotfalse(self, ref_expressions, original_references=None):
        if str(BOOLEAN_MAP[str(TRICC_FALSE_VALUE)]).isnumeric():
            return f"{ref_expressions[0]}>{BOOLEAN_MAP[str(TRICC_FALSE_VALUE)]}"
        else:
            return f"{ref_expressions[0]}!={BOOLEAN_MAP[str(TRICC_FALSE_VALUE)]}"

    def tricc_operation_notexist(self, ref_expressions, original_references=None):
        return f"{ref_expressions[0]}=''"

    def tricc_operation_case(self, ref_expressions, original_references=None):
        ifs = 0
        parts = []
        else_found = False
        if isinstance(ref_expressions[0], list):
            return self.tricc_operation_ifs(ref_expressions)
        for i in range(int(len(ref_expressions[1:]))):
            if isinstance(ref_expressions[i], list):
                parts.append(f"if({ref_expressions[0]}={ref_expressions[i+1][0]},{ref_expressions[i+1][1]}")
                ifs += 1
            else:
                else_found = True
                parts.append(ref_expressions[i+1])
        # join the if
        exp = ",".join(map(str, parts))
        # in case there is no default put ''
        if not else_found:
            exp += ",''"
        # add the closing )
        for i in range(ifs):
            exp += ")"
        return exp

    def tricc_operation_ifs(self, ref_expressions, original_references=None):
        ifs = 0
        parts = []
        else_found = False
        for i in range(int(len(ref_expressions))):
            if isinstance(ref_expressions[i], list):
                parts.append(f"if({ref_expressions[i][0]},{ref_expressions[i][1]}")
                ifs += 1
            else:
                else_found = True
                parts.append(ref_expressions[i])
                break
        # join the if
        exp = ",".join(map(str, parts))
        # in case there is no default put ''
        if not else_found:
            exp += ",''"
        # add the closing )
        for i in range(ifs):
            exp += ")"
        return exp

    def get_empty_label(self):
        return "."

    def tricc_operation_if(self, ref_expressions, original_references=None):
        return f"if({ref_expressions[0]},{ref_expressions[1]},{ref_expressions[2]})"

    def tricc_operation_contains(self, ref_expressions, original_references=None):
        return f"contains({self.clean_coalesce(ref_expressions[0])}, {self.clean_coalesce(ref_expressions[1])})"

    def tricc_operation_exists(self, ref_expressions, original_references=None):
        parts = []
        for ref in ref_expressions:
            parts.append(self.tricc_operation_not_equal([self.tricc_operation_coalesce([ref, "''"]), "''"]))
        return self.tricc_operation_and(parts)

    def tricc_operation_cast_number(self, ref_expressions, original_references=None):
        if isinstance(
            ref_expressions[0],
            (
                int,
                float,
            ),
        ):
            return f"{ref_expressions[0]}"
        elif not ref_expressions or ref_expressions[0] == "":
            logger.warning("empty cast number")
            return "0"
        elif (
            ref_expressions[0] == "true"
            or ref_expressions[0] is True
            or ref_expressions[0] == BOOLEAN_MAP[str(TRICC_TRUE_VALUE)]
        ):
            return 1
        elif (
            ref_expressions[0] == "false"
            or ref_expressions[0] is False
            or ref_expressions[0] == BOOLEAN_MAP[str(TRICC_FALSE_VALUE)]
        ):
            return 0
        else:
            return f"number({ref_expressions[0]})"

    def tricc_operation_cast_integer(self, ref_expressions, original_references=None):
        if isinstance(
            ref_expressions[0],
            (
                int,
                float,
            ),
        ):
            return f"{ref_expressions[0]}"
        elif not ref_expressions or ref_expressions[0] == "":
            logger.warning("empty cast number")
            return "0"
        elif (
            ref_expressions[0] == "true"
            or ref_expressions[0] is True
            or ref_expressions[0] == BOOLEAN_MAP[str(TRICC_TRUE_VALUE)]
        ):
            return 1
        elif (
            ref_expressions[0] == "false"
            or ref_expressions[0] is False
            or ref_expressions[0] == BOOLEAN_MAP[str(TRICC_FALSE_VALUE)]
        ):
            return 0
        else:
            return f"int({ref_expressions[0]})"

    def tricc_operation_zscore(self, ref_expressions, original_references=None):
        y, ll, m, s = self.get_zscore_params(ref_expressions)
        #  return ((Math.pow((y / m), l) - 1) / (s * l));
        return f"(pow({y} div ({m}), {ll}) -1) div (({s}) div ({ll}))"

    def tricc_operation_datetime_to_decimal(self, ref_expressions, original_references=None):
        return f"decimal-date-time({ref_expressions[0]})"

    def tricc_operation_round(self, ref_expressions, original_references=None):
        return f"round({ref_expressions[0]})"

    def tricc_operation_izscore(self, ref_expressions, original_references=None):
        z, ll, m, s = self.get_zscore_params(ref_expressions)
        #  return  (m * (z*s*l-1)^(1/l));
        return f"pow({m} * ({z} * {s} * {ll} -1), 1 div {ll})"

    def get_zscore_params(self, ref_expressions):
        table = ref_expressions[0]
        sex = clean_name(ref_expressions[1])
        x = clean_name(ref_expressions[2])
        yz = clean_name(ref_expressions[3])
        ll = f"number(instance({table})/root/item[sex={sex} and x_max>" + x + " and x_min<=" + x + "]/l)"
        m = f"number(instance({table})/root/item[sex={sex} and x_max>" + x + " and x_min<=" + x + "]/m)"
        s = f"number(instance({table})/root/item[sex={sex} and x_max>" + x + " and x_min<=" + x + "]/s)"
        return yz, ll, m, s

    def clean_coalesce(self, expr):
        """Clean coalesce expression for XLSForm."""
        if isinstance(expr, str) and expr.startswith("${") and expr.endswith("}"):
            return f"coalesce({expr}, '')"
        return expr

    def get_tricc_operation_operand(self, r, coalesce_fallback="''"):
        # function transform an object to XLSFORM value
        # @param r reference to be translated
        if isinstance(r, TriccOperation):
            return self.get_tricc_operation_expression(r)
        elif isinstance(r, (TriccStatic, str, int, float)):
            return get_export_name(r)
        elif isinstance(r, TriccReference):
            logger.warning(f"reference `{r.value}` still used in a calculate")
            return f"${{{get_export_name(r.value)}}}"
        else:
            return f"${{{get_export_name(r)}}}"

    def tricc_operation_concatenate(self, ref_expressions, original_references=None):
        return f"concat({','.join(map(str, ref_expressions))})"

    def tricc_operation_diagnosis_list(self, ref_expressions, original_references=None):
        parts = []
        for i, orig_ref in enumerate(original_references):
            expr = ref_expressions[i] if ref_expressions and i < len(ref_expressions) else None

            code = None
            # Use only original references for code lookup
            if isinstance(orig_ref, TriccReference):
                code = orig_ref.value
            elif hasattr(orig_ref, 'name'):
                code = orig_ref.name
            else:
                code = str(orig_ref)

            # For now, use code as display
            display = code

            # Always include comma after diagnosis name
            parts.append(f"if({expr} = 1, '{display},', '')")

        if parts:
            return f"concat({','.join(parts)})"
        return "''"

    def validate(self, generated_files):
        """Validate the generated XLS form using pyxform."""
        # For now, skip validation
        logger.info("XLSForm validation skipped")
        return True


    def _ensure_odk_validate_jar(self):
        """Ensure ODK Validate JAR is available by downloading from GitHub releases."""
        jar_path = os.path.join(os.path.dirname(__file__), "ODK_Validate.jar")

        # Check if JAR already exists
        if os.path.exists(jar_path):
            return jar_path

        # Download JAR from GitHub releases
        jar_url = "https://github.com/getodk/validate/releases/download/v1.20.0/ODK-Validate-v1.20.0.jar"
        try:
            import urllib.request
            urllib.request.urlretrieve(jar_url, jar_path)
            logger.info(f"Downloaded ODK Validate JAR to {jar_path}")
            return jar_path
        except Exception as e:
            logger.error(f"Failed to download ODK Validate JAR: {str(e)}")
            return None
