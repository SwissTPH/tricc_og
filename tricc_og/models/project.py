from typing import Any, Dict, List, Optional, Union, Set, Iterator, Annotated
from pydantic import BaseModel, Field, field_validator
from tricc_og.models.base import (
    TriccBaseAbstractModel,
    TriccContext,
    TriccActivity,
    TriccSegment,
    TriccIntervention,
)
from tricc_og.models.tricc import TriccNodeType
from tricc_og.models.ordered_set import OrderedSet


class TriccProject(TriccBaseAbstractModel, TriccContext):
    title: str = "My project"
    description: str = ""
    lang_code: str = "en"
    # process names in CPG / author order (strings, not refs)
    order: List[str] = Field(default_factory=list)
    # process name -> segment(s) authored with a main start
    segments: Dict[str, List[TriccSegment]] = Field(default_factory=dict)
    # transformed containers (OrderedSet[TriccActivity]), in the order the transform adds
    # them, so every consumer iterates them the same way in every run (migration/23)
    implementations: OrderedSet = Field(default_factory=OrderedSet)
    # authored activities (activity_start pages) and also segments (for graph walks)
    activities: Dict[str, TriccActivity] = Field(default_factory=dict)
    # schedulable units; empty until input assemble or an authored intervention
    interventions: Dict[str, TriccIntervention] = Field(default_factory=dict)
    # list of context:
    contexts : Set[TriccContext] = Field(default_factory=set)
    # TODO manage trad properly
    def get_keyword_trad(self, keyword):
        return keyword
    # dict of code_system_id: codesystem
    code_systems: Dict[str, dict] = {}
    # dict of valueset_id: valueset
    value_sets: Dict[str, dict] = {}
    media_path: str = None
    #: concept code -> CodeSystem concept (with ``_system``), from ``tricc.yaml`` terminology
    terminology: Dict[str, Any] = Field(default_factory=dict)
    #: ``tricc.yaml`` (TriccProjectConfig) and the intervention being built, when any
    config: Any = None
    intervention: Any = None
    #: decision table id -> DecisionTable (task 18)
    decision_tables: Dict[str, Any] = Field(default_factory=dict)
    parameters: Dict[str, Any] = Field(default_factory=dict)

    @field_validator("implementations", mode="before")
    @classmethod
    def _ordered_implementations(cls, value):
        if value is None:
            return OrderedSet()
        return value if isinstance(value, OrderedSet) else OrderedSet(value)

    def form_name(self) -> Optional[str]:
        """Name of the form in every output: the intervention ``name`` when declared."""
        if self.intervention is not None:
            return self.intervention.intervention_name()
        return None

    def iter_graph_containers(self) -> Iterator[TriccActivity]:
        """Activities and segments (unique by scv). Interventions are separate."""
        seen = set()
        for container in self.activities.values():
            if container.scv() not in seen:
                seen.add(container.scv())
                yield container
        for segs in self.segments.values():
            for segment in segs:
                if segment.scv() not in seen:
                    seen.add(segment.scv())
                    yield segment

    def get_by_authored_id(self, authored_id: str) -> Optional[TriccActivity]:
        """Lookup a segment, activity, or intervention by YAML/drawio id or code."""
        for container in self.iter_graph_containers():
            if container.attributes.get("id") == authored_id or container.code == authored_id:
                return container
        for intervention in self.interventions.values():
            if intervention.attributes.get("id") == authored_id or intervention.code == authored_id:
                return intervention
        return None

    def register_segment(self, segment: TriccSegment) -> None:
        process = segment.trigger or segment.code or "main"
        self.segments.setdefault(process, [])
        if segment not in self.segments[process]:
            self.segments[process].append(segment)
        self.activities[segment.scv()] = segment
        if process not in self.order:
            self.order.append(process)

    class Config:
        # Allow arbitrary types for validation
        arbitrary_types_allowed = True

    def get_context(self, system, code, version=None):
        for context in self.contexts:
            if (
                code == context.code and
                system == context.system and
                version == context.version
            ):
                return context
        context = TriccContext(
                code=code,
                system=system,
                display=code,
            )
        if version:
            context.version = version
        self.contexts.add(context)
        return context