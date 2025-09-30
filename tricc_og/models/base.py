from typing import Dict, ForwardRef, List, Optional, Union, Set
from fhir.resources.codesystem import CodeSystem, CodeSystemConcept

from fhir.resources.valueset import ValueSet
from pydantic import BaseModel, constr, validator, Field
from tricc_og.models.operators import TriccOperator
import logging
from networkx import MultiDiGraph
from strenum import StrEnum
from enum import auto
from tricc_og.models.tricc import TriccNodeType
from tricc_og.models.ordered_set import OrderedSet
from tricc_og.builders.utils import generate_id
TriccCode = constr(pattern="^.+$")
TriccSystem = constr(pattern="^.+$")
TriccVersion = constr(pattern="^.+$")
logger = logging.getLogger("default")


def to_scv_str(system, code, version=None, instance=None, with_instance=True):
    return (
        f"{system}|{code}" # here it was a pipe but I was getting './tricc_oo/tests/data/tricc|medlacreator.xlsx' so changed. Not sure of other implications so comenting FIXME
        + (f"|{version}" if version else "")
        + (f"::{instance}" if instance and with_instance else "")
    )


class TriccRefMixin(BaseModel):
    
    system: TriccSystem = "default"
    code: TriccCode
    version: Union[TriccVersion, None] = None
    instance: int = None
    display: str = None
    def get_name(self):
        return self.scv()
    
    def scv(self,with_instance=True):
        return to_scv_str(
            self.system,
            self.code,
            self.version,
            self.instance,
            with_instance=with_instance
        )
    
    def __hash__(self):
        return hash(self.scv())
        # return hash(f"{self.__class__.__name__}{self.get_name()}")

    def __eq__(self, other):
        return self.__hash__() == other.__hash__()

    def __ne__(self, other):
        return not self.__eq__(other)


class ConceptMixIn():
    concept: CodeSystemConcept = None
    def __str__(self):     
        return self.concept.code if self.concept else ''                                                
    



class DisplayTypeMixIn():
    display_type: CodeSystemConcept = None
    def __str__(self):
        return self.display_type.scv()    
                                                
    
    #related_concept : List[Dict[str,CodeSystemConcept]]


class TriccBaseAbstractModel(TriccRefMixin, ConceptMixIn):

    def make_instance(self, **kwargs):
        logger.error(f"cannot create an instance of an abstract model ")

# Define a forward reference to refer to the class being defined
FwTriccBaseModel = ForwardRef("TriccBaseModel")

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



FwTriccOperation = ForwardRef("TriccOperation")

