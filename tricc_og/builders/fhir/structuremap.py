"""QuestionnaireResponse → Bundle extraction StructureMaps for tricc_og."""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from typing import Iterable, List, Optional

from tricc_og.builders.fhir.ids import fhir_resource_id, to_fhir_id
from tricc_og.builders.tricc_to_xls_form import get_export_name
from tricc_og.models.base import TriccSequence, TriccTask
from tricc_og.models.operation import RETURNS_BOOLEAN, TriccOperation
from tricc_og.visitors.tricc_project import get_archetype

logger = logging.getLogger("default")

CONDITION_CLINICAL_SYSTEM = "http://terminology.hl7.org/CodeSystem/condition-clinical"
CONDITION_VERIFICATION_SYSTEM = "http://terminology.hl7.org/CodeSystem/condition-ver-status"
CONDITION_CATEGORY_SYSTEM = "http://terminology.hl7.org/CodeSystem/condition-category"
DEFAULT_CODE_SYSTEM = "https://fhir.tricc.io/CodeSystem/tricc"
SDC_EXT_TARGET_STRUCTUREMAP = (
    "http://hl7.org/fhir/uv/sdc/StructureDefinition/sdc-questionnaire-targetStructureMap"
)
SDC_QUESTIONNAIRE_HIDDEN = "http://hl7.org/fhir/StructureDefinition/questionnaire-hidden"

_GROUP_SAFE = re.compile(r"[^A-Za-z0-9]+")

_OBSERVATION_CONCEPT_TYPES = {
    "observation",
    "finding",
    "symptom",
    "symptom-finding",
    "question",
    "sign",
    "test",
    "lab",
    "vital",
}
_SKIP_CONCEPT_TYPES = {
    "calculation",
    "interactset",
    "value",
    "misc",
    "n/a",
    "na",
    "recommendation",
}
_SKIP_DISPLAY = {
    "note",
    "start",
    "end",
    "activity_start",
    "activity_end",
    "rhombus",
    "goto",
    "bridge",
    "wait",
    "exclusive",
    "segment",
    "intervention",
    "activity",
    "help-message",
    "hint-message",
}
QR_VALUE_FIELD = {
    "boolean": "valueBoolean",
    "integer": "valueInteger",
    "decimal": "valueDecimal",
    "date": "valueDate",
    "datetime": "valueDateTime",
    "string": "valueString",
    "text": "valueString",
    "choice": "valueCoding",
    "open-choice": "valueCoding",
    "quantity": "valueQuantity",
}


@dataclass
class ExtractionRule:
    link_id: str
    concept_code: str
    display: str
    concept_type: str
    kind: str
    qr_value_field: str
    item_type: str
    repeat: Optional[int]
    code_system_url: str
    group_name: str
    only_when_true: bool = False
    link_ids: List[str] = field(default_factory=list)


def _fml_escape(value: str) -> str:
    return (value or "").replace("\\", "\\\\").replace("'", "\\'")


def _xml_escape(text: str) -> str:
    return (
        (text or "")
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
    )


def _group_name(prefix: str, link_id: str) -> str:
    cleaned = _GROUP_SAFE.sub("_", link_id or "item").strip("_") or "item"
    if cleaned[0].isdigit():
        cleaned = f"n_{cleaned}"
    return f"{prefix}_{cleaned}"


def _node_attr(node, key: str) -> Optional[str]:
    attrs = getattr(node, "attributes", None) or {}
    if attrs.get(key):
        return str(attrs[key])
    concept = getattr(node, "concept", None) or {}
    for prop in concept.get("property") or []:
        if prop.get("code") == key and prop.get("valueString"):
            return str(prop["valueString"])
    return None


def _display_code(node) -> str:
    display = getattr(node, "display_type", None)
    if display is not None:
        return str(getattr(display, "code", display) or "")
    if isinstance(node, TriccSequence):
        return str(node.type or "")
    arch = get_archetype(node)
    return str(getattr(arch, "code", "") or "") if arch else ""


