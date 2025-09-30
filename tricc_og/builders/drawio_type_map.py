from strenum import StrEnum
from tricc_og.models.tricc import TriccNodeType 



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
        "attributes": [],
        "mandatory_attributes": ["label", "name"],
        'archetype': 'display'
    },
    TriccNodeType.hint: {
        "objects": ["UserObject", "object"],
        "enrich": True,
        "attributes": [],
        "mandatory_attributes": ["label"],
        'archetype': 'display'
    },
    TriccNodeType.help: {
        "objects": ["UserObject", "object"],
        "enrich": True,
        "attributes": [],
        "mandatory_attributes": ["label"],
        'archetype': 'display'
    },
    TriccNodeType.select_one: {
        "has_options": True,
        "objects": ["UserObject", "object"],
        "attributes": [
            "required",
            "filter",
            "constraint",
            "constraint_message",
        ],
        "mandatory_attributes": ["label", "name"],
        'archetype': 'input'
    },
    TriccNodeType.select_multiple: {
        "has_options": True,
        "objects": ["UserObject", "object"],
        "attributes": [
            "required",
            "filter",
            "constraint",
            "constraint_message",
        ],
        "mandatory_attributes": ["label", "name"],
        'archetype': 'input'
    },
    TriccNodeType.decimal: {
        "objects": ["UserObject", "object"],
        "attributes": [
            "min",
            "max",
            "constraint",
            "constraint_message",
            "required",
        ],
        "mandatory_attributes": ["label", "name"],
        'archetype': 'input'
    },
    TriccNodeType.integer: {
        "objects": ["UserObject", "object"],
        "attributes": [
            "min",
            "max",
            "constraint",
            "constraint_message",
            "required",
        ],
        "mandatory_attributes": ["label", "name"],
        'archetype': 'input'
    },
    # TriccNodeType.number: {
    #     "objects": ["UserObject", "object"],
    #     "attributes": ["constraint", "save", "constraint_message", "required"],
    #     "mandatory_attributes": [],
    #     "scv_type": TriccNodeNumber
    # },
    TriccNodeType.text: {
        "objects": ["UserObject", "object"],
        "attributes": [],
        "mandatory_attributes": ["label", 'name'],
        'archetype': 'input'
    },
    TriccNodeType.date: {
        "objects": ["UserObject", "object"],
        "attributes": [],
        "mandatory_attributes": ["label", "name"],
        'archetype': 'input'
    },
    TriccNodeType.add: {
        "objects": ["UserObject", "object"],
        "attributes": ["save", "expression"],
        "mandatory_attributes": ['label', "name"],
        'archetype': 'logic'
    },
    TriccNodeType.count: {
        "objects": ["UserObject", "object"],
        "attributes": ["save", "expression"],
        "mandatory_attributes": ['label', "name"],
        'archetype': 'logic'
    },
    TriccNodeType.calculate: {
        "objects": ["UserObject", "object"],
        "attributes": ["save", "expression"],
        "mandatory_attributes": [ "name", 'label'],
        'archetype': 'logic'
    },
    TriccNodeType.rhombus: {
        "objects": ["UserObject", "object"],
        "attributes": ["save", "expression"],
        "mandatory_attributes": ["reference", "name", 'label'],
        'archetype': 'sequence'
    },
    TriccNodeType.wait: {
        "objects": ["UserObject", "object"],
        "attributes": ["save", "expression"],
        "mandatory_attributes": ["reference", "name", 'label'],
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
        "attributes": [],
        "mandatory_attributes": ["label", "name"],
        'archetype': 'input'
        
    },
    TriccNodeType.select_yesno: {
        "objects": ["UserObject", "object"],
        "attributes": [
            "required",
            "save",
            "filter",
            "constraint",
            "constraint_message",
        ],
        "mandatory_attributes": ["label", "name"],
        'archetype': 'input'
    },
    TriccNodeType.link_out: {
        "objects": ["UserObject", "object"],
        "attributes": [],
        "mandatory_attributes": ["reference", "label", "name"],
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
        "attributes": ["instance"],
        "mandatory_attributes": ["link", "label", "name"],
        'archetype': 'sequence'
    },
    TriccNodeType.end: {
        "objects": ["UserObject", "object"],
        "attributes": [],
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
        "attributes": ["label"],
        "mandatory_attributes": [],
        'archetype': 'sequence'
    },
    TriccNodeType.diagnosis: {
        "objects": ["UserObject", "object"],
        "attributes": [],
        "mandatory_attributes": ["name","label"],
        'archetype': 'input'
        
    },TriccNodeType.proposed_diagnosis: {
        "objects": ["UserObject", "object"],
        "attributes": ['expression'],
        "mandatory_attributes": ["name","label"],
        'archetype': 'logic'
    },
    TriccNodeType.input: {
        "objects": ["UserObject", "object"],
        "attributes": [],
        "mandatory_attributes": ["name", "label"],
        'archetype': 'populate'
    },
}
