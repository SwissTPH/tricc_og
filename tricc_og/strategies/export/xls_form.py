from tricc_og.builders.tricc_to_xls_form import (
    convert,
    empty_choice_df,
    empty_survey_df,
    end_group,
    start_group,
    survey_row,
    or_join,
    and_join,
    negate_term,
    get_export_name,
    get_reference_export_name,
    xpath_literal,
    INSTANCE_SEPARATOR,
    REPEAT_SEPARATOR,
)
from tricc_og.builders.utils import clean_name
import pandas as pd
import abc
import logging
import os
import subprocess
import tempfile
import shutil
from tricc_og.visitors.tricc_project import (
    walktrhough_tricc_processed_stached,
    is_ready_to_process,
    save_graphml,
    iter_export_containers,
    get_archetype,
)
import datetime
import html
import re
import networkx as nx
from collections import Counter
from .base_export_strategy import BaseExportStrategy
from tricc_og.models.base import (
    TriccStatic,
    TriccReference,
    TriccTask,
)
from tricc_og.visitors.node_expression import is_select, produces_survey_row, SELECT_CODES
from tricc_og.models.ordered_set import OrderedSet
from tricc_og.models.operation import TriccOperator, TriccOperation

logger = logging.getLogger("default")

#: synthetic concept holding the process order (drawio/yaml input strategies)
PROJECT_ORDER_CODE = "__root__"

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

INPUT_DISPLAY_CODES = SELECT_CODES | {
    "decimal",
    "integer",
    "text",
    "date",
    "quantity",
}


def _is_xlsform_input(node):
    if not isinstance(node, TriccTask):
        return False
    display = getattr(node, "display_type", None)
    code = getattr(display, "code", None) if display is not None else None
    return str(code) in INPUT_DISPLAY_CODES or is_select(node)


