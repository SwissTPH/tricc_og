# Task 23 — PlanDefinition actions in the order of the flow

| Field | Value |
|-------|-------|
| **Status** | done (2026-12-08) |
| **Depends on** | 09, 22 |
| **Verified** | `test_plandefinition_actions_follow_the_xlsform_activity_order` (fixture `og_plan_order.yaml`), `test_determinism.py`; full suite 329 passed, 10 skipped (HEAD 657a900: 321); Global `feature/global-tricc` 7618cc6, 5 interventions × XLSForm + OpenSRP **ok**; outputs identical across `PYTHONHASHSEED` 1–4 |

## Symptom

The OpenSRP Intervention PlanDefinition listed the activity Questionnaires in no
meaningful order. Global `child` (69 actions) started with *Additional Clinical
Questions, IM Antibiotics, Zinc Supplement…*, with Registration 33rd and Danger Signs 56th.
The order also changed from one run to the next. The item order inside each
Questionnaire was right.

## Cause

`FHIRStrategy.execute` iterated `self.project.implementations` directly, and fell back
to `iter_export_containers` only when that was empty. `implementations` is a
`Set[TriccActivity]` (`models/project.py`), so the Questionnaires were built in hash
order, which Python randomises per process (`PYTHONHASHSEED`).
`OpenSRPStrategy.generate_intervention_plandefinition` writes one action per
Questionnaire in `self.questionnaires` order, so the PlanDefinition got the same order.

The XLSForm (`XLSFormStrategy.execute`) always iterates `iter_export_containers`:
segments in process order (`project.order`, otherwise the authored order of
`project.segments`), then `project.activities` in insertion order, which includes the
unloop copies and segment instances, then any other implementation sorted by scv.

## Fix

`fhir_form.py`: `containers = list(iter_export_containers(self.project))`. Both outputs
now walk the containers in the same order. `iter_export_containers` already prefers the
implementation of each container and yields every implementation once, so the set of
Questionnaires is unchanged. Loop copies (`appetite-test-Rr-…`) and instances
(`…-Ii-n`) come where the unloop puts them in `project.activities`, as in the XLSForm.

## Verified

- Test (`test_fhir_export.py`): the og fixture `og_plan_order.yaml` has segments
  authored out of process order, an activity called from two segments (instance
  `measure_Ii_4`) and an activity called inside a loop (copy `test_Rr_…`). The
  PlanDefinition action order must equal the order of the top-level XLSForm groups:
  `testing, registration, dose, test, danger_signs, measure, measure_Ii_4, test_Rr`.
  Without the fix it fails on every run (checked 3×).
- Global 7618cc6, `child`, `yi`, `child_after_test`, `yi_after_test`, `facility`: XLSForm
  (pyxform + ODK Validate) and OpenSRP all **ok**. In each intervention, the PlanDefinition
  actions follow the top-level XLSForm groups (on the names both outputs hold).
- With `PYTHONHASHSEED=0`, at 657a900 and with the fix: XLSForm survey and choices
  identical row for row in all 5. OpenSRP Questionnaires identical (same files, same
  content apart from date/version). Only the PlanDefinition order changed.

Global `child`, first 10 actions:

| # | before (657a900, one run; changes per run) | after |
|---|---|---|
| 1 | urine-test-Rr-201 | evaluation |
| 2 | diarrhoea | registration |
| 3 | cloxacillin | follow-up-for-children |
| 4 | return-immediately | danger-signs |
| 5 | loratadine | weight-measurement |
| 6 | wheezing | symptoms |
| 7 | additional-clinical-questions | breastfeeding-assessment |
| 8 | tetracycline-pre-referral | vaccination |
| 9 | order-test-b4 | prevention-vitamin-a |
| 10 | plan-a-rehydration | deworming |

`evaluation` comes before `registration` because the XLSForm writes it there too: its top
level opens with the segment groups `segment_registration_child`, `tests`,
`determine_diagnosis`, `general_feeding_recommendations` (empty in FHIR, dropped), then
`evaluation`, `registration`. The loop copies are last in both outputs.

## Seen, not changed

