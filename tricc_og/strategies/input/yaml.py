"""
YAML Input Strategy for tricc_og.

Loads the same fixture format as tricc_oo (one or more activity documents)
into NetworkX MultiDiGraphs with scv() node keys.

A document rooted at `type: start` becomes a TriccSegment (main start).
A document rooted at `type: activity_start` becomes a TriccActivity.
If the file does not author an intervention, a default one wraps all segments.
"""

from __future__ import annotations

import logging
import os
from typing import Any, Dict, List, Optional, Union

import yaml

from tricc_og.builders.diagnosis_workflow import add_determine_diagnosis_segment
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from tricc_og.builders.datadictionnary import add_yeno_concepts, init_codesystem
from tricc_og.builders.yaml_to_tricc import (
    assemble_default_intervention,
    create_container_from_yaml,
    link_goto_nodes,
    yaml_node_scvs,
)
from tricc_og.models.base import TriccIntervention, TriccSegment
from tricc_og.models.project import TriccProject
from tricc_og.strategies.input.base_input_strategy import BaseInputStrategy

logger = logging.getLogger("default")


ConceptRef = Union[str, Dict[str, Any]]


class YamlOption(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    id: str
    name: Optional[str] = None
    label: Optional[Union[str, Dict[str, str]]] = None
    relevance: Optional[str] = None
    concept: Optional[ConceptRef] = None
    is_none: Optional[bool] = None


class YamlNode(BaseModel):
    """One node. Unknown keys (``ui`` and other editor data) are ignored."""

    model_config = ConfigDict(populate_by_name=True)

    id: str
    type: str
    name: Optional[str] = None
    label: Optional[Union[str, Dict[str, str]]] = None
    process: Optional[str] = None
    #: a boolean, or a CQL expression (required when true)
    required: Optional[Union[bool, str]] = None
    relevance: Optional[str] = None
    calculate: Optional[str] = None
    expression: Optional[str] = None
    reference: Optional[str] = None
    default: Optional[Union[str, int, float, bool]] = None
    save: Optional[str] = None
    min: Optional[Union[int, float]] = None
    max: Optional[Union[int, float]] = None
    options: List[YamlOption] = Field(default_factory=list)
    link: Optional[str] = None
    #: block call arguments ``{param: value}``
    args: Optional[Dict[str, Any]] = None
    instance: Optional[int] = None
    repeat: Optional[int] = None
    context: Optional[str] = None
    period: Optional[str] = None
    source: Optional[str] = None
    form_id: Optional[str] = Field(default=None, alias="formId")
    hint: Optional[Union[str, Dict[str, str]]] = None
    help: Optional[Union[str, Dict[str, str]]] = None
    data_type: Optional[str] = None
    concept_type: Optional[str] = None
    concept: Optional[ConceptRef] = None
    static: Optional[bool] = None
    page: Optional[bool] = None
    as_group: Optional[bool] = Field(default=None, alias="asGroup")
    group: Optional[str] = None
    unit: Optional[str] = None
    unit_system: Optional[str] = None
    unit_code: Optional[str] = None
    severity: Optional[str] = None
    remote_reference: Optional[str] = None
    trigger: Optional[str] = None
    priority: Optional[Union[int, float, str]] = None
    # create_task (pass-through for now)
    intervention: Optional[str] = None
    condition: Optional[str] = None


class YamlEdge(BaseModel):
    id: Optional[str] = None
    source: str
    target: str
    value: Optional[str] = None


class YamlGroup(BaseModel):
    """A frame on the canvas that becomes an export group (oo 20261009)."""

    model_config = ConfigDict(populate_by_name=True)

    id: str
    name: Optional[str] = None
    label: Optional[Union[str, Dict[str, str]]] = None
    parent: Optional[str] = None
    page: Optional[bool] = None
    as_group: Optional[bool] = Field(default=None, alias="asGroup")


class YamlParam(BaseModel):
    name: str
    type: str = "string"
    options: Optional[List[Any]] = None
    default: Optional[Any] = None
    required: Optional[bool] = None


class YamlActivity(BaseModel):
    """One YAML document. Equivalent to one draw.io page/tab."""

    model_config = ConfigDict(populate_by_name=True)

    id: str
    title: Optional[str] = None
    #: only a declared process makes a start page (oo fix 20261203-yaml-called-activity-not-main)
    process: Optional[str] = None
    name: Optional[str] = None
    intent: Optional[str] = None
    nodes: List[YamlNode]
    edges: List[YamlEdge] = Field(default_factory=list)
    groups: List[YamlGroup] = Field(default_factory=list)
    params: List[YamlParam] = Field(default_factory=list)
    #: None: every field is an output; []: none
    outputs: Optional[List[str]] = None
    requires: Optional[List[ConceptRef]] = None
    extension: Optional[Any] = None
    form_id: Optional[str] = Field(default=None, alias="formId")
    applicability: Optional[str] = None
    # Optional override: segment | activity | intervention
    kind: Optional[str] = None
    intervention: Optional[str] = None


class YamlStrategy(BaseInputStrategy):
    processes = ["main"]

    def new_project(self, media_path) -> TriccProject:
        code = self.code or "yaml"
        display = self.display or "YAML project"
        project = TriccProject(
            code=code,
            display=display,
            media_path=media_path,
        )
        project.code_systems[code] = init_codesystem(code, display)
        project.code_systems["default"] = project.code_systems[code]
        project.value_sets["yesno"] = add_yeno_concepts(project.code_systems[code])
        return project

    def execute(self, files, media_path, project: Optional[TriccProject] = None) -> Optional[TriccProject]:
        """Load YAML activities. ``project`` lets the runner load terminology first."""
        if project is None:
            project = self.new_project(media_path)
        seen_ids = {c.attributes.get("id") for c in project.iter_graph_containers()}
        pages = []

        for raw in self._load_contents(files):
            if not raw or not str(raw).strip():
                continue
            try:
                loaded_docs = list(yaml.safe_load_all(raw))
            except yaml.YAMLError as exc:
                logger.error(f"Failed to parse YAML content: {exc}")
                raise

            for loaded in loaded_docs:
                if not loaded:
                    continue
                activities_data: List[Dict[str, Any]] = (
                    loaded if isinstance(loaded, list) else [loaded]
                )
                for act_dict in activities_data:
                    if not act_dict:
                        continue
                    try:
                        yaml_activity = YamlActivity(**act_dict)
                    except ValidationError as exc:
                        logger.error(f"Invalid YAML activity definition: {exc}")
                        raise

                    if yaml_activity.id in seen_ids:
                        # the same file listed twice (e.g. a shared glob) is read once
                        logger.warning(f"activity {yaml_activity.id} already loaded; skipped")
                        continue
                    seen_ids.add(yaml_activity.id)
                    pages.append(yaml_activity)

        # every page's node scvs first: a page never takes the scv of a node (15, Q5)
        reserved = set().union(*(yaml_node_scvs(page) for page in pages))
        for yaml_activity in pages:
            container = create_container_from_yaml(project, yaml_activity, reserved)
            if container is None:
                continue
            project.activities[container.scv()] = container
            if isinstance(container, TriccSegment):
                project.register_segment(container)
            elif isinstance(container, TriccIntervention):
                project.interventions[container.scv()] = container
            elif yaml_activity.intervention:
                container.attributes["intervention"] = yaml_activity.intervention

        link_goto_nodes(project)
        add_determine_diagnosis_segment(project)
        assemble_default_intervention(project)
        return project if project.activities or project.segments else None

    def _load_contents(self, files) -> List[str]:
        contents = []
        for item in files or []:
            if item and os.path.isfile(item):
                with open(item, encoding="utf-8") as handle:
                    contents.append(handle.read())
            elif item and isinstance(item, str):
                contents.append(item)
        if not contents and self.input_path:
            path = self.input_path
            if isinstance(path, list):
                return self._load_contents(path)
            if os.path.isfile(path):
                with open(path, encoding="utf-8") as handle:
                    contents.append(handle.read())
        return contents
