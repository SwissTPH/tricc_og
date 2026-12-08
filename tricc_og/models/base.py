from typing import Any, Dict, List, Optional, Union, Set, Annotated
from pydantic import BaseModel, Field, field_validator
import logging
from networkx import MultiDiGraph
from strenum import StrEnum
from enum import auto
from tricc_og.models.tricc import TriccNodeType
from tricc_og.builders.utils import generate_id

TriccCode = Annotated[str, Field(pattern=r"^.+$")]
TriccSystem = Annotated[str, Field(pattern=r"^.+$")]
TriccVersion = Annotated[str, Field(pattern=r"^.+$")]
logger = logging.getLogger("default")


#: separates the instance from the code in an scv (``system|code|version::instance``)
SCV_INSTANCE_MARKER = "::"
#: separates the repeat, which follows the instance (``…::instance#repeat``)
SCV_REPEAT_MARKER = "#"


def to_scv_str(
    system, code, version=None, instance=None, with_instance=True, repeat=None
):
    """``system|code|version::instance#repeat``.

    ``instance`` and ``repeat`` are different questions and are not exclusive:

    - **instance** — the same data collection, which may land at different points
      of an intervention but must not happen twice. Its value **is inherited**:
      once collected, later instances reuse it.
    - **repeat** — a deliberate re-ask. Each distinct repeat value collects the
      data **again**, with **no inheritance** from the previous repeat, so the
      answer can differ (re-checking a fever after treatment).

    The ternary used to swallow the concatenation, so every node whose system was
    not "default" lost its version and instance: two instances of the same concept
    collapsed onto one graph key.
    """
    scv = f"{system}|{code}" if system != "default" else str(code)
    if version:
        scv += f"|{version}"
    if instance and with_instance:
        scv += f"{SCV_INSTANCE_MARKER}{instance}"
    if repeat:
        scv += f"{SCV_REPEAT_MARKER}{repeat}"
    return scv


class TriccRefMixin(BaseModel):
    
    system: TriccSystem = "default"
    code: TriccCode
    version: Union[TriccVersion, None] = None
    #: same collection, asked once, value inherited (see to_scv_str)
    instance: Union[int, None] = None
    #: deliberate re-ask, no inheritance from the previous repeat
    repeat: Union[int, None] = None
    display: str = None
    def get_name(self):
        return self.scv()
    
    def scv(self, with_instance=True):
        return to_scv_str(
            self.system,
            self.code,
            self.version,
            self.instance,
            with_instance=with_instance,
            repeat=self.repeat,
        )
    
    def __hash__(self):
        return hash(self.scv())
        # return hash(f"{self.__class__.__name__}{self.get_name()}")

    def __eq__(self, other):
        return self.__hash__() == other.__hash__()

    def __ne__(self, other):
        return not self.__eq__(other)


class TriccBaseAbstractModel(TriccRefMixin):

    def make_instance(self, **kwargs):
        logger.error(f"cannot create an instance of an abstract model ")



class TriccStatic(BaseModel):
    value: Union[str, float, int, bool]
    def __init__(self,value):
        super().__init__(value = value)
    def __eq__(self, other):
        if isinstance(other, self.__class__):
            return self.value == other.value
        else:
            return False

    def __ne__(self, other):
        return not self.__eq__(other)

    def __hash__(self):
        hash_value = hash(self.value)
        return hash_value
    def get_name(self):
        return self.value
    
    def __str__(self):
        return str(self.value)

     
class TriccReference(BaseModel):
    value: str

    def scv(self):
        return self.value

    def __hash__(self):
        return hash(self.value)

    def __init__(self, value):
        super().__init__(value=value)
    
    @classmethod
    def __get_validators__(cls):
        yield cls.validate

    @classmethod
    def validate(cls, v):
        if isinstance(v, cls):
            return v
        return cls(value=v)

class AttributesMixin(BaseModel):
    # authored attributes: text, refs, but also flags, lists and dicts (groups, params, args)
    attributes: Dict[str, Any] = {}


class TriccContext(TriccRefMixin, AttributesMixin):
    # context: SelfTriccMixinContext = None
    ...

CALCULATION_ATTR = [
    'applicability',
    'expression',
    'default'
]