def _concept_type(node) -> str:
    explicit = _node_attr(node, "concept_type")
    if explicit:
        return explicit
    code = _display_code(node)
    if code in ("integer", "decimal", "text", "date", "select_one", "select_one yesno", "select_multiple"):
        return "finding"
    if code in ("proposed_diagnosis",):
        return "diagnosis"
    if code in ("calculate",):
        return "calculation"
    return "misc"


def classify_extraction(node) -> Optional[str]:
    if isinstance(node, TriccSequence):
        return None
    code = _display_code(node)
    if code in _SKIP_DISPLAY:
        return None
    if code == "proposed_diagnosis" or code == "select_accept":
        return "proposed_condition"
    if code == "diagnosis":
        return None
    ct = _concept_type(node).lower().strip().replace("_", "-")
    if ct in _SKIP_CONCEPT_TYPES:
        return None
    if ct.startswith("diagnosis") and code not in ("proposed_diagnosis", "select_accept"):
        return None
    if code == "calculate":
        return None
    if not isinstance(node, TriccTask):
        return None
    if ct in _OBSERVATION_CONCEPT_TYPES or code in (
        "integer",
        "decimal",
        "text",
        "date",
        "select_one",
        "select_one yesno",
        "select_multiple",
    ):
        return "observation"
    return None


def _item_type_for(node, kind: str) -> str:
    code = _display_code(node)
    mapping = {
        "integer": "integer",
        "decimal": "decimal",
        "text": "string",
        "date": "date",
        "select_one": "choice",
        "select_one yesno": "boolean",
        "select_multiple": "choice",
        "calculate": "string",
        "proposed_diagnosis": "boolean",
    }
    item_type = mapping.get(code, "string")
    expr = getattr(node, "expression", None)
    if item_type in ("string", "choice") and isinstance(expr, TriccOperation) and expr.operator in RETURNS_BOOLEAN:
        item_type = "boolean"
    if kind in ("proposed_condition", "accept_condition"):
        item_type = "boolean"
    return item_type


def build_extraction_rule(node, default_code_system: str = DEFAULT_CODE_SYSTEM) -> Optional[ExtractionRule]:
    kind = classify_extraction(node)
    if kind is None:
        return None
    try:
        link_id = get_export_name(node)
    except Exception:
        link_id = getattr(node, "code", None)
    if not link_id:
        return None
    concept_code = _node_attr(node, "save") or getattr(node, "code", None) or link_id
    display = getattr(node, "display", None) or concept_code
    item_type = _item_type_for(node, kind)
    repeat = None
    attrs = getattr(node, "attributes", None) or {}
    if attrs.get("repeat") not in (None, "", 1, "1"):
        try:
            repeat = int(attrs["repeat"])
        except (TypeError, ValueError):
            repeat = None
    system = getattr(node, "system", None) or "default"
    if system and system != "default":
        code_system_url = f"http://example.com/fhir/CodeSystem/{system}"
    else:
        code_system_url = default_code_system
    return ExtractionRule(
        link_id=str(link_id),
        concept_code=str(concept_code),
        display=str(display),
        concept_type=_concept_type(node),
        kind=kind,
        qr_value_field=QR_VALUE_FIELD.get(item_type, "valueString"),
        item_type=item_type,
        repeat=repeat,
        code_system_url=code_system_url,
        group_name=_group_name("extract", str(concept_code)),
        only_when_true=False,
        link_ids=[str(link_id)],
    )


def apply_questionnaire_item_to_rule(rule: ExtractionRule, item: Optional[dict]) -> ExtractionRule:
    if not item or rule.kind != "observation":
        return rule
    if item.get("type") == "boolean":
        rule.item_type = "boolean"
        rule.qr_value_field = "valueBoolean"
        hidden = any(
            (ext or {}).get("url") == SDC_QUESTIONNAIRE_HIDDEN
            for ext in (item.get("extension") or [])
        )
        if hidden:
            rule.only_when_true = True
    return rule


def _cc(system: str, code: str, display: str) -> str:
    return f"cc('{_fml_escape(system)}', '{_fml_escape(code)}', '{_fml_escape(display)}')"


