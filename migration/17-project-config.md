# Task 17 — Project folder (`tricc.yaml`), terminology texts, intervention name

| Field | Value |
|-------|-------|
| **Status** | done (follow-up `start` is parsed and stored, not exported; mixed input strategies not supported) |
| **Depends on** | 16 |
| **oo specs** | feature/20260907-project-config, feature/20260915-intervention-start (config part), feature/20261008-intervention-name-replaces-form-id, feature/20261008-concept-texts-q-display-and-message-tree (texts from terminology), fix/20261203-drawio-folder-tricc-yaml |
| **Verified** | `test_project_config.py` (10); CLI `build.py -i <folder>` builds `og_codes_only`; suite 232 passed, 10 skipped |

## What changed

| File | Change |
|------|--------|
| `models/project_config.py` (new) | `TriccProjectConfig`, `TriccInterventionConfig`, `TriccInterventionStart`, `TriccStartWindow`, `TriccBlockConfig` — same file format as oo. `kind` / `applicability` / `segment` on an intervention are errors; `start.on` is `demand` or `follow_up`; an unquoted `on:` key (YAML 1.1 boolean `True`) is accepted. |
| `models/project.py` | `terminology` (code → concept), `config`, `intervention`, `decision_tables`, `parameters`; `form_name()` = intervention `name` (default `id`). |
| `builders/terminology.py` (new) | `load_terminology` registers each CodeSystem and indexes its concepts (nested ones included); the `default_code_system` (url, id or name) wins a code clash. `concept_text(project, code, use, lang)` gives display / hint / help (designation use `https://tricc.org/CodeSystem/designation-use`). |
| `builders/yaml_to_tricc.py` | a node or option without a label takes it from the terminology (by `name`, else `concept`); hint / help likewise. |
| `strategies/input/yaml.py` | `new_project()` + `execute(..., project=)` so the runner loads terminology before the activities; an activity id already loaded (same file in two globs) is skipped with a warning. |
| `runner.py` (new) | `run_project(folder, output, …)`: one fresh project per intervention × output strategy, output in `{out}/{Strategy}/{intervention_id}/`; blocks listed in `tricc.yaml` are loaded with the activities; without interventions the folder's top-level drawings are one implicit intervention and `tricc.yaml` / decision tables are never fed to the input strategy. Every job is reported; one failure does not stop the others. |
| `strategies/export/xls_form.py` | `_form_identity`: with an intervention, its `name` names the form and the file; a drawing's `form_id` is ignored with a warning. FHIR / OpenSRP already use `project.code`, which is the intervention name. |
| `tests/build.py` | `-i <folder with tricc.yaml>` goes through the runner; `-O` overrides the project's output strategies. |

## Not done

- `start` (demand condition, follow-up due/window) is parsed and kept on
  `project.intervention`, but the CHT task / OpenSRP PlanDefinition follow-up action are
  not exported (P3).
- `activity` as `{Strategy: [globs]}` with more than one strategy: logged, first one used.
- Drive URLs in `activity` globs are skipped by the og runner (the CLI still downloads them
  for single-file builds).
- `parameters.tricc_version` gate and image size caps: not applicable as such (og has its
  own version); not checked.
- Languages beyond the default: designations are read in the default language only.

## Fixtures

- `tests/data/projects/og_codes_only` (og): codes-only activities, nested option concepts,
  a hint designation, a shared activity file, a legacy `form_id`, a table file.
- oo `decision_tables`, `requires`, `block_params` copied for tasks 18 / 20.
