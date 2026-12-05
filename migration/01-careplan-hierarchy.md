# Task 01 — Careplan hierarchy models

| Field | Value |
|-------|-------|
| **Status** | done |
| **Date** | 2026-08-27 |

## Goal

Represent `Project → Intervention → Segment → Activity → Task` in tricc_og without flattening everything into `TriccActivity`.

## Locked decision

`TriccSegment` is **like** `TriccActivity` (own `graph`, `starts`, `make_instance`) but a **different class**. A page/document rooted at a **main start** (`type: start`) is a segment. A page rooted at `activity_start` stays a `TriccActivity`. The main start **is** the segment (same pattern drawio already used: start node replaced by the container).

`TriccIntervention` is the same idea one level up: graph container whose nodes are segments. Unauthored projects get a default intervention wrapping every segment (immediate edges, no `schedule` yet).

## What was done

- Added `TriccSegment(TriccActivity)` and `TriccIntervention(TriccActivity)` in `tricc_og/models/base.py`.
- `TriccActivity.starts` is a `Set` with `default_factory=set` (was `List = set()`).
- `TriccProject` now has:
  - `segments: Dict[str, List[TriccSegment]]` keyed by process name (`trigger`)
  - `interventions: Dict[str, TriccIntervention]`
  - `order: List[str]` process names
  - `register_segment()`, `iter_graph_containers()`, `get_by_authored_id()`
- Drawio: a diagram with a main start is constructed as `TriccSegment` (`create_activity`).
- `get_archetype()` distinguishes intervention / segment / activity (subclasses before parent).

## Files touched

- `tricc_og/models/base.py`
- `tricc_og/models/project.py`
- `tricc_og/models/__init__.py`
- `tricc_og/visitors/tricc_project.py` (`get_archetype`)
- `tricc_og/builders/drawio_to_tricc.py` (`create_activity` class choice)
- `tricc_og/strategies/input/drawio.py` (segment indexing)

## How it looks after YAML load (example)

`basic_flow_with_calc.yaml`:

- Intervention `yaml_test`
- Segment `basic_flow` (`trigger=main`) is a node of the intervention
- Graph nodes: `basic_flow` (the segment), `age`, `is_adult`, `end_basic`
- Edges: segment → age → is_adult → end_basic, conditions on edges

## Left for later

- Authored `schedule` connectors between interventions.
- Multiple named interventions (YAML `kind: intervention` is parsed but not exercised by fixtures).
- `make_main_implementation()` still walks `project.segments[proc]` as a list of graph containers; it should eventually instantiate `TriccSegment` only.
- Tasks belonging to several activities (TODO.md) — not started.
