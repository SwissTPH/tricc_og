# Task 08 — FHIR Questionnaire export

| Field | Value |
|-------|-------|
| **Status** | done |
| **Depends on** | 07 |
| **Verified** | `test_fhir_export.py` + YAML tests |

## Goal

Port the **reusable FHIR SDC layer** from `tricc_oo` `FHIRStrategy`: Questionnaire items from the og graph walk, terminology JSON, enableWhen / calculatedExpression as FHIRPath.

## What was done

- `tricc_og/strategies/export/fhir_form.py` — `FHIRStrategy`
- `tricc_og/builders/fhir/ids.py` — FHIR id helpers
- One Questionnaire per export container (segment after identity/unloop transform)
- `linkId` = `clean_name(scv())`
- Hidden calculates; choice `answerOption` from YAML value sets
- FHIRPath operators used by YAML calculates (`>=`, `=`, and/or, istrue, …)

## Not in this pass (still in oo)

- CQL helper libraries and `$populate`
- StructureMap / FML extraction
- Repeat-aware Observation accessors
- FSH serializer
- RelatedPerson / register