class TriccOperation(BaseModel):
    tricc_type: TriccNodeType = TriccNodeType.operation
    operator: TriccOperator = TriccOperator.NATIVE
    reference: List[Union[FwTriccOperation, TriccReference, TriccStatic, FwTriccBaseModel, str]] = []
    @validator('reference', pre=True, each_item=True)
    def validate_reference_items(cls, v):
        if isinstance(v, (TriccOperation, TriccReference, TriccStatic, TriccBaseModel, str)):
            return v
        raise ValueError(f"Invalid type in reference: {type(v)}")
    def __str__(self):
        str_ref = map(str, self.reference)
        return f"{self.operator}({', '.join(map(str, str_ref))})"
    
    def __hash__(self):
        return hash(self.__repr__())

    def __repr__(self):
        return "TriccOperation:"+self.__str__()
    
    def __eq__(self, other):
        return self.__str__() == str(other)
    
    def __init__(self, operator, reference=[]):
        super().__init__(operator=operator, reference=reference)
        
    def get_datatype(self):
        if self.operator in RETURNS_BOOLEAN:
            return 'boolean'
        elif self.operator in RETURNS_NUMBER:
            return 'number'
        elif self.operator in RETURNS_DATE:
            return 'date'
        elif self.operator == TriccOperator.CONCATENATE:
            return 'string'
        elif self.operator == TriccOperator.PARENTHESIS:
            return self.get_reference_datatype(self.reference)
        elif self.operator == TriccOperator.IF:
            return self.get_reference_datatype(self.reference[1:])
        elif self.operator in ( TriccOperator.IFS, TriccOperator.CASE):
            rtype = set()
            for rl in self.reference:
                rtype.add(self.get_reference_datatype(self.reference[-2:]))
            if len(rtype)>1:
                return 'mixed'
            else:
                return rtype.pop()     
  
    def get_reference_datatype(self, references):
        rtype = set()
        for r in references:
            if hasattr(r, 'get_datatype'):
                rtype.add(r.get_datatype())
            elif hasattr(r, 'value'):
                return str(type(r.value))
            else:
                return str(type(r))
            
            if len(rtype)>1:
                return 'mixed'
            else:
                return rtype.pop()         
        
    def get_references(self):
        predecessor = OrderedSet()
        if isinstance(self.reference, list):
            for reference in self.reference:
                self._process_reference(reference, predecessor)
        else:
            raise NotImplementedError("cannot find predecessor of a str")
        return predecessor
    
    def _process_reference(self, reference, predecessor):
        if isinstance(reference, list):
            for e in reference:
                self._process_reference(e, predecessor)
        elif isinstance(reference, TriccOperation):
            subs = reference.get_references()
            for s in subs:
                predecessor.add(s)
        elif issubclass(reference.__class__, (TriccNodeBaseModel, TriccReference)):
            predecessor.add(reference)

    def append(self, value):
        self.reference.append(value)
    def replace_node(self, old_node ,new_node):
        if isinstance(self.reference, list):
            for key in [i for i, x in enumerate(self.reference)]:
                self.reference[key] = self._replace_reference(self.reference[key], new_node, old_node) 
        elif self.reference is not None:
            raise NotImplementedError(f"cannot manage {self.reference.__class__}")

    def _replace_reference(self, reference, new_node, old_node):
        if isinstance(reference, list):
            for key in [i for i, x in enumerate(reference)]:
                reference[key] = self._replace_reference(reference[key], new_node, old_node)
        if isinstance(reference, TriccOperation):
            reference.replace_node(old_node ,new_node)
        elif issubclass(reference.__class__, (TriccNodeBaseModel, TriccReference)) and reference == old_node:
            reference = new_node
            # to cover the options
            if hasattr(reference, 'select') and hasattr(new_node, 'select') and issubclass(reference.select.__class__, TriccNodeBaseModel ) :
                self.replace_node(reference.select ,new_node.select)
        return reference
    
    def __copy__(self, keep_node=False):
        # Create a new instance
        if keep_node:
            reference = [e for e in self.reference]
        else:
            reference = [e.copy() if isinstance(e, (TriccReference, TriccOperation)) else (TriccReference(e.name) if hasattr(e, 'name') else e) for e in self.reference]
        
        
        new_instance = type(self)(
            self.operator, 
            reference
        )
        # Copy attributes (shallow copy for mutable attributes)
        
        return new_instance
    
    def copy(self, keep_node=False):
        return self.__copy__(keep_node)


class AttributesMixin(BaseModel):
    attributes: Dict[str, Union[str, FwTriccBaseModel]] = {}


SelfTriccMixinContext = ForwardRef("TriccContext")


class TriccContext(TriccRefMixin, AttributesMixin):
    # context: SelfTriccMixinContext = None
    ...

CALCULATION_ATTR = [
    'applicability',
    'expression',
    'default'
]

class TriccBaseModel(TriccRefMixin, AttributesMixin, ConceptMixIn):
    def __str__(self):
        return self.scv()
    def __repr__(self):
        return f"{self.scv()}: {self.display} ({self.context.scv() if self.context else ''}) ; expression:{self.expression}"
    # def scv(self):
    #     return f"{self.value_type.get_name()}:{self.get_name()}"

    instantiate: FwTriccBaseModel = None
    instances: List[FwTriccBaseModel] = []
    context: TriccContext = None
    applicability: Union[str, TriccOperation, TriccStatic, TriccReference] = None
    default: Union[str, TriccOperation, TriccStatic, TriccReference] = None
    expression: Union[str, TriccOperation, TriccStatic, TriccReference] = None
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
    validator: Set[TriccOperation] = set()  #


