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
from pydantic import BaseModel, Field, ValidationError

from tricc_og.builders.datadictionnary import add_yeno_concepts, init_codesystem
from tricc_og.builders.yaml_to_tricc import (
    assemble_default_intervention,
    create_container_from_yaml,
    link_goto_nodes,
)
from tricc_og.models.base import TriccIntervention, TriccSegment
from tricc_og.models.project import TriccProject
from tricc_og.strategies.input.base_input_strategy import BaseInputStrategy

logger = logging.getLogger("default")


class YamlOption(BaseModel):
    id: str
    name: str
    label: str
    relevance: Optional[str] = None


class YamlNode(BaseModel):
    id: str
    type: str
    name: Optional[str] = None
    label: Optional[str] = None
    process: Optional[str] = None
    required: Optional[bool] = None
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
    instance: Optional[int] = None
    repeat: Optional[int] = None
    context: Optional[str] = None
    period: Optional[str] = None
    form_id: Optional[str] = None
    hint: Optional[str] = None
    help: Optional[str] = None
    data_type: Optional[str] = None
    concept_type: Optional[str] = None


class YamlEdge(BaseModel):
    source: str
    target: str
    value: Optional[str] = None


class YamlActivity(BaseModel):
    """One YAML document. Equivalent to one draw.io page/tab."""

    id: str
    title: str
    process: str = "main"
    nodes: List[YamlNode]
    edges: List[YamlEdge] = Field(default_factory=list)
    applicability: Optional[str] = None
    # Optional override: segment | activity | intervention
    kind: Optional[str] = None
    intervention: Optional[str] = None


class YamlStrategy(BaseInputStrategy):
    processes = ["main"]

    def execute(self, files, media_path) -> Optional[TriccProject]:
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

                    container = create_container_from_yaml(project, yaml_activity)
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
