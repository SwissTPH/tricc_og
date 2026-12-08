"""OpenSRP / FHIR-Core export.

Questionnaires (FHIRStrategy) plus one Intervention PlanDefinition with an
``available-care`` wrapper action, nested per-process actions, Composition
package layout, and RelatedPerson contract.

StructureMap / CQL libraries remain later work.
"""

from __future__ import annotations

import datetime
import json
import logging
import os
from pathlib import Path
from typing import Dict, List, Optional

from tricc_og.builders.fhir.ids import (
    fhir_resource_id,
    readable_resource_filename,
    to_fhir_id,
)
from tricc_og.builders.fhir.structuremap import target_structuremap_extension
from tricc_og.strategies.export.fhir_form import DEFAULT_BASE_URL, FHIRStrategy
from tricc_og.strategies.input.base_input_strategy import COMMON_PROCESS

logger = logging.getLogger("default")

AVAILABLE_CARE_NAMED_EVENT = "available-care"
OPENSRP_PLANDEFINITION_PROFILE = "http://hl7.org/fhir/StructureDefinition/PlanDefinition"
OPENSRP_COMPOSITION_PROFILE = "http://hl7.org/fhir/StructureDefinition/Composition"
OPENSRP_QUESTIONNAIRE_PROFILE = (
    "http://hl7.org/fhir/uv/sdc/StructureDefinition/sdc-questionnaire"
)
FHIRCORE_EXT_PLAN_DEFINITIONS = (
    "http://hl7.org/fhir/uv/sdc/StructureDefinition/sdc-questionnaire-planDefinitions"
)
APP_ID_TAG_SYSTEM = "https://smartregister.org/app-id"
DEFAULT_OPENSRP_APP_ID = "cdss"

PROCESS_ORDER = {name: (i + 1) * 10 for i, name in enumerate(COMMON_PROCESS)}

RELATED_PERSON_CONTRACT = {
    "version": "1.0.0",
    "identifier": {
        "use": "secondary",
        "type_system": "http://terminology.hl7.org/CodeSystem/v2-0203",
        "type_code": "PI",
        "system": "urn:ietf:rfc:3986",
        "value_pattern": "Patient/{id} | absolute Patient URL",
    },
    "relationship_roles": {
        "mother": {"system": "http://terminology.hl7.org/CodeSystem/v3-RoleCode", "code": "MTH"},
        "father": {"system": "http://terminology.hl7.org/CodeSystem/v3-RoleCode", "code": "FTH"},
        "guardian": {"system": "http://terminology.hl7.org/CodeSystem/v3-RoleClass", "code": "GUARD"},
    },
}


