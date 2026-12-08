# Task 23 — PlanDefinition actions in the order of the flow

| Field | Value |
|-------|-------|
| **Status** | done (2026-12-08) |
| **Depends on** | 09, 22 |
| **Verified** | `test_plandefinition_actions_follow_the_xlsform_activity_order` (fixture `og_plan_order.yaml`); full suite 322 passed, 10 skipped (HEAD 657a900: 321); Global `feature/global-tricc` 7618cc6, 5 interventions × XLSForm + OpenSRP **ok** |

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
- The repeat number of a loop copy differs between the outputs (`appetite_test_Rr_200` in
  the XLSForm, `appetite-test-Rr-202` in OpenSRP): each output builds the project again,
  and the repeat counter keeps going.
- `order-test-b1…b5` are Questionnaires in OpenSRP but only calculates in the XLSForm
  (no group).

## Environment

`.venv` was rebuilt on `/usr/bin/python3.15` (`pip install -e . pytest`). og needs lazy
annotations (PEP 649, Python ≥ 3.14): `TriccOperation` names itself unquoted in its own
field annotation (`models/operation.py`). On 3.11 (uv's default interpreter, and the
old `.venv`), importing it fails with `NameError: name 'TriccOperation' is not defined`.
