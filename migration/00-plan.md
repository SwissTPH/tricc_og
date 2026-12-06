# Migration plan — tricc_oo features into tricc_og

| Field | Value |
|-------|-------|
| **Status** | In progress |
| **Started** | 2026-08-27 |
| **Source** | `/mnt/data/Development/tricc_oo` |
| **Target** | `/mnt/data/Development/tricc` (`tricc_og`) |

## Goal

Bring the relevant `tricc_oo` features into `tricc_og`, which already uses NetworkX and a code-system (`scv`) identity. Do **not** port the `prev_nodes` / `next_nodes` walk. Keep edge-stored conditions.

First vertical slice: **YAML input + careplan containers + tests that do not need the walk**.

## Locked decisions

1. **Identity** is `scv()` (`system|code|version::instance`). Graph nodes are those strings. Expressions live on **edges** (`condition`), not on `prev_nodes`.
2. **Careplan hierarchy** (authored): `Project → Intervention → Segment → Activity → Task`.
3. **`TriccSegment` is a distinct class**, shaped like `TriccActivity` (own `graph`, own starts) but rooted at a **main start** (`type: start`). Different class so `isinstance` can tell process pages from reusable activity pages.
4. **`TriccIntervention`** is also a graph container (schedulable unit). A project with no authored intervention gets a default one wrapping all segments.
5. **Repeat is not implemented yet.** Policy when it is: a new repeating integer creates a **new instance from the beginning**; the same concept + same integer **reuses** that instance. YAML already stores `repeat` and uses it as `instance` when two same-code nodes would collide.
6. **Do not modify `tricc_oo` first** for this slice. YAML load and container models do not need a walk-engine rewrite in oo. See `05-walk-engine.md`.
7. YAML activity fixtures stay compatible with `tricc_oo/tests/data/yaml/*.yaml`. A document with `type: start` becomes a `TriccSegment`; `type: activity_start` becomes a `TriccActivity`.

## Conceptual mapping (oo → og)

| tricc_oo | tricc_og |
|----------|----------|
| `TriccProject.pages` | `TriccProject.activities` + `segments` + `interventions` |
| `TriccProject.start_pages[process]` | `TriccProject.segments[process]` → list of `TriccSegment` |
| `TriccNodeActivity` (activity_start page) | `TriccActivity` |
| `TriccNodeActivity` (main start page) | `TriccSegment` |
| `TriccNodeMainStart` | the `TriccSegment` itself (start IS the container, same as drawio) |
| `TriccNodeActivityStart` | the `TriccActivity` itself |
| `TriccNodeInteger` / select / note / calculate | `TriccTask` + `display_type` + codesystem concept |
| rhombus / end / goto / wait / bridge | `TriccSequence` |
| `prev_nodes` / `next_nodes` | `graph.in_edges` / `out_edges` |
| node `relevance` | node `applicability` **and/or** edge `condition` |
| `node.name` | `node.code` (system `default` unless `system.code`) |
| `process` on start | `TriccSegment.trigger` / `TriccActivity.trigger` |
| YAML `calculate:` / `reference:` | node `expression` via CQL parser |

## Pipeline (unchanged)

```
Input strategy → Transform strategy → Export strategy
```

YAML is an **input** strategy. It must produce the same authored graph shape as drawio: NetworkX `MultiDiGraph`, `scv` keys, edge attributes `condition` / `activity` / `flow_type`.

Transform (unloop, expand activities) and export (walk + expressions) are **out of scope** for the first slice except for not breaking existing drawio grouping.

## What this slice does

- Models: `TriccSegment`, `TriccIntervention`; project indexes.
- Drawio: a page with a main start is created as `TriccSegment`.
- YAML strategy + builder.
- Copy YAML fixtures; tests for load + structure (not inheritance/goto-inject/repeat-merge).

## What this slice does not do

- Repeat semantics beyond storing `repeat` and disambiguating `scv` via `instance`.
- Goto snippet injection / wait wrapping (walk / transform).
- Inheritance / version merge (`get_version_inheritance`).
- Populate FHIR helper.
- OpenSRP / FHIR export.
- CarePlan `schedule` connectors (immediate default only).
- Full unloop / goto snippet inject / inheritance (identity copy + cycle unloop is restored).

## Suggested later order

1. Repeat instances (`04-repeat-instances.md`)
2. Walk / unloop using NetworkX (`05-walk-engine.md`) — also recover `unlooped.py`
3. Goto as activity placeholder (already partially done in drawio `process_activities`)
4. Inheritance using codesystem + latest matching `scv`
5. Export strategies from oo that still make sense on the og graph
   - [x] XLSForm (`07`)
   - [x] FHIR Questionnaire (`08`)
   - [x] OpenSRP PlanDefinition + Composition + extraction StructureMap (`09`)
   - [x] CHT / CHT-HF (`10`)
   - [x] Runtime + ODK parity (`11`) — pandas 3, Drive auth, drawio Yes/No + option media, one xlsx, export names, calculates on file, isolated-calc walk
   - [x] ODK validity + coverage (`12`) — pyxform validation, non-empty calculations, group relevance, unique names, coverage checklist

## Resume checklist

- [x] `01-careplan-hierarchy.md` done
- [x] `02-yaml-strategy.md` done
- [x] `03-yaml-tests.md` done (`29 passed`)
- [x] `06-oo-segment.md` done (`TriccSegment` in tricc_oo)
- [x] `07-xlsform-export.md` done
- [x] `08-fhir-export.md` done
- [x] `09-opensrp-export.md` core package done
- [x] `10-cht-cht-hf.md` done
- [x] `11-runtime-and-odk-parity.md` done
- [x] `12-odk-validation-and-coverage.md` done
- [x] `13-identity-instance-repeat.md` done (goto resolved in the transform; implementation graph builds activity repeats)
- [x] `14-odk-validate-and-logic-cycles.md` done (ETAT passes ODK Validate)
- [x] `04-repeat-instances.md` done 2026-12-06 (one open FHIR point: skips across questionnaires)
- [ ] Remaining walk tasks (`05` still partial)
