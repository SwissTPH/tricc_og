# Task 02 — YAML input strategy (NetworkX / scv)

| Field | Value |
|-------|-------|
| **Status** | done |
| **Date** | 2026-08-27 |
| **Depends on** | 01 |

## Goal

Port `tricc_oo` `YamlStrategy` so the same fixtures load into og graphs. No `prev_nodes`. Node keys are `scv()`. Edge `condition` via existing `process_edge`.

## Mapping used at load

| YAML | og |
|------|----|
| document `type: start` | `TriccSegment`; start IS the segment |
| document `type: activity_start` | `TriccActivity` |
| `kind:` override | `segment` / `activity` / `intervention` |
| `process:` | `container.trigger`; indexed in `project.segments[process]` |
| capture types | `TriccTask` + codesystem concept + `display_type` |
| rhombus / end / goto / wait / bridge | `TriccSequence` |
| `calculate:` / `reference:` / `expression:` | node `expression` (CQL) |
| `relevance:` | node `applicability` |
| `${name}` in expressions | stripped to CQL identifier `name` |
| select `options` | FHIR-like `value_set` on the task |
| `goto.link` | after all docs: `nx.relabel_nodes` to target container (same as drawio) |
| no authored intervention | `assemble_default_intervention()` |
| `repeat` | stored on `attributes['repeat']`; also `instance` so same-code nodes do not collide (see task 04) |

## Files touched

- `tricc_og/strategies/input/yaml.py` — pydantic schema (compatible with oo fixtures) + `YamlStrategy.execute`
- `tricc_og/builders/yaml_to_tricc.py` — graph construction
- `tricc_og/tests/build.py` — import `YamlStrategy`, accept `.yaml`/`.yml`
- `pyproject.toml` — `PyYAML` dependency; also fixed the missing comma after `pyxform`

## CLI

```
python tricc_og/tests/build.py -i path/to/file.yaml -I YamlStrategy -o out/
```

Transform still imports `UnlooopStrategy` from a **zeroed** `unlooped.py` — CLI export will fail until that file is restored. Load + unit tests do not import it.

## Not ported (on purpose)

- `execute_linked_process` / `process_pages` / calculate generation from oo visitors
- Display `${REF}` CONCATENATE injection (label is stored raw; `note_text_injection.yaml` only checks the string)
- Populate FHIR helper (`type: populate` maps to `input` task + `context`/`period` attributes)
- Activity-level repeat override of node repeat
