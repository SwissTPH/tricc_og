# Task 21 — Export fixes (XLSForm/CHT, FHIR/OpenSRP)

| Field | Value |
|-------|-------|
| **Status** | done for the items below; the rest is listed under *Not ported*; page/node clash (15 Q5) done 2026-12-05 (fbc33c4) |
| **Depends on** | 16–20 |
| **Verified** | `test_export_sync.py` (8); full suite 301 passed, 10 skipped; fixture sweep 121 / 126 (task 22) |

## Ported

| oo spec | og change |
|---|---|
| fix/20261125-xpath-text-literals | `xpath_literal`: a text with `'` is quoted with `"`; one with both is a `concat()` (XPath has no escape). Used for every string literal. |
| fix/20261116-content-version-reference | `GetContentVersion()`: XLSForm `${version}` (the hidden field `inject_version` adds), FHIRPath `%questionnaire.version`. |
| fix/20261203-lang-singleton-reset | `SingletonLangClass.__init__` keeps the collected `.po` messages. |
| fix/20260902-select-operand-coded-equality | a yes/no question is a FHIR boolean item: `= 'yes'` / `= 'no'` → `= true` / `= false` (both the questionnaire serializer and the shared one). |
| fix/20260831-fhirpath-empty-safe-math | `multiplied`, `divided`, `modulo`, `round`, `abs` on the answer values (empty propagates; no error on an empty answer) — done with task 22. |
| fix/20260909-opensrp-empty-main-questionnaire-dangling-library | emptiness is recursive: a questionnaire holding only (nested) empty groups is dropped. og writes no Library, so there is none left dangling. |
| (sweep) `get_repeated_value` in FHIRPath | the item `<concept>_Rr_<slot>`, as in XLSForm. |
| (sweep) `null`, `length` | XLSForm `''`; FHIRPath `{}` and `.length()`. |
| (sweep) YAML `repeat: n` | stored as `repeat` (a re-ask), no longer as `instance` (locked decision 13); `weight_Rr_2` now exists for `GetRepeatedValue`. `test_repeat_disambiguates_same_code_instances` checks `repeat`. |
| (sweep) intervention page with `params` | its `{{p}}` placeholders render from the intervention `args` > defaults (`render_templates_in_place`); project `block_params` builds. |

## Checked, nothing to do

- fix/20261203-cht-hf-age-handlers: og's `XLSFormCHTHFStrategy` handlers already take
  `(ref_expressions, original_references)` and raise `NotImplementedError`.
- fix/20261113-cht-export-inputs-recursion: og's CHT export has no `export_inputs`.

## Not ported

- fix/20260828-answer-reference-on-non-answerable-node, fix/20260828-empty-group-pruning
  (inside a questionnaire), fix/20260902-fhirpath-suffix-precedence: og's FHIR
  questionnaire writer is much smaller than oo's; none showed up in the fixture sweep
  or on Global. A later pass should port them with their oo tests.
- fix/20261203-default-written-as-relevance: concerns oo `process_reference`; og has
  no equivalent default branch (defaults are written by the XLSForm row builder).
- P3 items of the inventory (dynamic display text, CQL initialExpression, populate
  wiring, boolean z-score typing, text format, output capabilities).
- ~~A calculate whose name equals its page id collapses onto the page node~~ — done
  (15 Q5, fbc33c4): the YAML loader reads every page's node scvs first; a page whose
  id is the scv of a node gets `_page` appended to its **code** (`W_PAGE_CODE`). Why a
  suffix rather than addressing pages by id: in og the scv is the one identity of
  everything in a graph (graph keys, `project.activities`, segments, intervention
  graphs, goto targets) and the code is also the export name. Addressing pages by id
  would add a second key space next to scv in all of those places and would still
  leave two survey rows with the same name (`content_version` for the page marker and
  for the calculate). With the suffix, scv stays the single identity and the export
  names differ; the authored id stays in `attributes["id"]`, which is what gotos
  already resolve, so links do not change. Pages without a clash keep their code
  (none of Global's pages clash).
