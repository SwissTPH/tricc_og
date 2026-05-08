from strenum import StrEnum
from tricc_og.models.tricc import TriccNodeType

# expression is fallingback on reference
# list_name is fallingback on name + template

TYPE_MAP = {
    TriccNodeType.start: {
        "objects": ["UserObject", "object"],
        "attributes": ['process', 'parent', 'form_id', 'applicability'],
        "mandatory_attributes": ["label"],
        'archetype': 'sequence'
    },
    TriccNodeType.activity_start: {
        "objects": ["UserObject", "object"],
        "attributes": ['parent', 'parent', 'instance', 'applicability'],
        "mandatory_attributes": ["label", "name"],
        'archetype': 'sequence'
    
    },
    TriccNodeType.note: {
        "objects": ["UserObject", "object"],
        "attributes": ["relevance", "priority", "context_type"],
        "mandatory_attributes": ["label", "name"],
        'archetype': 'display',
        "data_type": "text",
        "display_type": "message",
        "concept_type": "recommendation"
    },
    TriccNodeType.hint: {
        "objects": ["UserObject", "object"],
        "enrich": True,
        "attributes": [],
        "mandatory_attributes": ["label"],
        'archetype': 'display',
        'data_type': 'text',
        'display_type': 'hidden',
        'concept_type': 'finding'
    },
    # TriccNodeType.help: {
    #     "objects": ["UserObject", "object"],
    #     "enrich": True,
    #     "attributes": [],
    #     "mandatory_attributes": ["label"],
    #     'archetype': 'display'
    # },
    TriccNodeType.select_one: {
        "has_options": True,
        "objects": ["UserObject", "object"],
        "attributes": [
            "required",
            "save",
            "filter",
            "constraint",
            "constraint_message",
            "relevance",
            "priority",
            "default",
            "context_type",
        ],
        "mandatory_attributes": ["label", "name"],
        'archetype': 'input',
        'data_type': 'code',
        'display_type': 'select',
        'concept_type': 'finding'
    },
    TriccNodeType.select_multiple: {
        "has_options": True,
        "objects": ["UserObject", "object"],
        "attributes": [
            "required",
            "save",
            "filter",
            "constraint",
            "constraint_message",
            "relevance",
            "priority",
            "default",
            "context_type",
        ],
        "mandatory_attributes": ["label", "name"],
        'archetype': 'input',
        'data_type': 'code',
        'display_type': 'select',
        'concept_type': 'question'
    },
    TriccNodeType.decimal: {
        "objects": ["UserObject", "object"],
        "attributes": [
            "min",
            "max",
            "constraint",
            "save",
            "constraint_message",
            "required",
            "relevance",
            "priority",
            "default",
            "context_type",
        ],
        "mandatory_attributes": ["label", "name"],
        'archetype': 'input',
        'data_type': 'decimal',
        'display_type': 'number',
        'concept_type': 'finding'
    },
    TriccNodeType.integer: {
        "objects": ["UserObject", "object"],
        "attributes": [
            "min",
            "max",
            "constraint",
            "save",
            "constraint_message",
            "required",
            "relevance",
            "priority",
            "default",
            "context_type",
        ],
        "mandatory_attributes": ["label", "name"],
        'archetype': 'input',
        'data_type': 'integer',
        'display_type': 'number'
    },
    # TriccNodeType.number: {
    #     "objects": ["UserObject", "object"],
    #     "attributes": ["constraint", "save", "constraint_message", "required"],
    #     "mandatory_attributes": [],
    #     "scv_type": TriccNodeNumber
    # },
    TriccNodeType.text: {
        "objects": ["UserObject", "object"],
        "attributes": [
            "save",
            "relevance",
            "priority",
            "default",
            "constraint",
            "constraint_message",
            "context_type",
        ],
        "mandatory_attributes": ["label", 'name'],
        'archetype': 'input',
        'data_type': 'text',
        'display_type': 'text',
        'concept_type': 'finding'
    },
    TriccNodeType.date: {
        "objects": ["UserObject", "object"],
        "attributes": [
            "save",
            "relevance",
            "priority",
            "default",
            "constraint",
            "constraint_message", # TODO
            "context_type",
        ],
        "mandatory_attributes": ["label", "name"],
        'archetype': 'input',
        'data_type': 'date',
        'display_type': 'date',
        'concept_type': 'finding'
    },
    TriccNodeType.add: {
        "objects": ["UserObject", "object"],
        "attributes": ["save", "expression"],
        "mandatory_attributes": ['label', "name"],
        'archetype': 'logic',
        'data_type': 'boolean',
        'display_type': 'hidden',
        'concept_type': 'finding'
    },
    TriccNodeType.count: {
        "objects": ["UserObject", "object"],
        "attributes": ["save", "expression"],
        "mandatory_attributes": ['label', "name"],
        'archetype': 'logic',
        'data_type': 'number',
        'display_type': 'hidden',
        'concept_type': 'finding'
    },
    TriccNodeType.calculate: {
        "objects": ["UserObject", "object"],
        "attributes": [
            "save",
            "expression",
            "context_type",
            "remote_reference",
        ],
        "mandatory_attributes": [ "name", 'label'],
        'archetype': 'logic',
        'data_type': 'boolean',
        'display_type': 'hidden',
        'concept_type': 'finding'
    },
    TriccNodeType.rhombus: {
        "objects": ["UserObject", "object"],
        "attributes": [
            "save",
            "expression",  # FIXME is expression used ?
            "remote_reference",
            "label",
            "priority",
                    ],
        "mandatory_attributes": ["expression"],
        'archetype': 'sequence',
        'data_type': 'boolean',
    },
    TriccNodeType.wait: {
        "objects": ["UserObject", "object"],
        "attributes": ["save", "expression"],
        "mandatory_attributes": ["expression", "name", "label"],
        'archetype': 'sequence'
    },
    TriccNodeType.exclusive: {
        "objects": ["UserObject", "object"],
        "attributes": [],
        "mandatory_attributes": [],
        'archetype': 'sequence'
    },
    TriccNodeType.not_available: {
        "objects": ["UserObject", "object"],
        "attributes": ["context_type"],
        "mandatory_attributes": ["label", "name", "list_name"],  # FIXME list_name used ?
        'archetype': 'input',
        'data_type': 'boolean',
        'display_type': 'checkbox'
    },
    TriccNodeType.select_yesno: {
        "objects": ["UserObject", "object"],
        "attributes": [
            "required",
            "save",
            "filter",
            "constraint",
            "constraint_message",
            "relevance",
            "priority",
            "default",
            "context_type",
        ],
        "mandatory_attributes": ["label", "name", "list_name"],
        'archetype': 'input',
        'data_type': 'boolean',
        'display_type': 'select_yesno'
    },
    TriccNodeType.link_out: {
        "objects": ["UserObject", "object"],
        "attributes": [],
        "mandatory_attributes": ["expression", "label", "name"],
        'archetype': 'sequence'
    },
    TriccNodeType.link_in: {
        "objects": ["UserObject", "object"],
        "attributes": [],
        "mandatory_attributes": ["label", "name"],
        'archetype': 'sequence'
    },
    TriccNodeType.goto: {
        "objects": ["UserObject", "object"],
        "attributes": ["instance", "priority"],
        "mandatory_attributes": ["link", "label", "name"],
        'archetype': 'sequence'
    },
    TriccNodeType.end: {
        "objects": ["UserObject", "object"],
        "attributes": ["process", "name", "label", "hint"],
        "mandatory_attributes": [],
        'archetype': 'sequence'
    },
    TriccNodeType.activity_end: {
        "objects": ["UserObject", "object"],
        "attributes": [],
        "mandatory_attributes": [],
        'archetype': 'sequence'
    },
    TriccNodeType.bridge: {
        "objects": ["UserObject", "object"],
        "attributes": ["label", "priority"],
        "mandatory_attributes": [],
        'archetype': 'sequence'
    },
    TriccNodeType.diagnosis: {
        "objects": ["UserObject", "object"],
        "attributes": ["save", "expression", "priority"],
        "mandatory_attributes": ["name","label"],
        "concept_type": "diagnosis",
        'archetype': 'input',
        'data_type': 'boolean',
        'display_type': 'hidden'
        
    },TriccNodeType.proposed_diagnosis: {
        "objects": ["UserObject", "object"],
        "attributes": [
            "save",
            "remote_reference",
            "expression",  # FIXME expression ?
            "severity",
            "priority",
                    ],
        "mandatory_attributes": ["name", "label"],
        'archetype': 'logic',
        "concept_type": "diagnosis",
        'data_type': 'boolean',
        'display_type': 'select_accept'
        
    },
    TriccNodeType.input: {
        "objects": ["UserObject", "object"],
        "attributes": ["save", "expression", "datatype", "context_type"],
        "mandatory_attributes": ["name", "label"],
        'archetype': 'populate',
        'display_type': 'hidden',
        'data_type': 'decimal',
        'concept_type': 'finding'
    },
}