class TriccDataInputModel(TriccDataModel):
    criteria: TriccOperation = None  # search criteria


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
    process_output: TriccOperation = None
    data_outputs: Set[TriccDataModel] = set()
    # rules that should be used for conformance
    conformance_rules: Set[TriccOperation] = set()
    elements: Set[TriccBaseModel] = set()
    graph: MultiDiGraph = Field(default_factory=MultiDiGraph)
    # starts
    starts: List[TriccBaseModel] = set()
    trigger: str = None
    class Config:
        # Allow arbitrary types for validation
        arbitrary_types_allowed = True

    @validator("graph")
    def validate_graph(cls, value):
        validate_graph(value)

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


class TriccTask(TriccBaseModel, DisplayTypeMixIn):
    pass

class TriccSequence(TriccBaseModel):
    type: str
    link: str = None
    pass

class TriccLogic(TriccBaseModel):
    pass

class TriccProject(TriccBaseAbstractModel, TriccContext):
    title: str = "My project"
    description: str = ""
    lang_code: str = "en"
    order: List[TriccRefMixin] = None
    # implementation graph
    # segment are dict of segment svc mapping list of activity svc
    segments: Dict[str, List[str]] = {}
    implementations: Set[TriccActivity] = {}
    # authored graph -- to be replaced by activities
    activities: Dict[str, TriccActivity] = {}
    # list of context:
    contexts : Set[TriccContext] = set()
    # TODO manage trad properly
    def get_keyword_trad(self, keyword):
        return keyword
    # dict of code_system_id: codesystem
    code_systems: Dict[str, CodeSystem] = {}
    # dict of valueset_id: valueset
    value_sets: Dict[str, ValueSet] = {}
    media_path: str = None
    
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
            context.version = version,
        self.contexts.add(context)
        return context


def to_scv_type(tricc_node_type):
    if isinstance(tricc_node_type, TriccNodeType):
        return TriccRefMixin( 
            system='tricc_type',
            code=tricc_node_type
        )
        
# function that make multipat  and
# @param argv list of expression to join with and
def clean_and_list(argv):
    for a in list(argv):
        if isinstance(a, TriccOperation) and a.operator == TriccOperator.AND:
            argv.remove(a)
            return clean_and_list([*argv,*a.reference])
        elif a == TriccStatic(True) or a == True:
            argv.remove(a)
        elif a == TriccStatic(False) :
            return [TriccStatic(False)]
        
    internal = list(set(argv))
    for a in internal:
        for b in internal[internal.index(a)+1:]:
            if not_clean(b) == a:
                return [TriccStatic(False)]
    return sorted(list(set(argv)), key=str)
            
def not_clean(a):
    new_operator = None
    if a is None or isinstance(a, str) and a == '':
        return TriccStatic(False)
    elif isinstance(a, TriccStatic) and a == TriccStatic(False):
        return TriccStatic(True)
    elif isinstance(a, TriccStatic) and a == TriccStatic(True):
        return TriccStatic(False)
    elif isinstance(a, TriccOperation) and a.operator == TriccOperator.ISTRUE:
        new_operator = TriccOperator.ISNOTTRUE
    elif isinstance(a, TriccOperation) and a.operator == TriccOperator.ISNOTTRUE:
        new_operator = TriccOperator.ISTRUE
    elif isinstance(a, TriccOperation) and a.operator == TriccOperator.ISFALSE:
        new_operator = TriccOperator.ISNOTFALSE
    elif isinstance(a, TriccOperation) and a.operator == TriccOperator.ISNOTFALSE:
        new_operator = TriccOperator.ISFALSE
    elif isinstance(a, TriccOperation) and a.operator == TriccOperator.ISNULL:
        new_operator = TriccOperator.ISNOTNULL
    elif isinstance(a, TriccOperation) and a.operator == TriccOperator.ISNOTNULL:
        new_operator = TriccOperator.ISNULL
    elif isinstance(a, TriccOperation) and a.operator == TriccOperator.LESS:
        new_operator = TriccOperator.MORE_OR_EQUAL
    elif isinstance(a, TriccOperation) and a.operator == TriccOperator.MORE:
        new_operator = TriccOperator.LESS_OR_EQUAL
    elif isinstance(a, TriccOperation) and a.operator == TriccOperator.LESS_OR_EQUAL:
        new_operator = TriccOperator.MORE
    elif isinstance(a, TriccOperation) and a.operator == TriccOperator.MORE_OR_EQUAL:
        new_operator = TriccOperator.LESS
    elif isinstance(a, TriccOperation) and a.operator == TriccOperator.NOT:
        return a.reference[0]
    
    if new_operator:
        return TriccOperation(
            new_operator,
            a.reference
        )
    
    elif not isinstance(a, TriccOperation) and issubclass(a.__class__, object):
        return TriccOperation(
                operator=TriccOperator.NOTEXISTS,
                reference=[a]
            )
    else:
        return TriccOperation(
            TriccOperator.NOT,
            [a]
        )
        
    
      