- The `requires` encounter inputs (`enc_*` rows) of `child_after_test` and
  `yi_after_test` change order between XLSForm runs. That is another set iteration, in
  `requires`, not in this path; with a fixed hash seed the forms are identical.
  Fixed in [Deterministic order](#deterministic-order-implementations-and-requires).
- The repeat number of a loop copy differs between the outputs (`appetite_test_Rr_200` in
  the XLSForm, `appetite-test-Rr-202` in OpenSRP): each output builds the project again,
  and the repeat counter keeps going.
- `order-test-b1…b5` are Questionnaires in OpenSRP but only calculates in the XLSForm
  (no group).

## Deterministic order: implementations and requires

The fix above orders FHIR, but `project.implementations` stayed a plain `set`, and two
builds with different `PYTHONHASHSEED` still differed.

### Global before (HEAD 9257616, seeds 1 and 2)

16 of 551 output files differ, all in `child_after_test` and `yi_after_test`, all
order-only (same rows, other order): the XLSForm and CHT `.xlsx` and `_coverage.csv`,
the OpenSRP CodeSystems (`CHE`, `default`, the intervention's) and the
`tests-after-*` Questionnaire. The other three interventions were already identical.

### Cause

`apply_requires` (`strategies/transform/requires.py`) creates the encounter read of a
required concept that is asked again (Q3, migration/15) in a loop over
`required & set(asked)`: a set of strings, in hash order. The reads are added to the
first segment's graph in that order, so the `enc_*` rows, their CodeSystem concepts and
the Questionnaire items followed the hash seed. The reads of the concepts that are only
*referenced* were already made in graph order (the `rewrite` walk).

### Fix

- `requires.py`: the loop walks `asked` (a dict filled in graph order) and skips the keys
  not in `required`.
- `models/project.py`: `implementations` is an `OrderedSet` (`models/ordered_set.py`,
  already used by the exporters), default `OrderedSet()`; a `before` validator turns a
  set or list given at construction into one. The unloop adds the containers in
  `iter_export_containers` order, each loop copy just before the container it was cut
  from. `iter_export_containers` is unchanged, and FHIR keeps iterating it (flow order).
- `builders/mc_to_tricc.py`: `add_flow_from_instances` collects the dangling nodes in an
  `OrderedSet`; its callers link each one from the start, so the edge order of a
  MedAL-Creator input followed the hash seed (not used by Global).

### Other set iterations (checked, not changed)

They reach no output order, or are sorted first:

| Where | Why it is safe |
|---|---|
| `requires.py` `required`, `collected`; `concepts_of_files`, `required_concepts` | membership only |
| `option_codes.py` `nodes`, `options[…]` code sets, `owners` | membership; `selected` sorts the selects |
| `saves.py` `authored`; `calls.py` `collected`, `read`, `seen` | membership only |
| `segments.py`, `diagnosis_workflow.py`, `decision_table.py`, `tricc_project.py` `seen` | membership; the walk is over lists/graphs |
| `xls_form.py` `_survey_names`, `referenced`, `choice_values`, `base_names`, `duplicated`, `optional_marker_names` | membership; `lms_tables` is iterated `sorted` |
| `tricc_to_xls_form.set_export_systems` `PREFIXED_SYSTEMS` | membership; logged `sorted` |
| `operation.py` `clean_or_list` | `sorted(set(…), key=repr)` |
| `operation.py` `get_datatype` `rtype` | one value or `"mixed"` |
| `tricc_project.py` unloop `edges_activities`, `activities` | count / membership |
| `TriccProject.contexts` (`get_context`) | lookup by (system, code, version): at most one match |
| `TriccActivity.starts` (`next(iter(…))`, `list(…)[0]`) | one start per container: checked on every implementation of the 5 Global interventions and of the `tests/data/yaml` fixtures. With several, the pick would follow the hash order. Left a `Set`: every builder fills it |

### Verified

- `test_determinism.py`: each probe runs in a fresh interpreter with `PYTHONHASHSEED`
  1–6. `test_implementations_keep_the_order_the_transform_adds_them` pins the order of
  `implementations` for `og_plan_order.yaml`; `test_requires_encounter_reads_follow_the_flow`
  pins `enc_weight, enc_muac, enc_temp, enc_resp_rate` for the `requires` project, whose
  `consult` now asks `temp` and `resp_rate` again. Without the fix the first fails and
  the second fails for seeds 1, 2 and 5.
- Full suite: 329 passed, 10 skipped (322 + 7 new).
- Global (read-only copy `/tmp/global-cmp/global.tricc`), `run_project` with
  `XLSFormStrategy`, `XLSFormCHTStrategy`, `OpenSRPStrategy`: all 15 builds **ok** with
  seeds 1, 2, 3 and 4, and the 551 output files are identical between the seeds (the
  `.xlsx` compared sheet by sheet without `settings`, the text files with dates and
  timestamps masked).

## Environment

`.venv` was rebuilt on `/usr/bin/python3.15` (`pip install -e . pytest`). og needs lazy
annotations (PEP 649, Python ≥ 3.14): `TriccOperation` names itself unquoted in its own
field annotation (`models/operation.py`). On 3.11 (uv's default interpreter, and the
old `.venv`), importing it fails with `NameError: name 'TriccOperation' is not defined`.
