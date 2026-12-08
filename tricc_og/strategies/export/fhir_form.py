"""FHIR SDC Questionnaire export for tricc_og.

Walks the NetworkX authored/implementation graph (same visitor as XLSForm).
OpenSRP PlanDefinition / StructureMap / CQL libraries are later work.
"""

from __future__ import annotations

import datetime
import json
import logging
import os
from typing import Dict, List, Optional

from tricc_og.builders.fhir.ids import fhir_resource_id, to_fhir_id
from tricc_og.builders.fhir.structuremap import (
    apply_questionnaire_item_to_rule,
    build_extraction_rule,
    build_extraction_structuremap,
)
from tricc_og.builders.tricc_to_xls_form import _suffix_export_name, get_export_name, get_relevance
from tricc_og.strategies.export.operation_serializers import (
    CqlSerializer,
    FhirpathSerializer,
    fhir_link_id,
)
from tricc_og.models.base import (
    TriccReference,
    TriccSequence,
    TriccStatic,
    TriccTask,
)
from tricc_og.models.operation import TriccOperation, TriccOperator
from tricc_og.models.ordered_set import OrderedSet
from tricc_og.strategies.export.base_export_strategy import BaseExportStrategy
from tricc_og.strategies.export.operation_serializers import yes_no_literal
from tricc_og.visitors.tricc_project import (
    get_archetype,
    is_ready_to_process,
    iter_export_containers,
    walktrhough_tricc_processed_stached,
)

logger = logging.getLogger("default")

DEFAULT_BASE_URL = "https://fhir.tricc.io"
SDC_EXT_ENABLE_WHEN = "http://hl7.org/fhir/uv/sdc/StructureDefinition/sdc-questionnaire-enableWhenExpression"
SDC_EXT_CALCULATED = "http://hl7.org/fhir/uv/sdc/StructureDefinition/sdc-questionnaire-calculatedExpression"
SDC_EXT_HIDDEN = "http://hl7.org/fhir/StructureDefinition/questionnaire-hidden"
SDC_EXT_INITIAL = "http://hl7.org/fhir/uv/sdc/StructureDefinition/sdc-questionnaire-initialExpression"

SKIP_CODES = {
    "start",
    "end",
    "activity_start",
    "activity_end",
    "rhombus",
    "goto",
    "bridge",
    "wait",
    "exclusive",
    "link_in",
    "link_out",
    "segment",
    "intervention",
    "activity",
}

DISPLAY_TO_FHIR = {
    "integer": ("integer", False, False),
    "decimal": ("decimal", False, False),
    "text": ("string", False, False),
    "date": ("date", False, False),
    "note": ("display", False, False),
    "select_one": ("choice", False, False),
    "select_one yesno": ("boolean", False, False),
    "select_multiple": ("choice", True, False),
    "calculate": ("string", False, True),
    "select_yesno": ("boolean", False, False),
}


