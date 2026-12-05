from typing import List

import lxml.etree as etree


type_name = 'odk_type'

def read_drawio(filepath):
    with open(filepath, 'r') as s:
        file_content= s.read()
        file_content = bytes(bytearray(file_content, encoding="utf-8"))
        root = etree.fromstring(file_content)
        diagram_list = root.findall(".//diagram")
        return diagram_list



def get_container_media(diagram, container_id):
    # get the edge 
    return diagram.find(f".//object[@{type_name}='container_hint_media' and @id='{container_id}']")
    #get the image node 

def get_tricc_type(diagram, node_type, tricc_type):
    return diagram.find(f'.//{node_type}[@{type_name}="{str(tricc_type)}"]')


def _unique(elements):
    """Drop duplicates but keep the order they were found in.

    lxml Elements hash by identity, so `set()` orders them by object address -
    which moves with every run.
    """
    return list(dict.fromkeys(elements))


def get_tricc_type_list(diagram, node_type, tricc_type=None, parent_id=None):
    tricc_type = str(tricc_type)
    parent_suffix = f"[@parent='{parent_id}']"  if parent_id is not None else ''
    if isinstance(tricc_type, list):
        result = []
        for type_ in tricc_type:
            result +=  get_tricc_type_list(diagram, node_type, type_, parent_id)
        return _unique(result)
    if isinstance(node_type, list):
        # Every node kind is looked up over two tags (UserObject/object). Asking
        # tag by tag and merging through set() ordered the nodes by object
        # address, so the graph - and with it the order questions were exported
        # in - changed from one run to the next. An XPath union dedupes the same
        # way but always returns document order, i.e. the order they were drawn.
        predicate = f'[@{type_name}="{tricc_type}"]{parent_suffix}'
        return list(diagram.xpath(" | ".join(f'.//{t}{predicate}' for t in node_type)))
    elif  tricc_type is None:
        return list(diagram.findall(f'.//{node_type}[@{type_name}]{parent_suffix}'))
    else:
        return list(diagram.findall(f'.//{node_type}[@{type_name}="{tricc_type}"]{parent_suffix}'))
    
def get_mxcell_parent_list(diagram, select_id, tricc_type =None, attrib = None):
    #get the mxcels
    if tricc_type is None:
        if attrib is not None:
            return diagram.findall(f".//mxCell[@parent='{select_id}']/..[@{attrib}]")
        else:
            return diagram.findall(f".//mxCell[@parent='{select_id}']")
    elif isinstance(tricc_type, List):
        result = []
        for type in tricc_type:
            result +=  get_mxcell_parent_list(diagram, select_id, type)
        return result
    else:
        return diagram.findall(f".//mxCell[@parent='{select_id}']/..[@{type_name}='{tricc_type}']")

def get_mxcell(diagram, id):
    return diagram.find(f".//*[@id='{id}']")

def get_edges_list(diagram):
    #return list(diagram.findall('.//mxCell[@edge][@source][@target]'))
    # to ensure source and target one can use this xpath above but better trigger a pydantic error if source/target are missing
    # Merging the two findall() results through set() ordered the edges by
    # object address, so a node's successors - and the order the walker stashed
    # them in - changed from run to run. The XPath union dedupes the same way
    # but always returns document order.
    return list(diagram.xpath('.//mxCell[@edge][@source] | .//mxCell[@edge][@target]'))


def get_select_option_image(diagram, select_option_id):
    # get the edge 
    edge=diagram.find(f".//mxCell[@edge and @target='{select_option_id}']")
    #get the image node 
    if edge is not None and edge.attrib.get('source') is not None:
        return diagram.find(f".//mxCell[@id='{edge.attrib.get('source')}' and not(@{type_name}) and not(@edge)]")
    