def _obs_value_rules(rule: ExtractionRule) -> List[str]:
    if rule.only_when_true:
        return ['      src -> tgt.value = true "value";']
    field = rule.qr_value_field
    if field == "valueCoding":
        return [
            "      answer.value : Coding as coding -> tgt.value = create('CodeableConcept') as cc then {",
            '        coding -> cc.coding = coding "coding";',
            '      } "value";',
        ]
    if field == "valueDecimal":
        return [
            "      answer.value : decimal as val -> tgt.value = create('Quantity') as qty then {",
            '        val -> qty.value = val "qtyValue";',
            '      } "value";',
        ]
    type_name = {
        "valueBoolean": "boolean",
        "valueInteger": "integer",
        "valueString": "string",
        "valueDate": "date",
        "valueDateTime": "dateTime",
        "valueQuantity": "Quantity",
    }.get(field, "string")
    return [f'      answer.value : {type_name} as val -> tgt.value = val "value";']


def _create_resource_entry(resource_type: str, inner: Iterable[str]) -> List[str]:
    lines = [
        "  src -> bundle.entry as entry then {",
        "    src -> entry.request as req then {",
        "      src -> req.method = 'POST' \"method\";",
        f"      src -> req.url = '{resource_type}' \"url\";",
        '    } "req";',
        f"    src -> entry.resource = create('{resource_type}') as tgt then {{",
        '      src.subject as subject -> tgt.subject = subject "subject";',
        '      src.encounter as enc -> tgt.encounter = enc "encounter";',
    ]
    lines.extend(inner)
    lines.append('    } "resource";')
    lines.append('  } "entry";')
    return lines


def _observation_group(rule: ExtractionRule) -> str:
    inner = [
        "      src -> tgt.status = 'final' \"status\";",
        f"      src -> tgt.code = {_cc(rule.code_system_url, rule.concept_code, rule.display)} \"code\";",
        '      src.authored as authored -> tgt.effective = authored "effective";',
    ]
    inner.extend(_obs_value_rules(rule))
    body = "\n".join(_create_resource_entry("Observation", inner))
    return (
        f"group {rule.group_name}"
        f"(source answer, source src : QuestionnaireResponse, target bundle : Bundle) {{\n"
        f"{body}\n"
        f"}}\n"
    )


def _condition_group(rule: ExtractionRule, verification: str, clinical: str, group_name: str) -> str:
    inner = [
        f"      src -> tgt.clinicalStatus = {_cc(CONDITION_CLINICAL_SYSTEM, clinical, clinical)} \"clinical\";",
        f"      src -> tgt.verificationStatus = {_cc(CONDITION_VERIFICATION_SYSTEM, verification, verification)} \"verification\";",
        f"      src -> tgt.category = {_cc(CONDITION_CATEGORY_SYSTEM, 'encounter-diagnosis', 'Encounter Diagnosis')} \"category\";",
        f"      src -> tgt.code = {_cc(rule.code_system_url, rule.concept_code, rule.display)} \"code\";",
        '      src.authored as authored -> tgt.recordedDate = authored "recordedDate";',
    ]
    body = "\n".join(_create_resource_entry("Condition", inner))
    return (
        f"group {group_name}"
        f"(source answer, source src : QuestionnaireResponse, target bundle : Bundle) {{\n"
        f"{body}\n"
        f"}}\n"
    )


def _dispatch_block(link_id: str, group_name: str, extra_where: str = "") -> str:
    where = f"linkId = '{link_id}'"
    if extra_where:
        where = f"{where} and {extra_where}"
    return (
        f"  item as q where({where}) then {{\n"
        f"    q.answer as answer then {group_name}(answer, src, bundle) \"answer\";\n"
        f'  }} "{group_name}";'
    )


