"""``tricc.yaml`` project configuration (tricc_oo feature/20260907-project-config,
20260915-intervention-start, 20261008-intervention-name-replaces-form-id).

The same file format as tricc_oo, so one clinical project folder builds with both.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Union

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class TriccStartWindow(BaseModel):
    before: Optional[str] = None
    after: Optional[str] = None


class TriccInterventionStart(BaseModel):
    """When a health worker can open the intervention."""

    model_config = ConfigDict(populate_by_name=True)

    on: str = Field(default="demand")
    intervention: Optional[str] = None
    condition: Optional[str] = None
    due: Optional[str] = None
    window: Optional[TriccStartWindow] = None

    @model_validator(mode="before")
    @classmethod
    def _yaml_on_key(cls, data):
        # YAML 1.1 reads an unquoted `on:` key as the boolean True
        if isinstance(data, dict) and True in data and "on" not in data:
            data = dict(data)
            data["on"] = data.pop(True)
        return data

    @field_validator("on")
    @classmethod
    def _known_trigger(cls, value):
        if value not in ("demand", "follow_up"):
            raise ValueError(f"start.on must be demand or follow_up, not {value!r}")
        return value


class TriccInterventionConfig(BaseModel):
    """One algorithm: built and exported on its own."""

    model_config = ConfigDict(extra="allow")

    id: str
    #: form name in every output; defaults to ``id``
    name: Optional[str] = None
    title: Optional[str] = None
    description: Optional[str] = None
    #: globs, or ``{InputStrategy: [globs]}``
    activity: Union[List[str], Dict[str, List[str]]] = Field(default_factory=list)
    start: Optional[Union[TriccInterventionStart, List[TriccInterventionStart]]] = None
    args: Dict[str, Any] = Field(default_factory=dict)
    requires: List[Any] = Field(default_factory=list)

    @model_validator(mode="before")
    @classmethod
    def _gone_keys(cls, data):
        if isinstance(data, dict):
            for key in ("kind", "applicability", "segment"):
                if key in data:
                    raise ValueError(
                        f"intervention {data.get('id')}: `{key}` is no longer valid, use `start`"
                    )
        return data

    def intervention_name(self) -> str:
        return self.name or self.id

    def starts(self) -> List[TriccInterventionStart]:
        if self.start is None:
            return [TriccInterventionStart()]
        return self.start if isinstance(self.start, list) else [self.start]


class TriccBlockConfig(BaseModel):
    id: str
    path: str


class TriccProjectConfig(BaseModel):
    model_config = ConfigDict(extra="allow")

    title: Optional[str] = None
    id: Optional[str] = None
    input_strategy: str = "DrawioStrategy"
    output_strategies: List[str] = Field(default_factory=lambda: ["XLSFormStrategy"])
    parameters: Dict[str, Any] = Field(default_factory=dict)
    terminology: List[str] = Field(default_factory=list)
    libraries: List[str] = Field(default_factory=list)
    decision_tables: List[str] = Field(default_factory=list)
    decision_table_max_inline_rows: int = 10
    simplify_expressions: bool = True
    aliases: Dict[str, Any] = Field(default_factory=dict)
    blocks: List[TriccBlockConfig] = Field(default_factory=list)
    default_code_system: Optional[str] = None
    calculate_code_system: Optional[str] = None
    retrieve_code_system: Optional[str] = None
    capabilities: List[Dict[str, Any]] = Field(default_factory=list)
    interventions: List[TriccInterventionConfig] = Field(default_factory=list)

    def default_language(self) -> str:
        languages = self.parameters.get("languages") or {}
        return languages.get("default") or "en"
