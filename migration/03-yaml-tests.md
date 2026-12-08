# Task 03 — YAML fixtures and tests

| Field | Value |
|-------|-------|
| **Status** | done |
| **Date** | 2026-08-27 |
| **Depends on** | 01, 02 |
| **Verified** | `python3 -m pytest tricc_og/tests/test_yaml_strategy.py` → **29 passed** |

## Goal

Use the oo YAML fixtures as the first regression net. Tests that only need **load + graph shape** should pass. Tests that need the walk, inheritance merge, goto snippet inject, or repeat skip are documented as later.

## What was done

- Copied all `tricc_oo/tests/data/yaml/*.yaml` → `tricc_og/tests/data/yaml/`
- `tricc_og/tests/helpers.py` — `load_yaml_project`, `get_container`, `get_node_by_code`
- `tricc_og/tests/test_yaml_strategy.py`

## Tests that assert behaviour (not just load)

| Test | Fixture | What it checks |
|------|---------|----------------|
| `test_basic_flow_hierarchy_and_calculate` | `basic_flow_with_calc.yaml` | intervention → segment → tasks; `age >= 18` → `more_or_equal` |
| `test_select_with_options_valueset` | `select_with_options.yaml` | option codes on `value_set` |
| `test_minimal_decision_rhombus_edges` | `minimal_decision.yaml` | rhombus sequence node + both outgoing edges |
| `test_sibling_order_preserves_authored_edges` | `sibling_order.yaml` | out-edge order from start |
| `test_help_hint_stored_on_task` | `help_hint_itemcontrol.yaml` | `hint` / `help` attributes |
| `test_note_label_kept` | `note_text_injection.yaml` | display still contains `age` (no CONCATENATE yet) |
| `test_activity_start_is_activity_not_segment` | `concept_repeat_activity_inherit.yaml` | `activity_start` → `TriccActivity`; repeat attrs stored |
| `test_goto_link_resolved_to_target_container` | `goto_snippet_injection.yaml` | goto relabeled to module activity |
| `test_repeat_disambiguates_same_code_instances` | `repeat_value_reference.yaml` | two `weight` nodes, `instance` 1 and 2 |
| `test_two_documents_same_process_both_loaded` | `inheritance_versioning_basic.yaml` | both pages exist; **no** version merge |
| `test_all_yaml_fixtures_load` | every `*.yaml` | parses, has nodes and a start |

## Explicitly not covered (need walk / transform)

- Inheritance merge (`is_eligible` v1+v2) — `inheritance_*.yaml` only **load**
- Goto snippet `instance=-1` inlining and wait wrapping
- Shared activity instance / multi-caller wait (`goto_shared_activity_two_callers.yaml`, `goto_instance_multi_caller.yaml`)
- `GetRepeatedValue` and skip-if-already-answered
- Populate context → FHIR initial expression
- Text injection CONCATENATE on `display`

## How to re-run

```
cd /mnt/data/Development/tricc
python3 -m pytest tricc_og/tests/test_yaml_strategy.py -q
```
