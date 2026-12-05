# Task 06 — TriccSegment in tricc_oo

| Field | Value |
|-------|-------|
| **Status** | done |
| **Date** | 2026-08-27 |
| **Repo** | `/mnt/data/Development/tricc_oo` |

## Goal

Add `TriccSegment` in tricc_oo, going along with **main start**, so oo and og share the same careplan vocabulary.

## Difference vs og (locked)

| | tricc_og | tricc_oo |
|--|----------|----------|
| Segment class | `TriccSegment(TriccActivity)` | `TriccSegment(TriccNodeActivity)` |
| Main start | **is** the segment (start node replaced by the container) | **stays a node** (`TriccNodeMainStart` = `segment.root`) |
| Activity page | `activity_start` IS the activity | `TriccNodeActivityStart` = `activity.root` |

oo cannot fold the start into the container without rewriting prev/next. The class split is still useful for `isinstance` and `project.segments`.

## Files (oo)

- `tricc_oo/models/base.py` — `TriccNodeType.segment`
- `tricc_oo/models/tricc.py` — `TriccSegment`, `node_container_for_root`, `TriccProject.segments` / `register_segment`, instance root update for `TriccNodeMainStart`
- `tricc_oo/converters/xml_to_tricc.py`
- `tricc_oo/strategies/input/yaml.py`
- `tricc_oo/strategies/input/base_input_strategy.py`
- `tricc_oo/visitors/tricc.py` (`create_determine_diagnosis_activity`)
- export maps: xls_form `GROUP_TRICC_TYPE`, FHIR concept/questionnaire mappers, OCL datatype
- `tests/test_segment.py`
- `feature/tricc-segment.md`