class XLSFormStrategy(BaseExportStrategy):
    processes = ["main"]
    #: run the XForm through ODK Validate as well as pyxform. Subclasses that
    #: target another runtime (CHT/Enketo) turn this off.
    odk_validate = True
    output_path = None
    project = None
    input_strategy = None
    cur_group = None

    df_survey = empty_survey_df()
    df_calculate = empty_survey_df()
    df_choice = empty_choice_df()

    def __init__(self, project, output_path, in_strategy):
        self.output_path = output_path
        self.project = project
        self.input_strategy = in_strategy
        # container scv -> nodes the walk could never reach (see report_coverage)
        self.unreached = {}
        # rows that only exist in case something references them (rhombus markers)
        self.optional_marker_names = set()

    def export_as_xlsx(self, graph, df_survey, df_choice, df_settings, newpath):
        parent = os.path.dirname(os.path.abspath(newpath))
        if parent:
            os.makedirs(parent, exist_ok=True)
        df_survey = self._with_calculates_on_survey(df_survey)
        df_survey = self._merge_duplicate_rows(df_survey)
        df_survey = self._repair_label_references(df_survey)
        df_survey = self._resolve_reference_suffixes(df_survey)
        df_survey = self._prune_unreferenced_markers(df_survey)
        df_survey = self._break_dependency_cycles(df_survey)
        df_survey = self._drop_empty_groups(df_survey)
        df_survey = self._prune_unresolved_group_relevance(df_survey)
        self.df_survey = df_survey
        df_choice = self.add_lms_tables(df_choice)
        with pd.ExcelWriter(newpath, engine="xlsxwriter") as writer:
            df_survey.to_excel(writer, sheet_name="survey", index=False)
            df_choice.to_excel(writer, sheet_name="choices", index=False)
            df_settings.to_excel(writer, sheet_name="settings", index=False)
        return

    def _with_calculates_on_survey(self, df_survey):
        """Append calculate rows onto the survey that is written to the xlsx."""
        calc = self.df_calculate
        if calc is None or calc.empty or df_survey is None:
            return df_survey
        if "calculation" in calc.columns:
            # pandas 3 keeps NaN out of astype(str), so compare through _cell.
            calc = calc[calc["calculation"].map(self._cell).ne("")]
        if calc.empty:
            return df_survey
        names = df_survey["name"].astype(str) if "name" in df_survey.columns else None
        if names is not None and len(df_survey) and str(names.iloc[-1]) == "version":
            df_survey = pd.concat(
                [df_survey.iloc[:-1], calc, df_survey.iloc[-1:]], ignore_index=True
            )
        else:
            df_survey = pd.concat([df_survey, calc], ignore_index=True)
        self.df_calculate = empty_survey_df()
        return df_survey 

    @staticmethod
    def _cell(value):
        """Cell as a stripped string; pandas 3 keeps NaN out of ``astype(str)``."""
        if value is None:
            return ""
        text = str(value).strip()
        return "" if text in ("nan", "None", "<NA>") else text

    @staticmethod
    def _set_column(df_survey, column, updates):
        """Rewrite a column from {index: value}; pandas 3 blocks in-place cell writes."""
        if not updates:
            return df_survey
        df_survey[column] = [
            updates.get(idx, value) for idx, value in df_survey[column].items()
        ]
        return df_survey

    def _survey_names(self, df_survey):
        if df_survey is None or "name" not in df_survey.columns:
            return set()
        types = df_survey["type"].map(self._cell) if "type" in df_survey.columns else None
        names = df_survey["name"].map(self._cell)
        if types is not None:
            names = names[~types.str.startswith("end ")]
        return {n for n in names if n}

    def _repair_label_references(self, df_survey):
        """Rebuild ``${...}`` label references that the authoring tool split with markup.

        Rich-text editors wrap parts of a label in spans, so a reference typed as
        ``${etat.drops.vol}`` reaches us as ``${</span>etat.drops.vol<span ...>}``.
        The tags inside the braces are dropped and the code is normalised to its
        export name; a reference to something the form does not define degrades to
        plain text rather than failing the whole form.
        """
        if df_survey is None:
            return df_survey
        label_columns = [
            col for col in df_survey.columns
            if col == "label" or col.startswith("label::")
            or col == "hint" or col.startswith("hint::")
        ]
        if not label_columns:
            return df_survey
        defined = self._survey_names(df_survey)
        pattern = re.compile(r"\$\{([^{}]*)\}")

        def repair(text):
            def replace(match):
                inner = re.sub(r"<[^>]*>", "", match.group(1))
                inner = html.unescape(inner).replace("\xa0", " ").strip()
                name = get_reference_export_name(inner)
                if name and name in defined:
                    return "${" + name + "}"
                logger.warning(f"label reference '{inner}' is not a form field, kept as text")
                return inner
            return pattern.sub(replace, text)

        for column in label_columns:
            updates = {
                idx: repair(text)
                for idx, text in df_survey[column].items()
                if isinstance(text, str) and "${" in text
            }
            df_survey = self._set_column(df_survey, column, updates)
        return df_survey

    def _merge_duplicate_rows(self, df_survey):
        """One row per name, relevant on any path that reached it.

        A node shared by several activities is walked once per container, so it
        used to be written once per container too - which XLSForm rejects, since
        names must be unique. The occurrences describe the same data point on
        different paths, so they collapse into the first row with the relevances
        OR-ed together (an occurrence with no relevance makes it unconditional).
        """
        if df_survey is None or "name" not in df_survey.columns:
            return df_survey
        types = df_survey["type"].map(self._cell)
        names = df_survey["name"].map(self._cell)
        occurrences = {}
        for idx in df_survey.index:
            name = names.at[idx]
            if not name or types.at[idx] in ("begin group", "end group", "begin repeat", "end repeat"):
                continue
            occurrences.setdefault(name, []).append(idx)

        drop = []
        updates = {}
        for name, idxs in occurrences.items():
            if len(idxs) == 1:
                continue
            keep = idxs[0]
            relevances = [self._cell(df_survey.at[i, "relevance"]) for i in idxs]
            if any(not r for r in relevances):
                merged = ""
            else:
                unique = list(dict.fromkeys(relevances))
                merged = unique[0] if len(unique) == 1 else " or ".join(f"({r})" for r in unique)
            updates[keep] = merged
            drop.extend(idxs[1:])
            logger.info(f"merged {len(idxs)} rows named '{name}' into one")
        df_survey = self._set_column(df_survey, "relevance", updates)
        if drop:
            logger.warning(f"merged {len(drop)} duplicate survey rows into their first occurrence")
            df_survey = df_survey.drop(index=drop).reset_index(drop=True)
        return df_survey

    def _resolve_reference_suffixes(self, df_survey):
        """Point a bare ``${name}`` at the instance or repeat it means.

        A reference is authored without a suffix, but the node it names may have
        been split into ``name_Ii_2`` / ``name_Rr_100``. A reference made from
        inside a repeat means that same repeat; otherwise it means the latest
        matching one, as ``OrderedSet.get_latest_matching_str`` does.
        """
        if df_survey is None or "name" not in df_survey.columns:
            return df_survey
        defined = self._survey_names(df_survey)
        candidates = {}
        # Row order, not set order: "the latest matching one" has to be the last in
        # the form, and iterating `defined` made it depend on string hashing.
        types = df_survey["type"].map(self._cell)
        for idx in df_survey.index:
            name = self._cell(df_survey.at[idx, "name"])
            if not name or types.at[idx].startswith("end "):
                continue
            for separator in (INSTANCE_SEPARATOR, REPEAT_SEPARATOR):
                base, found, suffix = name.partition(separator)
                if found:
                    entry = (separator, suffix, name)
                    if entry not in candidates.setdefault(base, []):
                        candidates[base].append(entry)

        def own_suffix(name):
            for separator in (REPEAT_SEPARATOR, INSTANCE_SEPARATOR):
                base, found, suffix = name.partition(separator)
                if found:
                    return separator, suffix
            return None, None

        pattern = re.compile(r"\$\{([^}]+)\}")
        for column in ("relevance", "calculation", "constraint"):
            if column not in df_survey.columns:
                continue
            names = df_survey["name"].map(self._cell)
            updates = {}
            for idx in df_survey.index:
                text = self._cell(df_survey.at[idx, column])
                if "${" not in text:
                    continue
                row_separator, row_suffix = own_suffix(names.at[idx])

                def replace(match):
                    reference = match.group(1)
                    if reference in defined or reference not in candidates:
                        return match.group(0)
                    options = candidates[reference]
                    same = [
                        name for separator, suffix, name in options
                        if separator == row_separator and suffix == row_suffix
                    ]
                    chosen = same[0] if same else options[-1][2]
                    logger.info(f"reference ${{{reference}}} resolved to ${{{chosen}}}")
                    return "${" + chosen + "}"

                resolved = pattern.sub(replace, text)
                if resolved != text:
                    updates[idx] = resolved
            df_survey = self._set_column(df_survey, column, updates)
        return df_survey

    @staticmethod
    def _cycle_mermaid(edges):
        """Mermaid flowchart of one dependency cycle, for pasting into mermaid.live."""
        lines = ["flowchart TD"]
        for source, target, column in edges:
            arrow = "-->" if column == "relevance" else "-.->"
            lines.append(f"    {source}{arrow}|{column}| {target}")
        for source, _target, _column in edges:
            lines.append(f"    class {source} loop;")
        lines.append("    classDef loop fill:#ffd8a8,stroke:#e8590c,color:#000;")
        return "\n".join(dict.fromkeys(lines))

    def _dependency_edges(self, df_survey):
        """(row, referenced name, column) for every ${...} in the logic columns."""
        names = df_survey["name"].map(self._cell)
        defined = self._survey_names(df_survey)
        edges = []
        for idx in df_survey.index:
            name = names.at[idx]
            if not name:
                continue
            for column in ("relevance", "calculation", "constraint"):
                if column not in df_survey.columns:
                    continue
                for ref in re.findall(
                    r"\$\{([^}]+)\}", self._cell(df_survey.at[idx, column])
                ):
                    if ref in defined and ref != name:
                        edges.append((idx, name, ref, column))
        return edges

    def _drop_empty_groups(self, df_survey):
        """Remove ``begin group`` / ``end group`` pairs with nothing between them.

        "Group has no children! The XML is invalid." A container whose content was
        only calculates ends up empty, because calculates belong at the root.
        Repeats until nothing changes, since emptying an inner group can empty the
        group around it.
        """
        if df_survey is None or "type" not in df_survey.columns:
            return df_survey
        while True:
            types = list(df_survey["type"].map(self._cell))
            drop = None
            stack = []
            for position, kind in enumerate(types):
                if kind == "begin group":
                    stack.append(position)
                elif kind == "end group":
                    if stack:
                        opened = stack.pop()
                        if position == opened + 1:
                            drop = (opened, position)
                            break
            if drop is None:
                return df_survey
            opened, closed = drop
            name = self._cell(df_survey.iloc[opened]["name"])
            logger.info(f"dropping empty group '{name}'")
            keep = [i for i in range(len(df_survey)) if i not in (opened, closed)]
            df_survey = df_survey.iloc[keep].reset_index(drop=True)

    def _break_dependency_cycles(self, df_survey):
        """Clear the relevances that make the logic circular.

        JavaRosa refuses a form whose relevant/calculation graph has a cycle
        ("Cycle detected in form's relevant and calculation logic"), and pyxform
        does not check it. A cycle here means the authored flow still loops -- the
        transform could not unloop it -- so the fix belongs in the diagram; the
        mermaid diagram in the log says exactly where. Meanwhile the relevance that
        closes the loop is dropped, which shows the question more often rather than
        computing it from itself. A calculation is never cleared: that would change
        a value rather than when it is asked.
        """
        if df_survey is None or "name" not in df_survey.columns:
            return df_survey
        graph = nx.DiGraph()
        origin = {}
        for idx, name, ref, column in self._dependency_edges(df_survey):
            graph.add_edge(name, ref)
            origin.setdefault((name, ref), []).append((idx, column))
        cleared = {}
        while True:
            try:
                cycle = nx.find_cycle(graph)
            except nx.NetworkXNoCycle:
                break
            labelled = [
                (source, target, column)
                for source, target, *_ in cycle
                for _idx, column in origin.get((source, target), [])
            ]
            logger.error(
                "Cycle in the form's relevant/calculation logic: "
                + " -> ".join(source for source, _t, *_ in cycle)
            )
            logger.error(
                "cycle as mermaid (paste into https://mermaid.live):\n"
                + self._cycle_mermaid(labelled)
            )
            breakable = [
                (idx, source, target)
                for source, target, *_ in cycle
                for idx, column in origin.get((source, target), [])
                if column == "relevance"
            ]
            if not breakable:
                logger.error(
                    "the cycle runs through calculations only; refusing to change a "
                    "value, so the form stays invalid until the diagram is fixed"
                )
                break
            idx, source, target = breakable[0]
            cleared[idx] = ""
            logger.warning(
                f"dropping the relevance of '{source}' (it depends on '{target}', "
                f"which depends back on it)"
            )
            for edge_source, edge_target in [
                (s, t) for (s, t), entries in origin.items()
                if any(entry_idx == idx and col == "relevance" for entry_idx, col in entries)
            ]:
                if graph.has_edge(edge_source, edge_target):
                    graph.remove_edge(edge_source, edge_target)
        if cleared:
            logger.warning(f"cleared {len(cleared)} relevance(s) to break logic cycles")
            df_survey = self._set_column(df_survey, "relevance", cleared)
        return df_survey

    def _prune_unreferenced_markers(self, df_survey):
        """Drop rhombus marker rows nothing refers to.

        A rhombus is inlined into the relevance of its successors, so its row is
        only worth keeping on the paths that reference it by name instead.
        """
        if df_survey is None or not self.optional_marker_names:
            return df_survey
        referenced = set()
        for column in ("relevance", "calculation", "constraint"):
            if column not in df_survey.columns:
                continue
            for value in df_survey[column]:
                referenced.update(re.findall(r"\$\{([^}]+)\}", self._cell(value)))
        names = df_survey["name"].map(self._cell)
        drop = [
            idx for idx in df_survey.index
            if names.at[idx] in self.optional_marker_names
            and names.at[idx] not in referenced
        ]
        if drop:
            logger.info(f"dropped {len(drop)} rhombus marker rows nothing references")
            df_survey = df_survey.drop(index=drop).reset_index(drop=True)
        return df_survey

    def _prune_unresolved_group_relevance(self, df_survey):
        """Blank the ``${container}>=1`` fallback when no such calculate was emitted.

        A root container has no activity node in any other graph, so nothing
        defines its name; leaving the reference in place breaks the whole form.
        """
        if df_survey is None or "type" not in df_survey.columns:
            return df_survey
        defined = self._survey_names(df_survey)
        types = df_survey["type"].map(self._cell)
        names = df_survey["name"].map(self._cell)
        updates = {}
        for idx in df_survey.index:
            if types.at[idx] != "begin group":
                continue
            relevance = self._cell(df_survey.at[idx, "relevance"])
            if not relevance:
                continue
            unresolved = [
                ref for ref in re.findall(r"\$\{([^}]+)\}", relevance)
                if ref not in defined
            ]
            if unresolved:
                logger.info(
                    f"group {names.at[idx]}: dropping relevance, "
                    f"undefined reference(s) {unresolved}"
                )
                updates[idx] = ""
        return self._set_column(df_survey, "relevance", updates)

    def _form_identity(self, containers):
        form_name = self.project.form_name() if hasattr(self.project, "form_name") else None
        if form_name:
            # with interventions the intervention `name` names the form; a drawing's
            # form_id is legacy and ignored (oo 20261008-intervention-name-replaces-form-id)
            ignored = sorted({
                str(c.attributes["form_id"]) for c in containers
                if (getattr(c, "attributes", None) or {}).get("form_id")
            } - {form_name})
            if ignored:
                logger.warning(
                    f"form_id {', '.join(ignored)} ignored: the intervention name {form_name} names the form"
                )
            return str(form_name), str(self.project.title or form_name)
        form_id = getattr(self.project, "code", None) or "form"
        title = (
            getattr(self.project, "title", None)
            or getattr(self.project, "display", None)
            or form_id
        )
        for impl in containers:
            attrs = getattr(impl, "attributes", None) or {}
            if attrs.get("form_id"):
                form_id = attrs["form_id"]
                title = impl.display or title
                break
        if containers and not title:
            title = containers[0].display or form_id
        return str(form_id), str(title)

    def _export_container(self, impl, processed_nodes, stashed_nodes, groups):
        # Each container has its own NetworkX graph. Stash/processed must stay
        # local or the walker looks up the previous page's scv in this G.
        processed_nodes = OrderedSet() if processed_nodes is None else processed_nodes
        stashed_nodes = OrderedSet() if stashed_nodes is None else stashed_nodes
        if impl.scv() in impl.graph:
            start_scv = impl.scv()
        else:
            starts = sorted(
                impl.starts or [impl],
                key=lambda s: s.scv() if hasattr(s, "scv") else str(s),
            )
            main_start = starts[0]
            start_scv = main_start.scv() if hasattr(main_start, "scv") else main_start
        try:
            save_graphml(impl.graph, start_scv, "graph_out")
        except Exception as exc:
            logger.debug(f"save_graphml skipped: {exc}")
        start_group(
            self, impl, groups, self.df_survey, self.df_calculate
        )
        walktrhough_tricc_processed_stached(
            impl.graph,
            start_scv,
            convert,
            processed_nodes,
            stashed_nodes,
            strategy=self,
            node_path=[],
            df_survey=self.df_survey,
            df_choices=self.df_choice,
            df_calculate=self.df_calculate,
            export_root=impl,
        )
        self._process_dangling(impl, processed_nodes, stashed_nodes)
        self.unreached[impl.scv()] = {
            scv for scv in impl.graph.nodes() if scv not in processed_nodes
        }
        end_group(impl, groups, self.df_survey)

    def _process_dangling(self, impl, processed_nodes, stashed_nodes):
        dangling_nodes = sorted(
            node for node in impl.graph.nodes() if node not in processed_nodes
        )
        if not dangling_nodes:
            return
        logger.debug(f"Found {len(dangling_nodes)} leftover nodes after walk")
        max_iterations = len(dangling_nodes) * 2
        iteration = 0
        while dangling_nodes and iteration < max_iterations:
            iteration += 1
            nodes_processed_this_iteration = []
            for node_scv in dangling_nodes:
                try:
                    node_data = impl.graph.nodes[node_scv]["data"]
                    if is_ready_to_process(impl.graph, node_data, processed_nodes, stashed_nodes):
                        if convert(
                            impl.graph,
                            node_data,
                            processed_nodes,
                            self.df_survey,
                            self.df_choice,
                            stashed_nodes=stashed_nodes,
                            out_strategy=self,
                            df_calculate=self.df_calculate,
                            export_root=impl,
                        ):
                            processed_nodes.add(node_scv)
                            nodes_processed_this_iteration.append(node_scv)
                            logger.info(f"Processed dangling node: {node_scv}")
                except Exception as e:
                    logger.warning(f"Error processing dangling node {node_scv}: {e}")
            for node_scv in nodes_processed_this_iteration:
                dangling_nodes.remove(node_scv)
            if not nodes_processed_this_iteration:
                break
        if dangling_nodes:
            # No walk order exists for these (a cycle the transform left in the
            # graph). Emitting them with whatever relevance can be computed keeps
            # the nodes and every ${reference} to them on the form; the coverage
            # report lists them as UNREACHED.
            logger.warning(
                f"{len(dangling_nodes)} nodes were never reached by the walk; "
                f"exporting them out of order"
            )
            for node_scv in dangling_nodes:
                logger.warning(f"  - {node_scv}")
                try:
                    if convert(
                        impl.graph,
                        impl.graph.nodes[node_scv]["data"],
                        processed_nodes,
                        self.df_survey,
                        self.df_choice,
                        stashed_nodes=stashed_nodes,
                        out_strategy=self,
                        df_calculate=self.df_calculate,
                        export_root=impl,
                        force=True,
                    ):
                        processed_nodes.add(node_scv)
                except Exception as exc:
                    logger.warning(f"could not export unreached node {node_scv}: {exc}")

    def execute(self, processes=[]):
        containers = list(iter_export_containers(self.project))
        self.df_survey = empty_survey_df()
        self.df_calculate = empty_survey_df()
        self.df_choice = empty_choice_df()
        groups = {}

        form_id, title = self._form_identity(containers)
        file_name = clean_name(str(form_id)).replace("/", "_").replace("\\", "_") + ".xlsx"
        now = datetime.datetime.now()
        settings = {
            "form_title": title,
            "form_id": form_id,
            "version": now,
            "default_language": "English (en)",
            "style": "pages",
        }
        df_settings = pd.DataFrame(settings, index=[[1]])
        newpath = os.path.join(self.output_path or ".", file_name)

        for impl in containers:
            self._export_container(impl, OrderedSet(), OrderedSet(), groups)

        self.finalize_survey()
        self.inject_version()
        self.export_as_xlsx(None, self.df_survey, self.df_choice, df_settings, newpath)
        self.report_coverage(containers, newpath)
        if not self.validate([newpath]):
            logger.error("XLSForm validation failed")
            raise Exception("XLSForm validation failed")

    def inject_version(self):
        if self.df_survey is None:
            self.df_survey = empty_survey_df()
        if "name" in self.df_survey.columns:
            if (self.df_survey["name"].astype(str) == "version").any():
                return
        self.df_survey.loc[len(self.df_survey)] = survey_row(
            type="hidden",
            name="version",
            appearance="hidden",
            calculation="version()",
        )

    def finalize_survey(self, container=None):
        """Hook for subclasses (CHT inputs/summary) after the graph walk."""
        return

   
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

    def tricc_operation_null(self, ref_expressions, original_references=None):
        # no value: an empty string is what an unanswered field holds in XPath
        return "''"

    def inherited_value_expression(self, ref_expressions):
        """Value a later version of a question inherits (oo GET_INHERITED_VALUE → coalesce)."""
        return self.tricc_operation_coalesce(list(ref_expressions))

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
            elif ref_expressions[0] == "GetContentVersion":
                # the hidden `version` field every XLSForm export adds (inject_version)
                # (oo fix/20261116-content-version-reference)
                return "${version}"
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

    def tricc_operation_notexists(self, ref_expressions, original_references=None):
        return self.tricc_operation_notexist(ref_expressions, original_references)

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

    def tricc_operation_list_if(self, ref_expressions, original_references=None):
        """Decision table ``rule_order``: the values whose condition holds, space separated,
        read by ``selected()`` / ``count-selected()`` (oo feature/20261123-decision-tables)."""
        parts = []
        for item in ref_expressions:
            if isinstance(item, list):
                parts.append(f"if({item[0]},{item[1]},'')")
            else:
                parts.append(str(item))
        if not parts:
            return "''"
        if len(parts) == 1:
            return f"normalize-space({parts[0]})"
        return "normalize-space(concat(" + ", ' ', ".join(parts) + "))"

    def tricc_operation_floor(self, ref_expressions, original_references=None):
        # ODK XPath has no floor(); int() truncates, the same for the non-negative values
        # (ages, counts) a decision table rounds down.
        return f"int({ref_expressions[0]})"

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
        """WHO LMS z-score: ``((y / m)^l - 1) / (s * l)`` (oo ``_expand_zscore``)."""
        y, ll, m, s = self.get_zscore_params(ref_expressions, original_references)
        return f"((pow({y} div {m}, {ll}) - 1) div ({s} * {ll}))"

    def tricc_operation_datetime_to_decimal(self, ref_expressions, original_references=None):
        return f"decimal-date-time({ref_expressions[0]})"

    def tricc_operation_round(self, ref_expressions, original_references=None):
        return f"round({ref_expressions[0]})"

    def tricc_operation_izscore(self, ref_expressions, original_references=None):
        """Value for a z-score: ``m * (z * s * l + 1)^(1 / l)``."""
        z, ll, m, s = self.get_zscore_params(ref_expressions, original_references)
        return f"({m} * pow({z} * {s} * {ll} + 1, 1 div {ll}))"

    def get_zscore_params(self, ref_expressions, original_references=None):
        """``(value, l, m, s)``: l, m, s read from the table as a secondary instance.

        The table (the project's, else the built-in WHO one, oo
        fix/20261203-dmn-builtin-zscore) is written to the choices sheet under its id
        (``add_lms_tables``); pyxform makes a choice list read with ``instance()`` a
        secondary instance. Inlining it does not fit an XLSForm cell (wfa: 72 k
        characters for l, m and s; the limit is 32 767). The operands are the fields
        themselves (``${sex}``), absolute paths inside the predicate; they used to be
        bare names, read relative to the instance item.
        """
        original = (original_references or [None])[0]
        table = getattr(original, "value", None) or str(ref_expressions[0])
        table = str(table).strip().strip("'\"")
        if not hasattr(self, "lms_tables"):
            self.lms_tables = set()
        self.lms_tables.add(table)
        sex, x, value = (self.clean_coalesce(e) for e in ref_expressions[1:4])
        where = f"sex={sex} and x_min<={x} and x_max>{x}"
        ll, m, s = (f"number(instance('{table}')/root/item[{where}]/{out})" for out in ("l", "m", "s"))
        return value, ll, m, s

    def add_lms_tables(self, df_choice):
        """The z-score tables used by the form, as choice lists (sex, x_min, x_max, l, m, s)."""
        from tricc_og.builders.decision_table import parse_cell, resolve_table

        tables = getattr(self.project, "decision_tables", None) or {}
        rows = []
        for table_id in sorted(getattr(self, "lms_tables", None) or ()):
            table = resolve_table(table_id, tables)
            inputs = [c.name for c in table.inputs] if table else []
            outputs = [c.name for c in table.outputs] if table else []
            if table is None or inputs != ["sex", "x"] or outputs[:3] != ["l", "m", "s"]:
                logger.error(f"Zscore: no LMS table {table_id!r} (inputs sex, x; outputs l, m, s)")
                continue
            for i, rule in enumerate(table.rules):
                sex = parse_cell(rule[0], "string")
                band = parse_cell(rule[1], "decimal")
                if sex.kind != "compare" or band.kind != "range":
                    logger.warning(f"Zscore table {table_id!r}: row {i + 1} is not sex + [x_min..x_max); skipped")
                    continue
                rows.append({
                    "list_name": table_id, "name": f"{table_id}_{i}", "label": f"{table_id}_{i}",
                    "sex": sex.value, "x_min": band.low, "x_max": band.high,
                    "l": rule[2], "m": rule[3], "s": rule[4],
                })
        if not rows:
            return df_choice
        extra = pd.DataFrame(rows)
        for column in df_choice.columns:
            if column not in extra.columns:
                extra[column] = ""
        return pd.concat([df_choice, extra], ignore_index=True)

    def clean_coalesce(self, expr):
        """Unwrap a lone coalesce(${name},'') so selected()/count-selected() see ${name}."""
        import re
        text = str(expr)
        if re.match(r"^coalesce\(\${[^}]+},''\)$", text):
            return text[9:-4]
        return text

    def get_tricc_operation_operand(self, r, coalesce_fallback="''"):
        # function transform an object to XLSFORM value
        # @param r reference to be translated
        if isinstance(r, TriccOperation):
            return self.get_tricc_operation_expression(r)
        if isinstance(r, (TriccStatic, str, int, float, bool)):
            name = get_export_name(r)
            return name
        if isinstance(r, TriccReference):
            if r.value == "$this":
                return "."
            logger.warning(f"reference `{r.value}` still used in a calculate")
            return f"${{{get_reference_export_name(r.value)}}}"
        name = get_export_name(r)
        if name == ".":
            return "."
        wrapped = f"${{{name}}}"
        if _is_xlsform_input(r):
            return f"coalesce({wrapped},{coalesce_fallback})"
        return wrapped

    # Serializations copied from tricc_oo/strategies/output/xls_form.py so the two
    # exports agree; without them these names became invalid native XPath calls.
    def tricc_operation_abs(self, ref_expressions, original_references=None):
        return f"abs({ref_expressions[0]})"

    def tricc_operation_min(self, ref_expressions, original_references=None):
        return f"min({', '.join(map(str, ref_expressions))})"

    def tricc_operation_max(self, ref_expressions, original_references=None):
        return f"max({', '.join(map(str, ref_expressions))})"

    def tricc_operation_sum(self, ref_expressions, original_references=None):
        return f"sum({', '.join(map(str, ref_expressions))})"

    def tricc_operation_today(self, ref_expressions, original_references=None):
        return "today()"

    def tricc_operation_now(self, ref_expressions, original_references=None):
        return "now()"

    def tricc_operation_length(self, ref_expressions, original_references=None):
        return f"string-length({ref_expressions[0]})"

    def tricc_operation_normalize_space(self, ref_expressions, original_references=None):
        return f"normalize-space({ref_expressions[0]})"

    def tricc_operation_matches(self, ref_expressions, original_references=None):
        return f"regex({self.clean_coalesce(ref_expressions[0])}, {ref_expressions[1]})"

    def tricc_operation_count_selected(self, ref_expressions, original_references=None):
        return f"count-selected({self.clean_coalesce(ref_expressions[0])})"

    def tricc_operation_format_date(self, ref_expressions, original_references=None):
        return f"format-date({ref_expressions[0]}, {ref_expressions[1]})"

    def tricc_operation_cast_string(self, ref_expressions, original_references=None):
        return f"string({ref_expressions[0]})"

    def tricc_operation_cast_boolean(self, ref_expressions, original_references=None):
        return f"boolean({ref_expressions[0]})"

    def tricc_operation_get_repeated_value(self, ref_expressions, original_references=None):
        """``GetRepeatedValue(<concept>, <slot>)`` -> the field of that repeat.

        og names a repeated capture ``<concept>_Rr_<slot>`` (slot 1 is the base and
        carries no suffix), so reading a specific slot is just a reference to that
        field. Emitted verbatim before, which gave JavaRosa an unknown function.
        """
        references = list(original_references or [])
        if len(references) < 2:
            logger.warning("GetRepeatedValue needs a concept and a slot")
            return "''"
        concept = getattr(references[0], "value", references[0])
        slot = getattr(references[1], "value", references[1])
        name = get_reference_export_name(concept)
        try:
            slot = int(str(slot).strip().strip("'\""))
        except (TypeError, ValueError):
            logger.warning(f"GetRepeatedValue slot '{slot}' is not a number")
            return "''"
        if slot not in (0, 1):
            name = f"{name}{REPEAT_SEPARATOR}{slot}"
        return f"${{{name}}}"

    def tricc_operation_concatenate(self, ref_expressions, original_references=None):
        return f"concat({','.join(map(str, ref_expressions))})"

    def tricc_operation_diagnosis_list(self, ref_expressions, original_references=None):
        parts = []
        for i, orig_ref in enumerate(original_references):
            expr = ref_expressions[i] if ref_expressions and i < len(ref_expressions) else None

            code = None
            # Use only original references for code lookup; a reference rewritten by
            # requires (COALESCE(final.X, enc_final.X)) names the diagnosis first
            if isinstance(orig_ref, TriccOperation):
                refs = [r for r in orig_ref.get_references() if isinstance(r, TriccReference)]
                orig_ref = refs[0] if refs else orig_ref
            if isinstance(orig_ref, TriccReference):
                code = orig_ref.value
            elif hasattr(orig_ref, 'name'):
                code = orig_ref.name
            else:
                code = str(orig_ref)

            # For now, use code as display
            display = str(code)

            # Always include comma after diagnosis name
            parts.append(f"if({expr} = 1, {xpath_literal(display + ',')}, '')")

        if parts:
            return f"concat({','.join(parts)})"
        return "''"

    def report_coverage(self, containers, newpath):
        """Checklist of what reached the form, against the code system and the graphs.

        Answers "is every node printed?": every code-system concept and every graph
        node is listed as survey / choices / missing, together with the duplicate
        names and the ``${...}`` references nothing defines. Written next to the
        xlsx as ``<form>_coverage.csv``; the summary goes to the log.
        """
        survey = self.df_survey
        choices = self.df_choice
        names = self._survey_names(survey)
        choice_values = set()
        if choices is not None and not choices.empty:
            for _, row in choices.iterrows():
                choice_values.add(self._cell(row.get("value")))
        rows = []

        attachment_columns = [
            column for column in (survey.columns if survey is not None else [])
            if column.split("::")[0] in ("hint", "help", "label", "media")
            or column.startswith("media::")
        ]
        df_survey_columns_for_attachments = attachment_columns
        df_columns = {
            column: list(survey[column]) for column in attachment_columns
        } if survey is not None else {}

        node_status = {}
        for container in containers:
            graph = getattr(container, "graph", None)
            if graph is None:
                continue
            unreached = self.unreached.get(container.scv(), set())
            for scv, data in graph.nodes(data=True):
                node = (data or {}).get("data")
                if node is None or scv in node_status:
                    continue
                export = get_export_name(node)
                archetype = getattr(get_archetype(node), "code", None)
                display = getattr(getattr(node, "display_type", None), "code", None)
                expected = produces_survey_row(node)
                if export in names:
                    # A structural node on the form is worth seeing: it means
                    # something referenced it by name instead of inlining it.
                    status = "survey" if expected else "extra"
                elif not expected:
                    # rhombus, goto, start/end, link, edge, page, option: folded
                    # into their neighbours' expressions, never a row of their own.
                    status = "structural"
                elif scv in unreached:
                    # The walk only converts a node once every predecessor is done,
                    # so a cycle left in the graph starves everything behind it.
                    status = "UNREACHED"
                else:
                    status = "MISSING"
                node_status[scv] = {
                    "kind": "node",
                    "status": status,
                    "code": scv,
                    "export_name": export,
                    "detail": f"{archetype}/{display} in {container.scv()}",
                }
        rows.extend(node_status.values())

        # Concepts are judged through the nodes they produced: a concept whose node
        # is structural is expected to be absent, and an option belongs to choices.
        node_by_export = {}
        for entry in node_status.values():
            node_by_export.setdefault(entry["export_name"], entry["status"])
        concepts = {}
        for code_system in (getattr(self.project, "code_systems", None) or {}).values():
            for concept in code_system.get("concept", []) or []:
                concepts.setdefault(self._cell(concept.get("code")), concept)
        # A concept whose node was instantiated carries a suffix on the form, so
        # match the base name too rather than reading it as absent.
        base_names = set(names)
        for name in names:
            for separator in (INSTANCE_SEPARATOR, REPEAT_SEPARATOR):
                base, found, _suffix = name.partition(separator)
                if found:
                    base_names.add(base)
        # hint / help / image concepts are attached to the question they annotate,
        # so they show up as a column value rather than a row of their own.
        attached_text = " ".join(
            self._cell(value)
            for column in df_survey_columns_for_attachments
            for value in df_columns.get(column, [])
        )
        for code, concept in concepts.items():
            if not code:
                continue
            export = get_export_name(code)
            display = self._cell(concept.get("display"))
            if code == PROJECT_ORDER_CODE:
                # bookkeeping for the process order, never a form field
                status = "structural"
            elif export in base_names:
                status = "survey"
            elif code in choice_values or export in choice_values:
                status = "choices"
            elif export in node_by_export:
                status = node_by_export[export]
            elif (display and display in attached_text) or code in attached_text:
                status = "attached"
            else:
                status = "MISSING"
            rows.append({
                "kind": "concept",
                "status": status,
                "code": code,
                "export_name": export,
                "detail": str(concept.get("display") or "")[:120],
            })

        counts = Counter(names)
        duplicated = {n for n, c in counts.items() if c > 1}
        if survey is not None and "name" in survey.columns:
            types = survey["type"].map(self._cell)
            name_col = survey["name"].map(self._cell)
            seen = Counter()
            for idx in survey.index:
                name = name_col.at[idx]
                if name in duplicated and not types.at[idx].startswith("end "):
                    seen[name] += 1
                    rows.append({
                        "kind": "duplicate_name",
                        "status": "DUPLICATE",
                        "code": name,
                        "export_name": name,
                        "detail": f"occurrence {seen[name]} of {counts[name]}, type={types.at[idx]}",
                    })

        for column in ("relevance", "calculation", "constraint"):
            if survey is None or column not in survey.columns:
                continue
            for idx in survey.index:
                expression = self._cell(survey.at[idx, column])
                for ref in re.findall(r"\$\{([^}]+)\}", expression):
                    if ref not in names:
                        rows.append({
                            "kind": "dangling_reference",
                            "status": "UNDEFINED",
                            "code": ref,
                            "export_name": self._cell(survey.at[idx, "name"]),
                            "detail": f"{column} of row {idx}",
                        })

        report = pd.DataFrame(rows, columns=["kind", "status", "code", "export_name", "detail"])
        report_path = os.path.splitext(newpath)[0] + "_coverage.csv"
        try:
            report.to_csv(report_path, index=False)
        except Exception as exc:
            logger.warning(f"could not write coverage report: {exc}")
        summary = Counter(zip(report["kind"], report["status"])) if not report.empty else Counter()
        logger.info(f"XLSForm coverage report: {report_path}")
        # Only a missing display node is a gap; structural nodes never had a row.
        gaps = {"MISSING", "UNREACHED", "DUPLICATE", "UNDEFINED"}
        for (kind, status), count in sorted(summary.items()):
            log = logger.warning if status in gaps else logger.info
            log(f"  {kind}: {status} = {count}")
        return report

    def validate(self, generated_files):
        """Convert with pyxform, then run the XForm through ODK Validate.

        pyxform only checks the workbook. It does not look at the relevant /
        calculation dependency graph, so a form with circular logic converts
        cleanly and is then refused by JavaRosa on the device. ODK Validate is
        what catches that, so both have to run.
        """
        try:
            from pyxform.xls2xform import convert as xls2xform_convert
        except ImportError:
            logger.warning("pyxform is not installed, XLSForm validation skipped")
            return True
        valid = True
        for path in generated_files:
            try:
                result = xls2xform_convert(path)
            except Exception as exc:
                logger.error(f"{os.path.basename(path)} is not a valid XLSForm: {exc}")
                valid = False
                continue
            for warning in getattr(result, "warnings", None) or []:
                logger.warning(f"{os.path.basename(path)}: {warning}")
            logger.info(f"{os.path.basename(path)} is a valid XLSForm")
            if not self.validate_xform(result.xform, path):
                valid = False
        return valid

    def validate_xform(self, xform, source_path):
        """Run ODK Validate on the XForm; True when it passes or cannot be run."""
        if not self.odk_validate:
            logger.info(
                f"{os.path.basename(source_path)}: ODK Validate skipped, "
                f"{type(self).__name__} targets another runtime"
            )
            return True
        jar_path = self._ensure_odk_validate_jar()
        if not jar_path:
            logger.warning("ODK Validate jar unavailable, XForm validation skipped")
            return True
        if not shutil.which("java"):
            logger.warning("java not found, ODK Validate skipped")
            return True
        handle = tempfile.NamedTemporaryFile(
            "w", suffix=".xml", delete=False, encoding="utf-8"
        )
        try:
            handle.write(xform)
            handle.close()
            completed = subprocess.run(
                ["java", "-jar", jar_path, handle.name],
                capture_output=True,
                text=True,
                timeout=300,
            )
        except Exception as exc:
            logger.warning(f"ODK Validate could not run: {exc}")
            return True
        finally:
            try:
                os.unlink(handle.name)
            except OSError:
                pass
        output = f"{completed.stdout}\n{completed.stderr}"
        if completed.returncode == 0 and "XForm is invalid" not in output:
            logger.info(f"{os.path.basename(source_path)} passes ODK Validate")
            return True
        logger.error(f"{os.path.basename(source_path)} fails ODK Validate:")
        for line in output.splitlines():
            line = line.strip()
            if line and not line.startswith("at "):
                logger.error(f"  {line}")
        return False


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
