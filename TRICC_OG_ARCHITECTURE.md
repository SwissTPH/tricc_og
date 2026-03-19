# TRICC_OG Architecture Documentation

**Purpose**: This document explains how tricc_og works, serving as both a human reference and context for future AI prompts to maintain architectural integrity.

**Last Updated**: January 2026

---

## Table of Contents

1. [Overview & Pipeline Architecture](#1-overview--pipeline-architecture)
2. [Graph Architecture](#2-graph-architecture)
3. [Core Concepts](#3-core-concepts)
4. [Visitor Pattern & Processing](#4-visitor-pattern--processing)
5. [Expression System](#5-expression-system)
6. [Key Files & Their Roles](#6-key-files--their-roles)
7. [Current Issues & Planned Fixes](#7-current-issues--planned-fixes)
8. [Testing Guide](#8-testing-guide)

---

## 1. Overview & Pipeline Architecture

### Three-Stage Pipeline

The tricc_og system follows a clear three-stage pipeline:

```
Input Strategy → Transform Strategy → Export Strategy
```

**Key Architectural Principle**: 
- **Transform** is **techno-agnostic** - it adapts the graph structure to constraints (e.g., unlooping for acyclic requirements) without generating technology-specific expressions
- **Export** is **techno-specific** - it performs visitor processing, generates expressions, and converts to target format (e.g., XLSForm)

### Why Visitor Pattern Happens in Export

The visitor pattern implementation and expression generation happen in the **export stage**, not transform. This is because:
- Expression generation is technology-specific (XLSForm syntax, BPMN logic, etc.)
- Transform operations like unlooping are structural changes that remain technology-neutral
- The graph structure created by transform can be exported to multiple formats without re-transformation

### Pipeline Flow Example (XLSForm Export)

1. **Input**: `drawio.py` reads Draw.io file → creates NetworkX MultiDiGraph
2. **Transform**: `unlooped.py` makes graph acyclic, expands activities → modified graph
3. **Export**: `xls_form.py` walks graph, generates XLSForm expressions → Excel file

---

## 2. Graph Architecture

### NetworkX MultiDiGraph Structure

tricc_og uses `networkx.MultiDiGraph` as its core data structure:
- **Nodes**: Identified by scv() strings (see Section 3)
- **Edges**: Multiple edges allowed between nodes (MultiDiGraph)
- **Directional**: Edges have source → target direction

### Edge-Based Expression Storage ⚠️ CRITICAL

**This is a fundamental architectural decision that must be preserved:**

Expressions are stored in **edge `condition` attributes**, NOT on nodes. This is intentional and critical for maintaining calling/following context.

```python
# Expression stored on edge
edge_data = {
    'condition': TriccOperation(...),  # The expression/logic
    'activity': 'activity_reference',   # Activity context
    'key': edge_key                     # For multi-edges
}
```

**Why Edge-Based Storage?**
- Preserves **calling context**: Which path led to this node?
- Preserves **following context**: Different conditions based on where we came from
- Allows different conditions for different paths to the same node
- Essential for XLSForm relevance generation (see Section 5)

**Contrast with tricc_oo**: tricc_oo stores expressions on nodes and uses `prev_nodes`/`next_nodes` lists. This is an intentional architectural difference.

### Node Attributes

Nodes (TriccBaseModel subclasses) have these key attributes:
- `system`: Terminology system (e.g., "LOINC", "SNOMED")
- `code`: Unique code within system
- `version`: Version identifier
- `instance`: Instance number (for node duplication in unlooping)
- `expression`: TriccOperation for calculate nodes
- `applicability`: TriccOperation for node-level conditions
- `display_type`: Type for UI rendering
- `archetype`: Structural type (e.g., "diagnosis", "input", "calculate")

### Edge Attributes

- `condition`: TriccOperation representing the edge condition
- `activity`: Reference to which activity this edge belongs to
- `key`: Unique key for multi-edges between same nodes

---

## 3. Core Concepts

### scv() Naming Pattern

Every node has a unique identifier created by the `scv()` method (system-code-version):

```
system|code::version::instance
```

**Examples**:
- `SNOMED|12345::1`
- `LOINC|67890::1::2`

**Breaking it down**:
- `system|code`: Base identifier from terminology
- `::version`: Version tracking (default 1)
- `::instance`: Instance number (added when node is duplicated)

**Implementation** (from `models/base.py`):
```python
def scv(self):
    return TriccRefMixin.to_scv_str(
        self.system, self.code, self.version, self.instance
    )
```

### Instance Management

**Why instances?** During unlooping, nodes may be visited multiple times. Each visit creates a new instance:

```python
def make_instance(self, instance):
    return self.__class__(
        **{**self.__dict__, 'instance': instance}
    )
```

**Instance Resolution**: The `OrderedSet.get_latest_matching_str()` method finds the most recent instance:

```python
def get_latest_matching_str(self, scv):
    # Searches in reverse order to find latest match
    for item in reversed(self._od.keys()):
        if isinstance(item, str) and item.startswith(scv):
            return item
    return None
```

This allows expressions to reference "the latest version of node X" even when multiple instances exist.

### Activity Context

Activities represent logical groupings (e.g., questionnaires, protocols). The `activity` attribute on edges maintains which activity a node belongs to, preserving context during expression conversion.

### TriccOperation & TriccReference

**TriccOperation**: Recursive expression tree structure
```python
class TriccOperation:
    operator: TriccOperator  # AND, OR, ISTRUE, EQUAL, etc.
    first: Union[TriccOperation, TriccReference, TriccStatic]
    second: Optional[Union[TriccOperation, TriccReference, TriccStatic]]
    
    def get_references(self):
        # Returns all TriccReference objects in tree
```

**TriccReference**: Reference to a node
```python
class TriccReference:
    value: str  # scv() identifier
```

**TriccStatic**: Literal value
```python
class TriccStatic:
    value: str  # Literal string/number
```

---

## 4. Visitor Pattern & Processing

### walktrhough_tricc_processed_stached()

Located in `visitors/tricc_project.py`, this is the core visitor implementation:

```python
def walktrhough_tricc_processed_stached(
    G, start_node, callback, processed_nodes, stashed_nodes, **kwargs
):
    """
    Iteratively walks graph with dependency management.
    
    Args:
        G: NetworkX MultiDiGraph
        start_node: Starting node scv()
        callback: Function to call for each node
        processed_nodes: OrderedSet of processed scv() strings
        stashed_nodes: OrderedSet of stashed scv() strings
        **kwargs: Additional arguments passed to callback
    """
    # Algorithm:
    # 1. Check if node is ready (dependencies met)
    # 2. If ready: process and add to processed_nodes
    # 3. If not ready: add to stashed_nodes
    # 4. After each processing, check if stashed nodes are now ready
    # 5. Continue until no more nodes to process
```

### Stashing Mechanism

**Purpose**: Some nodes can't be processed immediately because they depend on other nodes (e.g., a calculate that references another calculate).

**Flow**:
1. Node encounters unmet dependency → added to `stashed_nodes`
2. After each successful processing → check all stashed nodes
3. If stashed node is now ready → process it and remove from stash
4. Repeat until all nodes processed or no progress possible

### is_ready_to_process()

Critical function that determines if a node can be processed:

```python
def is_ready_to_process(G, node, processed_nodes, stashed_nodes):
    """
    Node is ready when:
    1. All incoming edge sources are processed
    2. All calculate references in node.expression are processed
    """
    references = []
    if hasattr(node, 'expression') and node.expression:
        references = node.expression.get_references()
    
    # Check all incoming edges
    previous_node_processed = [
        e[0] in processed_nodes 
        for e in list(G.in_edges(node.scv(), keys=True, data=True))
    ]
    
    # Check all calculate references
    calculate_references_processed = [
        any(p.startswith(f"{r.value}") for p in processed_nodes) 
        for r in references
    ] if references else [True]
    
    return all([*previous_node_processed, *calculate_references_processed])
```

### Convert Callback Pattern

The `callback` function is called for each processed node. For XLSForm export, this is the `convert()` function in `builders/tricc_to_xls_form.py`:

```python
def convert(G, node, processed_nodes, stashed_nodes, **kwargs):
    """
    Dispatches to type-specific converter based on archetype/display_type.
    """
    converter = TRICC_BUILDERS.get(node.scv(), {}).get(
        node.archetype or node.display_type
    )
    if converter:
        converter(G, node, processed_nodes, strategy=kwargs['strategy'], **kwargs)
```

**TRICC_BUILDERS** dict maps scv() → archetype → converter function:
- `convert_note`: Notes/information nodes
- `convert_calculate`: Calculate nodes with expressions
- `convert_input`: Input questions
- `convert_activity`: Activity containers
- etc.

---

## 5. Expression System

### Edge Condition → XLSForm Relevance

This is the **most critical** part of the expression system. The `get_relevance()` function converts edge conditions to XLSForm relevance:

```python
def get_relevance(G, node, processed_nodes, strategy, **kwargs):
    """
    Generates XLSForm relevance from incoming edges and node applicability.
    
    Process:
    1. Get all incoming edges
    2. Extract condition from each edge
    3. Convert each condition with its activity context
    4. Combine with OR (any path can activate node)
    5. Combine with node applicability using AND
    """
    edges = G.in_edges(node.scv(), keys=True, data=True)
    
    # Extract and convert edge conditions
    expressions = list(filter(lambda x: x is not None, [
        convert_expression(
            data.get('condition', None),  # ← Edge condition!
            data['activity'],              # ← Activity context!
            G, node, processed_nodes, strategy, prev=u, **kwargs
        ) for u, v, k, data in edges
    ]))
    
    # Convert node applicability
    applicability_condition = convert_expression(
        node.applicability, None, G, node, processed_nodes, strategy, **kwargs
    ) if node.applicability else None
    
    # Combine: (edge1 OR edge2 OR ...) AND applicability
    in_condition = or_join(expressions, elm_and=applicability_condition)
    
    return in_condition
```

**Key Points**:
- Each edge's `condition` attribute is converted separately
- Activity context from edge is passed to `convert_expression()`
- Multiple edge conditions are combined with OR (any path satisfies)
- Node `applicability` is combined with AND (must also be true)
- Result is XLSForm relevance string (e.g., `"${q1} = 'yes' and ${q2} > 5"`)

### convert_expression()

Recursively converts TriccOperation tree to XLSForm syntax:

```python
def convert_expression(
    expression, activity, G, node, processed_nodes, strategy, **kwargs
):
    """
    Recursively converts TriccOperation to XLSForm string.
    
    Args:
        expression: TriccOperation or None
        activity: Activity context
        G: Graph
        node: Current node
        processed_nodes: Processed nodes set
        strategy: Export strategy
        **kwargs: Additional context
    
    Returns:
        XLSForm expression string or None
    """
    if expression is None:
        return None
    
    if isinstance(expression, TriccOperation):
        operator = expression.operator
        converter = OPERATOR_EXPORT.get(operator)
        if converter:
            return converter(
                expression, activity, G, node, processed_nodes, strategy, **kwargs
            )
    elif isinstance(expression, TriccReference):
        # Resolve reference to export name
        return get_reference_export_name(expression, processed_nodes, **kwargs)
    elif isinstance(expression, TriccStatic):
        return expression.value
    
    return None
```

### OPERATOR_EXPORT Mapping

Maps TriccOperator to XLSForm conversion functions (in `strategies/export/xls_form.py`):

```python
OPERATOR_EXPORT = {
    TriccOperator.AND: tricc_operation_and,
    TriccOperator.OR: tricc_operation_or,
    TriccOperator.ISTRUE: tricc_operation_istrue,
    TriccOperator.ISFALSE: tricc_operation_isfalse,
    TriccOperator.EQUAL: tricc_operation_equal,
    TriccOperator.NOTEQUAL: tricc_operation_notequal,
    TriccOperator.SELECTED: tricc_operation_selected,
    TriccOperator.GREATERTHAN: tricc_operation_greaterthan,
    TriccOperator.LOWERTHAN: tricc_operation_lowerthan,
    # ... etc
}
```

**Example Converter**:
```python
def tricc_operation_and(expression, activity, G, node, processed_nodes, strategy, **kwargs):
    """Converts AND operation to XLSForm syntax."""
    first = convert_expression(expression.first, activity, G, node, processed_nodes, strategy, **kwargs)
    second = convert_expression(expression.second, activity, G, node, processed_nodes, strategy, **kwargs)
    
    if first and second:
        return f"({first} and {second})"
    elif first:
        return first
    elif second:
        return second
    return None
```

### Expression Utilities

From `models/base.py`:
- `and_join(expressions)`: Combines list with AND
- `or_join(expressions, elm_and=None)`: Combines list with OR, optionally adds AND condition
- `simple_and_join(expressions)`: Simple AND without grouping
- `clean_and_list(expression)`: Flattens nested ANDs
- `clean_or_list(expression)`: Flattens nested ORs
- `not_clean(expression)`: Optimizes NOT operations
- `nand_join(expressions)`: NOT AND combination

---

## 6. Key Files & Their Roles

### strategies/export/xls_form.py
**Role**: XLSForm export strategy implementation

**Key Components**:
- `XLSFormStrategy.execute()`: Main export entry point
- Calls `walktrhough_tricc_processed_stached()` with `convert` callback
- `OPERATOR_EXPORT` dict: Maps TriccOperator → conversion functions
- Operator conversion functions: `tricc_operation_and()`, `tricc_operation_or()`, etc.
- `validate()`: Uses ODK JAR for XLSForm validation

**Responsibilities**:
- Coordinate visitor walk through graph
- Provide operator conversion implementations
- Generate final Excel file with survey/choices/settings sheets
- Validate output with ODK tools

### builders/tricc_to_xls_form.py
**Role**: Converter functions and expression handling logic

**Key Components**:
- `convert()`: Main callback function for visitor
- `TRICC_BUILDERS`: Maps node types → converter functions
- `get_relevance()`: **CRITICAL** - Generates relevance from edge conditions
- `convert_expression()`: Recursively converts TriccOperation to XLSForm
- Type-specific converters:
  - `convert_note()`: Information nodes
  - `convert_calculate()`: Calculate nodes with expressions
  - `convert_input()`: Question inputs
  - `convert_activity()`: Activity containers (begin_group/end_group)
  - `convert_note()`, `convert_repeat()`, etc.
- `add_options()`: Generates choice lists (currently not called correctly - Issue #2)
- `get_export_name()`: Generates XLSForm field names from scv()
- `ODK_TRICC_TYPE_MAP`: Maps tricc types → ODK types

**Responsibilities**:
- Convert each node type to XLSForm row(s)
- Generate relevance from edge conditions and node applicability
- Handle calculate expressions
- Manage choice lists
- Create proper XLSForm field names

### visitors/tricc_project.py
**Role**: Visitor infrastructure and graph operations

**Key Components**:
- `walktrhough_tricc_processed_stached()`: **CRITICAL** - Core visitor implementation
- `is_ready_to_process()`: **CRITICAL** - Dependency checking
- `add_dangling_node()`: For dangling calculate management (currently not called - Issue #1)
- `unloop_from_node()`: Graph unlooping with scoring
- `make_main_implementation()`: Creates main activity implementation graph
- `import_mc_flow_from_activities()`: Activity expansion
- `expend_impl_activity()`: Activity expansion helper
- Helper functions: `get_element()`, `get_elements()`, `add_flow()`, `save_graphml()`, `hierarchical_pos()`

**Responsibilities**:
- Implement visitor pattern with stashing
- Check node processing readiness
- Manage graph transformations (unlooping, activity expansion)
- Provide graph utility functions

### models/base.py
**Role**: Core data models and utilities

**Key Components**:
- `TriccBaseModel`: Base class for all nodes
- `TriccRefMixin`: Provides `scv()` method
- `TriccActivity`, `TriccTask`, `TriccSequence`: Structural models
- `TriccOperation`: Expression tree structure with `get_references()`
- `TriccReference`: Reference to node
- `TriccStatic`: Literal value
- Expression utilities: `and_join()`, `or_join()`, `clean_and_list()`, etc.
- `make_instance()`: Creates node instances for unlooping

**Responsibilities**:
- Define data model structures
- Provide expression manipulation utilities
- Implement scv() naming
- Support instance creation

### strategies/transform/unlooped.py
**Role**: Techno-agnostic graph transformation

**Key Components**:
- `UnlooopStrategy.execute()`: Main transform entry point
- Calls: `make_main_implementation()`, `unloop_from_node()`, `import_mc_flow_from_activities()`

**Responsibilities**:
- Make graph acyclic (unlooping)
- Expand activities into main flow
- Structural transformations only (no expression generation)

### models/ordered_set.py
**Role**: Ordered set implementation for processing order

**Key Components**:
- `OrderedSet`: Set that maintains insertion order
- `get_latest_matching_str()`: **CRITICAL** - Finds latest instance of node

**Responsibilities**:
- Maintain processing order
- Resolve node references to latest instance
- Support instance management

---

## 7. Current Issues & Planned Fixes

The following issues have been identified and need to be fixed:

### Issue #1: Dangling Calculate Management

**Problem**: Some calculates may not be reachable from the main flow but are still needed (e.g., referenced by other nodes). These "dangling" calculates need to be added to ensure all dependencies are met.

**Current State**: 
- `add_dangling_node()` function exists in `visitors/tricc_project.py`
- Function is currently commented out or not called during visitor walk

**Solution**:
1. Activate `add_dangling_node()` in the visitor walk
2. After main walk completes, scan for referenced but unprocessed nodes
3. Add missing nodes to processed_nodes
4. Ensure their expressions are converted

**Location**: `visitors/tricc_project.py`, `builders/tricc_to_xls_form.py`

### Issue #2: Empty Choice Lists

**Problem**: Choice lists for select_one/select_multiple questions are empty in the XLSForm output.

**Current State**:
- `add_options()` function exists in `builders/tricc_to_xls_form.py`
- Function is not being called correctly during conversion
- Choice data exists in model but not being written to choices sheet

**Solution**:
1. Ensure `add_options()` is called for input nodes with choices
2. Verify choice list names match between survey and choices sheets
3. Check that choice values and labels are correctly extracted from model

**Location**: `builders/tricc_to_xls_form.py` → `convert_input()` function

### Issue #3: Wrong Export Names from Logic Serialization

**Problem**: When expressions are serialized to XLSForm, they generate incorrect field names, causing references to fail.

**Current State**:
- `get_export_name()` uses `clean_name(node.scv())`
- Expression conversion may not consistently use export names
- References in expressions may use scv() instead of export name

**Solution**:
1. Review `get_export_name()` logic and `clean_name()` implementation
2. Ensure all expression references use export names consistently
3. Verify reference resolution in `convert_expression()` uses export names
4. Check that `get_reference_export_name()` correctly resolves references

**Location**: `builders/tricc_to_xls_form.py` → `get_export_name()`, `convert_expression()`

### Issue #4: Pre-final/Final Diagnosis Management

**Problem**: It's unclear if pre-final and final diagnosis nodes are being managed correctly during conversion.

**Current State**:
- Diagnosis nodes have archetype "diagnosis"
- May have special handling requirements
- Pre-final vs final distinction may not be preserved

**Solution**:
1. Identify pre-final vs final diagnosis nodes in model
2. Verify converter handles both types correctly
3. Ensure correct XLSForm representation (possibly as calculates or notes)
4. Check that diagnostic logic is preserved

**Location**: `builders/tricc_to_xls_form.py`, `strategies/export/xls_form.py`

### Issue #5: Missing Calculates

**Problem**: Some calculate nodes are not appearing in the XLSForm output, even though they should be included.

**Current State**:
- May be related to Issue #1 (dangling calculates)
- May also be due to converter not handling certain calculate types
- Could be due to dependency resolution failing

**Solution**:
1. Ensure `convert_calculate()` is being called for all calculate nodes
2. Verify calculate expressions are being converted correctly
3. Check that all calculate dependencies are resolved
4. Confirm calculates are added to survey sheet with correct type

**Location**: `builders/tricc_to_xls_form.py` → `convert_calculate()` function

### Implementation Order

**Start with Issue #1** (Dangling Calculate Management) because:
- It affects Issue #5 (Missing Calculates)
- It's fundamental to dependency resolution
- Other issues may partially resolve once dangling nodes are handled

**Then proceed**: #2 → #3 → #5 → #4

---

## 8. Testing Guide

### Test Configuration

**Launch Configuration**: "tricc OG demo" (in `.vscode/launch.json`)

```json
{
    "name": "tricc OG demo",
    "type": "python",
    "request": "launch",
    "module": "tricc_og.tests.build",
    "args": ["demo"],
    "cwd": "${workspaceFolder}"
}
```

### Test File

**Input**: `tricc_og/tests/data/demo.drawio`

This Draw.io file contains a representative workflow with:
- Multiple activities
- Input questions
- Calculate nodes
- Conditional logic
- Choice lists
- Diagnosis nodes

### Running Tests

1. **Via VSCodium**: 
   - Open Run and Debug panel (Ctrl+Shift+D)
   - Select "tricc OG demo"
   - Click Start Debugging (F5)

2. **Via Command Line**:
   ```bash
   cd /mnt/data/Development/tricc
   python -m tricc_og.tests.build demo
   ```

### Expected Output

- **XLSForm file**: Generated Excel file with survey/choices/settings sheets
- **Validation**: ODK Validate JAR should pass without errors
- **Console output**: Processing messages showing node conversion

### Verification Checklist

After each fix, verify:

1. **Issue #1 Fix**:
   - [ ] All referenced calculates appear in output
   - [ ] No "unknown reference" errors
   - [ ] Dangling calculates have correct expressions

2. **Issue #2 Fix**:
   - [ ] Choices sheet is populated
   - [ ] Choice list names match survey sheet
   - [ ] Choice values and labels are correct

3. **Issue #3 Fix**:
   - [ ] All references use consistent export names
   - [ ] No invalid field name references
   - [ ] Expression syntax is valid XLSForm

4. **Issue #4 Fix**:
   - [ ] Pre-final diagnosis nodes are present
   - [ ] Final diagnosis nodes are present
   - [ ] Diagnostic logic is preserved

5. **Issue #5 Fix**:
   - [ ] All expected calculates appear in survey
   - [ ] Calculate expressions are correct
   - [ ] Calculate dependencies are satisfied

### Debug Output

To add debug output during testing:

```python
# In builders/tricc_to_xls_form.py or strategies/export/xls_form.py
import logging
logging.basicConfig(level=logging.DEBUG)
logger = logging.getLogger(__name__)

# In convert functions:
logger.debug(f"Converting node: {node.scv()}")
logger.debug(f"Edge conditions: {[e[3].get('condition') for e in edges]}")
logger.debug(f"Generated relevance: {relevance}")
```

---

## Architectural Principles to Preserve

When making any changes, always preserve these core principles:

1. **Edge-based expression storage** - Expressions stay on edge `condition` attributes
2. **Transform is techno-agnostic** - No expression generation in transform stage
3. **Export is techno-specific** - Expression generation happens in export
4. **Visitor pattern with stashing** - Dependency management through stashing mechanism
5. **scv() as universal identifier** - All nodes identified by system|code::version::instance
6. **Activity context preservation** - Activity references maintained through pipeline
7. **Instance resolution** - Latest instance resolution via `get_latest_matching_str()`
8. **MultiDiGraph structure** - Multiple edges between nodes for different conditions

---

## Future Development

Areas for potential enhancement:

1. **Additional Export Formats**: BPMN, FHIR PlanDefinition, etc.
2. **Enhanced Validation**: Pre-export validation of graph structure
3. **Expression Optimization**: Simplification of complex boolean expressions
4. **Cycle Detection**: Better handling of cyclic dependencies
5. **Debug Visualization**: Graph visualization with expression annotations
6. **Performance**: Optimization for large graphs (>1000 nodes)

---

## References

- **ODK XLSForm Spec**: https://xlsform.org/
- **NetworkX Documentation**: https://networkx.org/documentation/stable/
- **Draw.io Format**: XML-based graph format
- **FHIR Terminology**: http://hl7.org/fhir/terminology-module.html

---

## Appendix: Common Patterns

### Adding a New Export Strategy

```python
# 1. Create new strategy file
# strategies/export/my_format.py

from .base_export_strategy import BaseExportStrategy

class MyFormatStrategy(BaseExportStrategy):
    def execute(self, impl):
        # Walk graph
        walktrhough_tricc_processed_stached(
            impl.graph,
            main_start,
            self.convert_callback,
            processed_nodes,
            stashed_nodes,
            strategy=self
        )
        # Generate output
        return self.generate_output()
```

### Adding a New Node Type Converter

```python
# In builders/tricc_to_xls_form.py

def convert_my_node_type(G, node, processed_nodes, strategy, **kwargs):
    """Convert custom node type to XLSForm."""
    # Get relevance from edges
    relevance = get_relevance(G, node, processed_nodes, strategy, **kwargs)
    
    # Get export name
    export_name = get_export_name(node)
    
    # Add row to survey
    row = {
        'type': 'my_type',
        'name': export_name,
        'label': node.label,
        'relevant': relevance
    }
    strategy.df_survey = pd.concat([strategy.df_survey, pd.DataFrame([row])])

# Register in TRICC_BUILDERS
TRICC_BUILDERS[node.scv()] = {
    'my_archetype': convert_my_node_type
}
```

### Adding a New Operator

```python
# 1. Add to TriccOperator enum (models/base.py)
class TriccOperator(str, Enum):
    MY_OPERATOR = "MY_OPERATOR"

# 2. Add converter (strategies/export/xls_form.py)
def tricc_operation_my_operator(expression, activity, G, node, processed_nodes, strategy, **kwargs):
    first = convert_expression(expression.first, activity, G, node, processed_nodes, strategy, **kwargs)
    second = convert_expression(expression.second, activity, G, node, processed_nodes, strategy, **kwargs)
    return f"my_operator({first}, {second})"

# 3. Register in OPERATOR_EXPORT
OPERATOR_EXPORT[TriccOperator.MY_OPERATOR] = tricc_operation_my_operator
```

---

**End of Documentation**