class OpenSRPStrategy(FHIRStrategy):
    """FHIR Questionnaire + Intervention PlanDefinition + Composition package."""

    def __init__(self, project, output_path, in_strategy=None, base_url: str = DEFAULT_BASE_URL):
        super().__init__(project, output_path, in_strategy=in_strategy, base_url=base_url)
        self.plan_definitions: Dict[str, dict] = {}
        self.composition: Optional[dict] = None
        self.process_chain: List[str] = []
        self.package_dir: Optional[str] = None
        self.app_id: str = (
            os.environ.get("OPENSRP_APP_ID")
            or os.environ.get("FHIR_APP_ID")
            or DEFAULT_OPENSRP_APP_ID
        ).strip() or DEFAULT_OPENSRP_APP_ID

    def _write_questionnaire_file(self, questionnaire, qid):
        # Package writer emits readable names under questionnaire/.
        return

    def _write_terminology(self):
        dest = os.path.join(self.package_dir or self.output_path, "code-system")
        os.makedirs(dest, exist_ok=True)
        orig = self.output_path
        self.output_path = dest
        try:
            super()._write_terminology()
        finally:
            self.output_path = orig

    def execute(self, processes=None):
        form_id = self.project.code or "opensrp"
        self.package_dir = os.path.join(self.output_path, form_id)
        qdir = os.path.join(self.package_dir, "questionnaire")
        os.makedirs(qdir, exist_ok=True)
        orig = self.output_path
        self.output_path = qdir
        super().execute(processes=processes)
        self.output_path = orig

        self._prune_empty_questionnaires()
        self.process_chain = [
            q.get("_process") or key for key, q in self.questionnaires.items()
        ]
        version = datetime.datetime.now().strftime("%Y%m%d%H%M")
        if self.process_chain:
            pd = self.generate_intervention_plandefinition(version)
            self.plan_definitions["intervention"] = pd
            for key, q in self.questionnaires.items():
                process = q.get("_process") or key
                self._wire_questionnaire_extensions(key, pd)
        self.composition = self.generate_composition(version)
        self._stamp_package_app_id_tags()
        self._write_package(version)
        return self.questionnaires

    @staticmethod
    def is_questionnaire_empty(q: Optional[dict]) -> bool:
        """Empty when no item other than (nested) empty groups is left
        (oo fix/20260909-opensrp-empty-main-questionnaire-dangling-library)."""
        if not isinstance(q, dict):
            return True

        def has_content(items) -> bool:
            for item in items or []:
                if item.get("type") != "group" or has_content(item.get("item")):
                    return True
            return False

        return not has_content(q.get("item"))

    def _prune_empty_questionnaires(self) -> None:
        empty = [k for k, q in list(self.questionnaires.items()) if self.is_questionnaire_empty(q)]
        for key in empty:
            logger.warning("OpenSRPStrategy: dropping empty Questionnaire '%s'", key)
            del self.questionnaires[key]

    def _process_order(self, process: str, assigned: Dict[str, int]) -> int:
        order = PROCESS_ORDER.get(process)
        if order is not None:
            return order
        if process not in assigned:
            base = max(PROCESS_ORDER.values()) if PROCESS_ORDER else 0
            taken = set(PROCESS_ORDER.values()) | set(assigned.values())
            next_order = base + 10
            while next_order in taken:
                next_order += 10
            assigned[process] = next_order
        return assigned[process]

    def generate_intervention_plandefinition(self, version: str) -> dict:
        form_label = self.project.code or "intervention"
        pd_id = fhir_resource_id(form_label, "PlanDefinition", "intervention")
        pd_name = to_fhir_id(form_label, "intervention", "PD")
        child_actions: List[dict] = []
        custom_orders: Dict[str, int] = {}
        for key, q in self.questionnaires.items():
            process = q.get("_process") or key
            trigger_code = process if process in COMMON_PROCESS else process or "registration"
            q_url = q.get("url")
            q_title = q.get("title") or q.get("name")
            process_title = str(process).replace("-", " ").replace("_", " ").title()
            child_actions.append(
                {
                    "id": fhir_resource_id(form_label, "action", process),
                    "title": q_title or f"Launch {process_title}",
                    "description": f"Intervention / process: {process}",
                    "trigger": [{"type": "named-event", "name": trigger_code}],
                    "extension": [
                        {
                            "url": f"{self.base_url}/StructureDefinition/tricc-process",
                            "valueString": process,
                        },
                        {
                            "url": f"{self.base_url}/StructureDefinition/tricc-process-order",
                            "valueInteger": self._process_order(process, custom_orders),
                        },
                    ],
                    "definitionCanonical": q_url,
                }
            )
        wrapper = {
            "id": "available-care",
            "title": f"{form_label} – Available care",
            "trigger": [{"type": "named-event", "name": AVAILABLE_CARE_NAMED_EVENT}],
            "action": child_actions,
        }
        return {
            "resourceType": "PlanDefinition",
            "id": pd_id,
            "meta": {"profile": [OPENSRP_PLANDEFINITION_PROFILE]},
            "url": f"{self.base_url}/PlanDefinition/{pd_id}",
            "name": pd_name,
            "title": f"{form_label} – Intervention",
            "version": version or "1.0.0",
            "status": "active",
            "experimental": False,
            "type": {
                "coding": [
                    {
                        "system": "http://terminology.hl7.org/CodeSystem/plan-definition-type",
                        "code": "clinical-protocol",
                    }
                ]
            },
            "action": [wrapper],
        }

    def generate_composition(self, version: str) -> dict:
        form_label = self.project.code or "opensrp"
        comp_id = fhir_resource_id(form_label, "Composition", "package")
        sections = []
        q_entries = [
            {"reference": f"Questionnaire/{q['id']}"}
            for q in self.questionnaires.values()
        ]
        if q_entries:
            sections.append(
                {
                    "title": "Questionnaires",
                    "code": {
                        "coding": [
                            {"system": "http://hl7.org/fhir/resource-types", "code": "Questionnaire"}
                        ]
                    },
                    "entry": q_entries,
                }
            )
        pd_entries = [
            {"reference": f"PlanDefinition/{pd['id']}"}
            for pd in self.plan_definitions.values()
        ]
        if pd_entries:
            sections.append(
                {
                    "title": "PlanDefinitions",
                    "code": {
                        "coding": [
                            {"system": "http://hl7.org/fhir/resource-types", "code": "PlanDefinition"}
                        ]
                    },
                    "entry": pd_entries,
                }
            )
        vs_entries = [
            {"reference": f"ValueSet/{vs.get('id') or vs.get('name') or key}"}
            for key, vs in (self.project.value_sets or {}).items()
            if isinstance(vs, dict)
        ]
        if vs_entries:
            sections.append(
                {
                    "title": "ValueSets",
                    "code": {
                        "coding": [
                            {"system": "http://hl7.org/fhir/resource-types", "code": "ValueSet"}
                        ]
                    },
                    "entry": vs_entries,
                }
            )
        cs_entries = [
            {"reference": f"CodeSystem/{cs.get('id') or key}"}
            for key, cs in (self.project.code_systems or {}).items()
            if isinstance(cs, dict)
        ]
        if cs_entries:
            sections.append(
                {
                    "title": "CodeSystems",
                    "code": {
                        "coding": [
                            {"system": "http://hl7.org/fhir/resource-types", "code": "CodeSystem"}
                        ]
                    },
                    "entry": cs_entries,
                }
            )
        sm_entries = [
            {"reference": f"StructureMap/{sm['id']}"}
            for sm in (self.extraction_maps or {}).values()
            if isinstance(sm, dict) and sm.get("id")
        ]
        if sm_entries:
            sections.append(
                {
                    "title": "StructureMaps",
                    "code": {
                        "coding": [
                            {"system": "http://hl7.org/fhir/resource-types", "code": "StructureMap"}
                        ]
                    },
                    "entry": sm_entries,
                }
            )
        return {
            "resourceType": "Composition",
            "id": comp_id,
            "meta": {"profile": [OPENSRP_COMPOSITION_PROFILE]},
            "url": f"{self.base_url}/Composition/{comp_id}",
            "identifier": {
                "system": self.base_url,
                "value": to_fhir_id(form_label, "composition"),
            },
            "status": "preliminary",
            "type": {
                "coding": [
                    {
                        "system": "http://hl7.org/fhir/ValueSet/doc-typecodes",
                        "code": "57016-8",
                        "display": "Privacy policy acknowledgement Document",
                    }
                ]
            },
            "date": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d"),
            "author": [{"display": "TRICC OpenSRPStrategy"}],
            "title": f"{form_label} Configuration Package",
            "section": sections,
        }

    def _wire_questionnaire_extensions(self, key: str, pd: dict) -> None:
        q = self.questionnaires.get(key)
        if q is None:
            return
        pd_url = f"{self.base_url}/PlanDefinition/{pd['id']}"
        extensions = q.setdefault("extension", [])
        if not any(e.get("url") == FHIRCORE_EXT_PLAN_DEFINITIONS for e in extensions):
            extensions.append(
                {"url": FHIRCORE_EXT_PLAN_DEFINITIONS, "valueReference": {"reference": pd_url}}
            )
        sm = (self.extraction_maps or {}).get(key)
        if isinstance(sm, dict) and sm.get("url"):
            if not any(
                e.get("url") == target_structuremap_extension(sm["url"])["url"]
                and e.get("valueCanonical") == sm["url"]
                for e in extensions
            ):
                extensions.append(target_structuremap_extension(sm["url"]))
        profiles = q.setdefault("meta", {}).setdefault("profile", [])
        if OPENSRP_QUESTIONNAIRE_PROFILE not in profiles:
            profiles.append(OPENSRP_QUESTIONNAIRE_PROFILE)

    def _stamp_package_app_id_tags(self) -> None:
        tag = {"system": APP_ID_TAG_SYSTEM, "code": self.app_id}
        resources = (
            list(self.questionnaires.values())
            + list(self.plan_definitions.values())
            + [sm for sm in (self.extraction_maps or {}).values() if isinstance(sm, dict)]
        )
        if self.composition:
            resources.append(self.composition)
        for resource in resources:
            if not isinstance(resource, dict):
                continue
            meta = resource.setdefault("meta", {})
            tags = meta.setdefault("tag", [])
            if not any(
                t.get("system") == APP_ID_TAG_SYSTEM and t.get("code") == self.app_id
                for t in tags
            ):
                tags.append(dict(tag))

    def _write_package(self, version: str) -> None:
        base = Path(self.package_dir)
        base.mkdir(parents=True, exist_ok=True)
        pd_dir = base / "plan-definition"
        pd_dir.mkdir(exist_ok=True)
        for process, pd in self.plan_definitions.items():
            fname = readable_resource_filename(
                pd, prefix="PlanDefinition", fallback=f"{process}-PD"
            )
            (pd_dir / fname).write_text(json.dumps(pd, indent=2, ensure_ascii=False))
        if self.composition:
            (base / "Composition.json").write_text(
                json.dumps(self.composition, indent=2, ensure_ascii=False)
            )
        qdir = base / "questionnaire"
        qdir.mkdir(exist_ok=True)
        for q in self.questionnaires.values():
            payload = {k: v for k, v in q.items() if not str(k).startswith("_")}
            fname = readable_resource_filename(
                payload, prefix="Questionnaire", fallback=payload.get("name") or "form"
            )
            (qdir / fname).write_text(json.dumps(payload, indent=2, ensure_ascii=False))
        sm_dir = base / "structure-map"
        if self.extraction_maps:
            sm_dir.mkdir(exist_ok=True)
            for key, sm in self.extraction_maps.items():
                payload = {k: v for k, v in sm.items() if not str(k).startswith("_")}
                fname = readable_resource_filename(
                    sm, prefix="StructureMap", fallback=f"{key}-extract"
                )
                (sm_dir / fname).write_text(json.dumps(payload, indent=2, ensure_ascii=False))
                fml = sm.get("_fml")
                if fml:
                    map_stem = fname[: -len(".json")] if fname.endswith(".json") else fname
                    (sm_dir / f"{map_stem}.map").write_text(fml)
        contract_dir = base / "contract"
        contract_dir.mkdir(exist_ok=True)
        (contract_dir / "related-person-contract.json").write_text(
            json.dumps(RELATED_PERSON_CONTRACT, indent=2)
        )
        logger.info("OpenSRPStrategy: exported package to %s (app_id=%s)", base, self.app_id)
