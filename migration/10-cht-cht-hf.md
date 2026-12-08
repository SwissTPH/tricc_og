# Task 10 — CHT and CHT-HF XLSForm strategies

| Field | Value |
|-------|-------|
| **Status** | done |
| **Depends on** | 07 |
| **Verified** | `test_cht_export.py` |

## Done

- `XLSFormCHTStrategy` prepends CHT `inputs` / `user` / `contact` groups, hidden source fields, patient_sex/name calculates, created_by* aliases, and a `version()` hidden field.
- `XLSFormCHTHFStrategy` keeps the wrapper but skips contact sex/name injection and raises on AgeInDays/Months/Years.
- Hook: `XLSFormStrategy.finalize_survey()` so CHT can wrap the walked survey without rewriting the walker.
- Base XLSForm now injects `version()` on write; CHT still prepends `inputs`. Calculates are inserted **before** `version()` on the `.xlsx`.

## Not ported yet

- CHT pause/task split (`get_last_prev_index` / after-pause questionnaires)
- pyxform → XForm XML + zip media
- Contact-summary vs `inputs` populate routing (`populate_uses_inputs_group`)
- zscore LMS tables (CDSS parent in oo)