class TriccBaseModel(TriccRefMixin, AttributesMixin):
    def __str__(self):
        return self.scv()
    def __repr__(self):
        return f"{self.scv()}: {self.display} ({self.context.scv() if self.context else ''}) ; expression:{self.expression}"
    # def scv(self):
    #     return f"{self.value_type.get_name()}:{self.get_name()}"

    instantiate: "TriccBaseModel" = None
    instances: List["TriccBaseModel"] = []
    context: TriccContext = None
    applicability: Union[str, "TriccOperation", TriccStatic, TriccReference] = None
    default: Union[str, "TriccOperation", TriccStatic, TriccReference] = None
    expression: Union[str, "TriccOperation", TriccStatic, TriccReference] = None
    display: str = ""
    #reference: str = ""
    
    
    class Config:
        # Allow arbitrary types for validation
        arbitrary_types_allowed = True

    def make_instance(self, sibling=False, **kwargs):
        instance = self.copy()
        # change the id to avoid collision of name
        if sibling and not self.instantiate:
            raise ValueError(
                f"cannot make a sibling of {self} because it does not instantiate anything"
            )
        instance.instantiate = self.instantiate if sibling else self
        instance.instance = instance.instantiate.get_next_instance()
        instance.instantiate.instances.append(instance)
        instance.attributes = {}
        for k, v in self.attributes.items():
            instance.attributes[k] = v
        # self.instances is share accross def and instances 
        return instance

    def get_next_instance(self):
        return len(self.instances) + 1

class TriccDataModel(TriccBaseAbstractModel):
    validator: Set["TriccOperation"] = set()  #


class TriccDataInputModel(TriccDataModel):
    criteria: "TriccOperation" = None  # search criteria


class FlowType(StrEnum):
    SEQUENCE = auto()  # and between left and rights
    ASSOCIATION = auto()  # left and one of the rights
    MANDATORY_ASSOCIATION = auto()
    MESSAGE = auto()
    OPTION = auto()


class TriccActivity(TriccBaseModel):
    
    def scv(self, with_instance=True):
        return super().scv(with_instance=True)
    
    # TODO: how to define the default/ main outputs
    data_inputs: Set[TriccDataInputModel] = set()
    process_output: "TriccOperation" = None
    data_outputs: Set[TriccDataModel] = set()
    # rules that should be used for conformance
    conformance_rules: Set["TriccOperation"] = set()
    elements: Set[TriccBaseModel] = set()
    graph: MultiDiGraph = Field(default_factory=MultiDiGraph)
    # starts (the container itself for activity_start / main start)
    starts: Set[TriccBaseModel] = Field(default_factory=set)
    trigger: str = None
    class Config:
        # Allow arbitrary types for validation
        arbitrary_types_allowed = True

    @field_validator("graph")
    @classmethod
    def validate_graph(cls, value):
        validate_graph(value)
        return value

    def make_instance(self, sibling=False, **kwargs):
        instance = super(TriccActivity, self).make_instance(sibling=sibling, **kwargs)
        # the base instance might be already expended
        #if sibling or len(self.instances) > 1:
        instance.attributes["expended"] = False
        instance.graph = MultiDiGraph()
        end_node = self.attributes.get("output", None)
        if end_node:
            instance.attributes['output'] = end_node.make_instance(sibling=sibling)
        else:
            ends = self.get_end_nodes()
            if len(ends) == 1:
                self.attributes['output'] = ends[0]
            elif len(ends) > 1:
                # generating a single end node for sequencing issues
                end_node = TriccSequence(
                    code=generate_id(f"end{self.scv()}"),
                    system=self.system,
                    type='end'
                )
                self.attributes['output'] = end_node
                self.graph.add_node(end_node.scv(), data=end_node)
                for end in ends:
                    add_flow(self.graph, self, end.scv(), end_node.scv())
            else:
                raise Exception(f"activity {self.scv()} have no ends")    
            instance.attributes['output'] = ends[0].make_instance(sibling=sibling)
            
        return instance

    # function that get the list of nodes that are "TriccSequence class and end type 
    # from the activity graph nodes data add activity.attributes.get("output", None) if exists
    def get_end_nodes(self):
        return [
            data['data'] for n, data in self.graph.nodes(data=True)
                if isinstance(data["data"], TriccSequence) 
                    and data["data"].type in ("end", "activity_end")
            ]
            
            
def validate_graph(value):
    # Add your custom validation logic here if needed
    if not isinstance(value, MultiDiGraph):
        raise ValueError("graph must be an instance of networkx.MultiDiGraph")
    return value


class TriccTask(TriccBaseModel):
    display_type: Optional[TriccRefMixin] = None
    concept: Optional[dict] = None

class TriccSequence(TriccBaseModel):
    type: str
    link: str = None
    pass

class TriccLogic(TriccBaseModel):
    pass


class TriccSegment(TriccActivity):
    """CPG-common-process container, authored with a main start.

    Same shape as TriccActivity (own graph, starts, make_instance) but a
    distinct class: a page rooted at `type: start` is a segment, a page
    rooted at `type: activity_start` is an activity. The main start node
    IS the segment (same pattern as activity_start IS the activity).
    `trigger` holds the process name (registration, main, …).
    """


class TriccIntervention(TriccActivity):
    """Schedulable unit of care.

    Graph container whose nodes are segments (and later schedule
    connectors). The intervention start IS the intervention itself.
    """


def to_scv_type(tricc_node_type):
    if isinstance(tricc_node_type, TriccNodeType):
        return TriccRefMixin(
            system='tricc_type',
            code=tricc_node_type
        )