class FHIRStrategy(BaseExportStrategy):
    """Standard FHIR Questionnaire export (SDC extensions for enable/calculate)."""

    def __init__(self, project, output_path, in_strategy=None, base_url: str = DEFAULT_BASE_URL):
        super().__init__(project, output_path)
        self.input_strategy = in_strategy
        self.base_url = (base_url or DEFAULT_BASE_URL).rstrip("/")
        self.questionnaires: Dict[str, dict] = {}
        self.extraction_rules: Dict[str, list] = {}
        self.extraction_maps: Dict[str, dict] = {}
        self._current_items: List[dict] = []
        self._current_key: Optional[str] = None

    def execute(self, processes=None):
        if not os.path.exists(self.output_path):
            os.makedirs(self.output_path)
        # the order of the flow, as the XLSForm writes the activities: implementations
        # is a set, its iteration order is the hash order (migration/23)
        containers = list(iter_export_containers(self.project))
        version = datetime.datetime.now().strftime("%Y%m%d%H%M")
        for container in containers:
            items: List[dict] = []
            self._current_items = items
            self._current_key = container.scv()
            self.extraction_rules.setdefault(self._current_key, [])
            processed_nodes = OrderedSet()
            stashed_nodes = OrderedSet()
            starts = list(container.starts) if container.starts else [container]
            start = starts[0]
            start_scv = start.scv() if hasattr(start, "scv") else start
            walktrhough_tricc_processed_stached(
                container.graph,
                start_scv,
                self._collect,
                processed_nodes,
                stashed_nodes,
                strategy=self,
                node_path=[],
                df_survey=None,
                df_choices=None,
                export_root=container,
            )
            # a segment instance or a repeat of an activity is its own questionnaire
            # (migration/04, 19): it must not overwrite the first one
            name = _suffix_export_name(
                container.code or "form", getattr(container, "instance", None),
                getattr(container, "repeat", None),
            )
            qid = to_fhir_id(name)
            questionnaire = {
                "resourceType": "Questionnaire",
                "id": fhir_resource_id(self.project.code, "Questionnaire", name),
                "url": f"{self.base_url}/Questionnaire/{qid}",
                "name": qid,
                "title": container.display or container.code,
                "status": "draft",
                "date": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d"),
                "version": version,
                "item": items,
            }
            key = container.scv()
            questionnaire["_process"] = getattr(container, "trigger", None) or container.code or key
            self.questionnaires[key] = questionnaire
            self._write_questionnaire_file(questionnaire, qid)
        self._assemble_extraction_maps(version)
        self._write_terminology()
        return self.questionnaires

    def _assemble_extraction_maps(self, version: str = "1.0.0") -> None:
        form_id = self.project.code or "form"
        for key, rules in list(self.extraction_rules.items()):
            q = self.questionnaires.get(key) or {}
            process = q.get("_process") or key
            if not rules:
                continue
            sm = build_extraction_structuremap(
                rules=rules,
                form_id=form_id,
                process=process,
                base_url=self.base_url,
                version=version,
            )
            self.extraction_maps[key] = sm

    def _write_questionnaire_file(self, questionnaire, qid):
        path = os.path.join(self.output_path, f"Questionnaire-{qid}.json")
        payload = {k: v for k, v in questionnaire.items() if not str(k).startswith("_")}
        with open(path, "w", encoding="utf-8") as handle:
            json.dump(payload, handle, indent=2)
        logger.info(f"Wrote {path}")

    def _collect(self, G, node, processed_nodes, df_survey, df_choices, stashed_nodes, out_strategy, **kwargs):
        if not is_ready_to_process(G, node, processed_nodes, stashed_nodes):
            return False
        item = self._item_for_node(G, node, processed_nodes, **kwargs)
        if item is not None:
            self._current_items.append(item)
        rule = build_extraction_rule(node, default_code_system=f"{self.base_url}/CodeSystem/tricc")
        if rule is not None:
            apply_questionnaire_item_to_rule(rule, item)
            if self._current_key:
                self.extraction_rules.setdefault(self._current_key, []).append(rule)
        return True

    def _type_code(self, node) -> Optional[str]:
        display = getattr(node, "display_type", None)
        if display is not None:
            return str(getattr(display, "code", display))
        if isinstance(node, TriccSequence):
            return str(node.type)
        arch = get_archetype(node)
        return str(getattr(arch, "code", None) or "") if arch else None

    def _item_for_node(self, G, node, processed_nodes, **kwargs) -> Optional[dict]:
        type_code = self._type_code(node)
        if not type_code or type_code in SKIP_CODES:
            return None
        mapping = DISPLAY_TO_FHIR.get(type_code)
        if mapping is None:
            if isinstance(node, TriccTask):
                mapping = ("string", False, False)
            else:
                return None
        fhir_type, repeats, hidden = mapping
        link_id = get_export_name(node)
        item = {
            "linkId": link_id,
            "text": node.display or link_id,
            "type": fhir_type,
        }
        if repeats:
            item["repeats"] = True
        extensions = []
        if hidden:
            extensions.append({"url": SDC_EXT_HIDDEN, "valueBoolean": True})
        relevance = get_relevance(G, node, processed_nodes, self, **kwargs)
        if relevance:
            extensions.append(
                {
                    "url": SDC_EXT_ENABLE_WHEN,
                    "valueExpression": {"language": "text/fhirpath", "expression": str(relevance)},
                }
            )
        calc = None
        if getattr(node, "expression", None) and hidden:
            calc = self.get_tricc_operation_expression(node.expression)
        if calc:
            extensions.append(
                {
                    "url": SDC_EXT_CALCULATED,
                    "valueExpression": {"language": "text/fhirpath", "expression": str(calc)},
                }
            )
        inherit = (getattr(node, "attributes", {}) or {}).get("inherit")
        if inherit and not hidden:
            # a later version of a required concept starts with the encounter value (15, Q3)
            refs = [TriccReference(scv) for scv in inherit]
            initial = self.get_tricc_operation_operand(
                refs[0] if len(refs) == 1 else TriccOperation(TriccOperator.COALESCE, refs)
            )
            extensions.append(
                {"url": SDC_EXT_INITIAL, "valueExpression": {"language": "text/fhirpath", "expression": str(initial)}}
            )
        if extensions:
            item["extension"] = extensions
        attrs = getattr(node, "attributes", {}) or {}
        if attrs.get("required") in (True, "1", "true"):
            item["required"] = True
        vs = attrs.get("value_set")
        if vs and fhir_type in ("choice", "boolean"):
            options = []
            for include in (vs.get("compose") or {}).get("include") or []:
                for concept in include.get("concept") or []:
                    options.append(
                        {
                            "valueCoding": {
                                "code": str(concept.get("code")),
                                "display": concept.get("display") or concept.get("code"),
                            }
                        }
                    )
            if options and fhir_type == "choice":
                item["answerOption"] = options
        return item

    def _write_terminology(self):
        for system_id, cs in (self.project.code_systems or {}).items():
            if not cs:
                continue
            resource = dict(cs)
            resource.setdefault("resourceType", "CodeSystem")
            fname = f"CodeSystem-{to_fhir_id(system_id)}.json"
            with open(os.path.join(self.output_path, fname), "w", encoding="utf-8") as handle:
                json.dump(resource, handle, indent=2)
        for vs_id, vs in (self.project.value_sets or {}).items():
            if not vs:
                continue
            resource = dict(vs)
            resource.setdefault("resourceType", "ValueSet")
            fname = f"ValueSet-{to_fhir_id(str(vs_id))}.json"
            with open(os.path.join(self.output_path, fname), "w", encoding="utf-8") as handle:
                json.dump(resource, handle, indent=2)

    def skip_if_captured_expression(self, scvs):
        """Display skip (migration/19): the item is enabled only while every earlier
        instance is unanswered. The SDC ``enableWhenExpression`` equivalent of the
        XLSForm ``${x} = ''``; the items after it keep their own condition."""
        return " and ".join(
            f"%resource.repeat(item).where(linkId='{get_export_name(s)}').answer.empty()"
            for s in scvs
        )

    def convert_expression_to_cql(self, expression):
        return CqlSerializer().serialize(expression)

    def convert_expression_to_fhirpath(self, expression):
        return FhirpathSerializer().serialize(expression)

    def get_tricc_operation_expression(self, operation):
        if not hasattr(operation, "reference"):
            return self.get_tricc_operation_operand(operation)
        refs = []
        for r in operation.reference:
            if isinstance(r, list):
                refs.append(
                    [
                        self.get_tricc_operation_expression(sr)
                        if isinstance(sr, TriccOperation)
                        else self.get_tricc_operation_operand(sr)
                        for sr in r
                    ]
                )
            elif isinstance(r, TriccOperation):
                refs.append(self.get_tricc_operation_expression(r))
            else:
                refs.append(self.get_tricc_operation_operand(r))
        name = f"tricc_operation_{operation.operator}"
        method = getattr(self, name, None)
        if method is not None and getattr(type(self), name, None) is getattr(
            BaseExportStrategy, name, object()
        ):
            method = None  # the base class only has a NotImplementedError stub
        if method is None:
            # the shared serializer covers the operators this simpler form lacks
            # (coalesce, isnull, divided, ifs, …); it raises if it lacks one too
            try:
                return FhirpathSerializer().serialize(operation)
            except NotImplementedError as exc:
                raise NotImplementedError(
                    f"FHIRPath operator '{operation.operator}' is not supported"
                ) from exc
        return method(refs, operation.reference)

    def get_tricc_operation_operand(self, r, coalesce_fallback=None):
        if isinstance(r, TriccOperation):
            return self.get_tricc_operation_expression(r)
        if isinstance(r, TriccStatic):
            value = r.value
            if value == "$this":
                return "."
            if isinstance(value, bool):
                return "true" if value else "false"
            if isinstance(value, (int, float)):
                return str(value)
            return f"'{value}'"
        if isinstance(r, (int, float)):
            return str(r)
        if isinstance(r, bool):
            return "true" if r else "false"
        if isinstance(r, str):
            if r == "$this":
                return "."
            if r.startswith("%") or r.replace(".", "", 1).isdigit():
                return r
            return f"'{r}'"
        if isinstance(r, TriccReference):
            if r.value == "$this":
                return "."
            link = fhir_link_id(r.value)
            return f"%resource.repeat(item).where(linkId='{link}').answer.value"
        link = get_export_name(r)
        return f"%resource.repeat(item).where(linkId='{link}').answer.value"

    def tricc_operation_equal(self, refs, original=None):
        return f"{refs[0]} = {yes_no_literal(refs[1], original, 1)}"

    def tricc_operation_not_equal(self, refs, original=None):
        return f"{refs[0]} != {yes_no_literal(refs[1], original, 1)}"

    def tricc_operation_more_or_equal(self, refs, original=None):
        return f"{refs[0]} >= {refs[1]}"

    def tricc_operation_less_or_equal(self, refs, original=None):
        return f"{refs[0]} <= {refs[1]}"

    def tricc_operation_more(self, refs, original=None):
        return f"{refs[0]} > {refs[1]}"

    def tricc_operation_less(self, refs, original=None):
        return f"{refs[0]} < {refs[1]}"

    def tricc_operation_and(self, refs, original=None):
        return " and ".join(f"({r})" if " or " in str(r) else str(r) for r in refs)

    def tricc_operation_or(self, refs, original=None):
        return " or ".join(f"({r})" if " and " in str(r) else str(r) for r in refs)

    def tricc_operation_not(self, refs, original=None):
        return f"not({refs[0]})"

    def tricc_operation_istrue(self, refs, original=None):
        return f"{refs[0]} = true"

    def tricc_operation_isfalse(self, refs, original=None):
        return f"{refs[0]} = false"

    def tricc_operation_selected(self, refs, original=None):
        parts = [f"{refs[0]}.code = {s}" if not str(s).startswith("'") else f"{refs[0]}.code = {s}" for s in refs[1:]]
        return " or ".join(parts) if len(parts) > 1 else (parts[0] if parts else "false")

    def tricc_operation_plus(self, refs, original=None):
        return " + ".join(map(str, refs))

    def tricc_operation_minus(self, refs, original=None):
        return " - ".join(map(str, refs))
