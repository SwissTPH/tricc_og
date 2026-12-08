# Task 14 — ODK Validate, logic cycles, XPath function parity

| Field | Value |
|-------|-------|
| **Status** | done |
| **Depends on** | 12, 13 |
| **Verified** | 179 tests; ETAT ODK — pyxform valid **and** `Xform is valid!` from ODK Validate |

## Why

Tasks `12` and `13` reported ETAT as "valid" on the strength of pyxform alone. It was
not. `ODK_Validate.jar` was committed to `strategies/export/` and
`_ensure_odk_validate_jar()` existed, but **nothing ever called it**, so the real check
never ran. Against the jar the form failed:

```
>> XForm is invalid.
Cycle detected in form's relevant and calculation logic!
  ${cv_tt_o2_2nd_m_004} ${select_FKnkeBRB23bGKAKp5A5V_39} ${FKnkeBRB23bGKAKp5A5V_47} ...
```

pyxform checks the workbook. It does not build the relevant/calculation dependency
graph, so circular logic converts cleanly and is refused later by JavaRosa.

Four separate faults, each hidden behind the last:

1. **The cycle.** Task `12` exports nodes the walk never reached, rather than dropping
   them. Those nodes sit in a graph cycle the transform could not unloop, so their
   relevances reference each other in a loop.
2. **`GetRepeatedValue`** had no operator in og, so it fell through to `NATIVE` and was
   emitted verbatim: *"cannot handle function 'GetRepeatedValue'"*.
3. **`Max`**, and 12 other tricc_oo function names, likewise.
4. **`Group has no children!`** — sending every calculate to the root (`13`) empties a
   container whose content was only calculates.

## Locked

- **ODK Validate runs on every ODK export.** `validate()` converts with pyxform, then
  puts the XForm through the jar. Skipped with a warning when java or the jar is
  missing, never silently assumed to pass.
- **`odk_validate = False` for non-ODK runtimes.** The CHT strategies target Enketo
  through cht-core and use CHT idioms (an `inputs` group relative to `./source`,
  `../inputs/...` lookups) that JavaRosa rejects. Judging them by ODK Validate is the
  wrong check, not a licence to ignore it elsewhere.
- **A logic cycle clears a relevance, never a calculation.** Dropping a relevance shows
  a question more often; changing a calculation changes a value. When a cycle runs only
  through calculations the export refuses to touch it and stays invalid.
- **A cycle is always reported as mermaid.** The loop is a fault in the authored
  diagram, so `_break_dependency_cycles` logs it as a mermaid flowchart to paste into
  mermaid.live, the way tricc_oo does with `generate_stashed_loop_mermaid`.
- **`repeat=1` is the base collection**, like `instance=1`: no `_Rr_` suffix and no
  instantiation. This matches tricc_oo ("omitted `repeat` behaves as `repeat=1`") and
  removes the redundant `_Rr_1` containers `13` was producing.
- **An unmapped CQL function name is a bug, not a fallback.** `NATIVE` emits the name
  verbatim, which JavaRosa rejects. `FUNCTION_MAP` mirrors tricc_oo.

## Work

| File | Change |
|------|--------|
| `strategies/export/xls_form.py` | `validate_xform` (the jar); `odk_validate` flag; `_break_dependency_cycles` + `_cycle_mermaid` + `_dependency_edges`; `_drop_empty_groups`; `tricc_operation_*` for the ported operators and `get_repeated_value` |
| `strategies/export/xlsform_cht.py` | `odk_validate = False` |
| `models/operation.py` | `GET_REPEATED_VALUE`, `ABS`, `MIN`, `MAX`, `SUM`, `TODAY`, `NOW`, `LENGTH`, `NORMALIZE_SPACE`, `MATCHES`, `FORMAT_DATE`, `COUNT_SELECTED`, `CAST_STRING`, `CAST_BOOLEAN` |
| `builders/cql_to_operation.py` | those names mapped |
| `builders/tricc_to_xls_form.py` | `repeat=1` carries no suffix |
| `strategies/transform/unlooped.py` | `repeat=1` does not instantiate |

`GetRepeatedValue(<concept>, <slot>)` is a plain reference in og, because a repeated
capture is named `<concept>_Rr_<slot>`: `GetRepeatedValue("etat.r.006", 2)` becomes
`${r_006_Rr_2}`, slot 1 `${r_006}`. tricc_oo resolves the slot while resolving the
reference and renders the operator transparently; og has no such step, so the operator
builds the name.

## ETAT

| | after `13` | after `14` |
|--|--------|--------|
| pyxform | valid | valid |
| **ODK Validate** | **invalid — logic cycle** | **`Xform is valid!`** |
| survey rows | 919 | 822 |
| export groups | 87 | 75 |
| duplicate names | 0 | 0 |
| `_Rr_1` names | present | 0 |
| calculates inside a group | 0 | 0 |

Fewer rows and groups than `13` because `_Rr_1` no longer duplicates the base container
and empty groups are dropped.

## Coverage and list names

- **`list_name` goes through the export charset.** A `value_set` name is an scv, so the
  choices sheet carried `etat|c.004` and the survey `select_one etat|c.004`. Both sides
  come from `add_options`, so cleaning it once fixes both; `add_not_available_option`
  too. All 40 ETAT lists are now `[0-9A-Za-z_]+`.
- **Coverage only expects display nodes** (`produces_survey_row`); see `12`. On ETAT the
  gap count went from 97 "missing" concepts to **12**, and those 12 are real: they exist
  in the code system with **no graph node at all** — `phenobarbitone_im_2nd`,
  `paraldehyde_im_mg`, `phenobarbitone_10mg`, `paraldehyde_im_ml`, `cv.tt.u2.2nd.001`,
  `cv.tt.u2.m.002` and friends, i.e. the under-2 convulsion treatment. They are
  registered as concepts during import but never become nodes, so nothing downstream can
  place them. Worth chasing in the diagram or in `get_nodes`.

| ETAT coverage | count |
|---|---|
| concept on the survey | 308 |
| concept in the choices | 110 |
| concept attached (hint/help/image) | 57 |
| concept structural (`__root__`) | 1 |
| **concept MISSING** | **12** |
| node on the survey | 669 |
| node structural (rhombus 60, end 3, goto 2, segment 1) | 66 |
| node `extra` (rhombus kept because referenced) | 3 |

## Still open

- Two relevances are cleared to break the remaining cycle in
  `Treatment_convulsions_age_2_weeks_2_dose`. The mermaid diagram in the log points at
  the loop in the diagram; the real fix is the unloop (`05`) or the source.
- The option-code mismatch from `13` is unchanged: 62 of 65 codes used in `selected(...)`
  are absent from the choices sheet. ODK Validate does not check the second argument of
  `selected()`, so it passes and those conditions are always false.