def build_extraction_fml(rules: List[ExtractionRule], url: str, name: str) -> str:
    uses = [
        f'map "{url}" = \'{name}\'',
        "",
        'uses "http://hl7.org/fhir/StructureDefinition/QuestionnaireResponse" as source',
        'uses "http://hl7.org/fhir/StructureDefinition/Bundle" as target',
        'uses "http://hl7.org/fhir/StructureDefinition/Observation" as target',
        'uses "http://hl7.org/fhir/StructureDefinition/Condition" as target',
        "",
        "group extract(source src : QuestionnaireResponse, target bundle : Bundle) {",
        "  src -> bundle.type = 'transaction' \"type\";",
        '  src.item as item then extractItems(item, src, bundle) "walkItems";',
        "}",
        "",
        "group extractItems(source item, source src : QuestionnaireResponse, target bundle : Bundle) {",
        '  item.item as child then extractItems(child, src, bundle) "walkChildren";',
    ]
    for rule in rules:
        extra = "answer.valueBoolean = true" if rule.kind != "observation" or rule.only_when_true else ""
        if rule.kind == "observation" and not rule.only_when_true:
            extra = ""
        if rule.kind == "proposed_condition":
            extra = "answer.valueBoolean = true"
        uses.append(_dispatch_block(_fml_escape(rule.link_id), rule.group_name, extra))
    uses.append("}")
    uses.append("")
    groups: List[str] = []
    for rule in rules:
        if rule.kind == "observation":
            groups.append(_observation_group(rule))
        elif rule.kind == "proposed_condition":
            groups.append(_condition_group(rule, "provisional", "active", rule.group_name))
    return "\n".join(uses) + "\n" + "\n".join(groups)


def build_extraction_structuremap(
    rules: List[ExtractionRule],
    form_id: str,
    process: str,
    base_url: str,
    version: str = "1.0.0",
) -> dict:
    sm_id = fhir_resource_id(form_id, "StructureMap", process, "extract")
    sm_name = to_fhir_id(form_id, process, "extract").replace("-", "_")
    url = f"{base_url.rstrip('/')}/StructureMap/{sm_id}"
    fml = build_extraction_fml(rules, url, sm_id)
    dispatch_rules = []
    for rule in rules:
        condition = f"linkId = '{_fml_escape(rule.link_id)}'"
        if rule.kind != "observation" or rule.only_when_true:
            condition = f"{condition} and answer.valueBoolean = true"
        dispatch_rules.append(
            {
                "name": rule.group_name,
                "source": [{"context": "item", "condition": condition}],
                "dependent": [{"name": rule.group_name, "variable": ["answer", "src", "bundle"]}],
            }
        )
    return {
        "resourceType": "StructureMap",
        "id": sm_id,
        "url": url,
        "name": sm_name,
        "title": f"Extract {process} QuestionnaireResponse",
        "version": version or "1.0.0",
        "status": "active",
        "description": (
            f"QuestionnaireResponse → transaction Bundle for process '{process}'."
        ),
        "structure": [
            {"url": "http://hl7.org/fhir/StructureDefinition/QuestionnaireResponse", "mode": "source"},
            {"url": "http://hl7.org/fhir/StructureDefinition/Bundle", "mode": "target"},
        ],
        "group": [
            {
                "name": "extract",
                "typeMode": "none",
                "input": [
                    {"name": "src", "type": "QuestionnaireResponse", "mode": "source"},
                    {"name": "bundle", "type": "Bundle", "mode": "target"},
                ],
                "rule": [
                    {
                        "name": "walkItems",
                        "source": [{"context": "src", "element": "item", "variable": "item"}],
                        "dependent": [
                            {"name": "extractItems", "variable": ["item", "src", "bundle"]}
                        ],
                    }
                ],
            },
            {
                "name": "extractItems",
                "typeMode": "none",
                "input": [
                    {"name": "item", "mode": "source"},
                    {"name": "src", "type": "QuestionnaireResponse", "mode": "source"},
                    {"name": "bundle", "type": "Bundle", "mode": "target"},
                ],
                "rule": dispatch_rules,
            },
        ],
        "text": {
            "status": "generated",
            "div": f'<div xmlns="http://www.w3.org/1999/xhtml"><pre>{_xml_escape(fml)}</pre></div>',
        },
        "_fml": fml,
    }


def target_structuremap_extension(canonical_url: str) -> dict:
    return {"url": SDC_EXT_TARGET_STRUCTUREMAP, "valueCanonical": canonical_url}