# function that generate remove unsure condition
# @param list_or
# @param and elm use upstream
def clean_or_list(list_or, elm_and=None):
    if len(list_or) == 1:
        return list(list_or)
    if TriccStatic(True) in list_or:
        return [TriccStatic(True)]
    for a in list(list_or):
        if isinstance(a, TriccOperation) and a.operator == TriccOperator.OR:
            list_or.remove(a)
            return clean_or_list([*list_or,*a.reference])
        elif a == TriccStatic(False) or a == False or a == 0:
            list_or.remove(a)
        elif a == TriccStatic(True) or a == True or a == 1 or (elm_and is not None and not_clean(a) in list_or):
            return [TriccStatic(True)]
            # if there is x and not(X) in an OR list them the list is always true
        elif elm_and is not None and  (not_clean(a) == elm_and or a == elm_and ):
            list_or.remove(a)
    internal = list(list_or)    
    for a in internal:
        for b in internal[internal.index(a)+1:]:
            if not_clean(b) == a:
                return [TriccStatic(True)]
    if len(list_or) == 0:
        return []

    return sorted(list(set(list_or)), key=str)

def and_join(argv):
    argv=clean_and_list(argv)
    if len(argv) == 0:
        return ''
    elif len(argv) == 1:
        return argv[0]
    else:
        return  TriccOperation(
            TriccOperator.AND,
            argv
        )

# function that make a 2 part and
# @param left part
# @param right part
def simple_and_join(left, right):
    expression = None
    # no term is considered as True
    left_issue = left is None or left == ''
    right_issue = right is None or right == ''
    left_neg = not_clean(left)
    right_neg = not_clean(right)
    if left_issue and right_issue:
        logger.critical("and with both terms empty")
    elif left_neg == right or right_neg == left:
        return TriccStatic(False)
    elif left_issue:
        logger.debug('and with empty left term')
        return  right
    elif left == '1' or left == 1 or left == TriccStatic(True) or left is True:
        return  right
    elif right_issue:
        logger.debug('and with empty right term')
        return  left
    elif right == '1' or right == 1 or right == TriccStatic(True) or right is True:
        return  left
    else:
        return  TriccOperation(
            TriccOperator.AND,
            [left, right]
        )

def or_join(list_or, elm_and=None):
    cleaned_list  = clean_or_list(set(list_or), elm_and)
    if len(cleaned_list) == 1:
        return cleaned_list[0]
    elif len(cleaned_list)>1: 
        return TriccOperation(
            TriccOperator.OR,
            cleaned_list
        )
    else:
        logger.error("empty or list")
    
    
    
# function that make a 2 part NAND
# @param left part
# @param right part
def nand_join(left, right):
    # no term is considered as True
    left_issue = left is None or left == ''
    right_issue = right is None or right == ''
    left_neg = left == False or left == 0 or left == '0' or left == TriccStatic(False)
    right_neg = right == False or right == 0 or right == '0' or right == TriccStatic(False)
    if left_issue and right_issue:
        logger.critical("and with both terms empty")
    elif left_issue:
        logger.debug('and with empty left term')
        return  not_clean(right)
    elif left == '1' or left == 1 or left == TriccStatic(True):
        return  not_clean(right)
    elif right_issue :
        logger.debug('and with empty right term')
        return  TriccStatic(False)
    elif right == '1' or right == 1 or left_neg or right == TriccStatic(True):
        return  TriccStatic(False)
    elif right_neg:
        return left
    else:
        return  and_join([left, not_clean(right)])
        
        
TriccOperation.update_forward_refs()

