# from fhir.resources.codesystem import (
#     CodeSystemProperty,
#     CodeSystem,
#     CodeSystemConcept,
#     CodeSystemConceptDesignation,
#     CodeSystemConceptProperty
# )
# from fhir.resources.codeableconcept import CodeableConcept
# from fhir.resources.range import Range
# from fhir.resources.quantity import Quantity
# from fhir.resources.coding import Coding

# from fhir.resources.valueset import ValueSet, ValueSetCompose, ValueSetComposeInclude
from tricc_og.visitors.tricc_project import get_system_from_scv, get_code_from_scv
import logging

logger = logging.getLogger(__name__)

def lookup_codesystem_code(code_system, ref):
    for concept in code_system.get('concept', []):
        if concept.get('code') == ref:
            return concept.get('display')

def lookup_codesystems_code(codesystems, ref, system=None):
    if not system: 
        for code_system in codesystems.values():
            return lookup_codesystem_code(code_system, ref)
    elif system in codesystems:
        return lookup_codesystem_code(codesystems[system], ref)
            


def add_concept(codesystems, system, code, display, attributes):
    if 'parent' in attributes:
        parent_system = get_system_from_scv(attributes['parent'])
        parent_code = get_code_from_scv(attributes['parent'])
        parent_display = lookup_codesystems_code(codesystems, parent_code, parent_system)
        if not parent_display:
            logger.warning(f"concept {system} {code} {display} refers to an unknown parent {parent_system} {parent_code}")
    if system and system not in codesystems:
        logger.info(f"New codesystem {system} added to project")
        codesystems[system] = init_codesystem(system, system)
    return check_and_add_concept(codesystems[system], code, display, attributes)
          
    
def init_codesystem(code, name):
    return {
        'id': code,
        'url': f"http://example.com/fhir/CodeSystem/{code}",
        'version': "1.0.0",
        'name': name,
        'title': name,
        'status': "draft",
        'description': f"Code system for {name}",
        'content': "complete",
        'concept': []
    }
    
def init_valueset(code, name):
    return {
        'id': code,
        'url': f"http://example.com/fhir/ValueSet/{code}",
        'version': "1.0.0",
        'name': name,
        'title': name,
        'status': "draft",
        'description': f"Valueset for {name}",
        'content': "complete",
        'contains': []
    }

def check_and_add_concept(code_system, code: str, display: str, attributes: dict={}):
    """
    Checks if a concept with the given code already exists in the CodeSystem.
    If it exists with a different display, raises an error. Otherwise, adds the concept.

    Args:
        code_system (dict): The CodeSystem to check and update.
        code (str): The code of the concept to add.
        display (str): The display of the concept to add.

    Raises:
        ValueError: If a concept with the same code exists but has a different display.
    """
    new_concept = None
    # Check if the concept already exists
    for concept in code_system.get('concept', []):
        if concept.get('code') == code:
            if concept.get('display') != display:
                logger.warning(
                    f"Code {code} already exists with a different display: {concept.get('display')}"
                )
            new_concept = concept
    if not new_concept:
        # Add the new concept if it does not exist
        new_concept = {'code': code, 'display': display, 'property': []}
        code_system['concept'].append(new_concept)

    if attributes:
        for (k,v) in attributes.items():
            p_found = False
            for p in new_concept['property']:
                if p.get('code') == k:
                    p_found = True
                    if p.get('valueString') != v:
                        logger.warning(f"conflicting value for property {k}: {p.get('valueString')} != {v}")
                    break
            if not p_found:
                new_concept['property'].append({'code': k, 'valueString': v})

    return new_concept


def add_yeno_concepts(code_system):
    """
    Adds 'yes' and 'no' concepts to the given CodeSystem after checking for duplicates.
    Creates a ValueSet referencing these concepts.

    Args:
        code_system (dict): The CodeSystem to which 'yes' and 'no' concepts will be added.

    Returns:
        dict: A ValueSet referencing the added concepts.

    Raises:
        ValueError: If a concept with the same code exists but has a different display.
    """
    # Add 'yes' and 'no' concepts after validation
    check_and_add_concept(code_system, "1", "Yes", {
        "dataType" : "Boolean",
        'conceptType': "Value"
    })

    check_and_add_concept(code_system, "-1", "No", {
        "dataType" : "Boolean",
        'conceptType': "Value"
    })
    # Create a ValueSet referencing the updated CodeSystem
    value_set = {
        'url': "http://example.org/fhir/ValueSet/yes-no",
        'name': "YesNoValueSet",
        'status': "active",
        'compose': {
            'include': [{
                'system': code_system['url'],
                'concept': [
                    {"code": "1", "display": "Yes"},
                    {"code": "-1", "display": "No"}
                ]
            }]
        }
    }

    return value_set
