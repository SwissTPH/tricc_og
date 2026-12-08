# Task 22 — End to end: oo fixtures and Global ALMANACH

| Field | Value |
|-------|-------|
| **Status** | done; re-run 2026-12-08 after task 23 on Global 7618cc6 (PlanDefinition order; XLSForm unchanged); re-run 2026-12-06 after task 04 (no regression); re-run 2026-12-05 on Global `7e60c2d`: all 5 interventions build for XLSForm/CHT and OpenSRP (Q2 fixed in Global; og fixes 4c5394b) |
| **Depends on** | 16–21 |
| **Inputs** | (re-run) Global ALMANACH `.desk-suites/global-almanach/global.tricc` (`feature/global-tricc` 7e60c2d, read only), 5 interventions; (first run) the 53 oo YAML fixtures + 2 og fixtures (`tricc_og/tests/data/yaml`), the 4 project folders (`tests/data/projects`), Global ALMANACH (`.tricc-agents/global-almanach-tricc-project/global.tricc`, read only; the path given in the task, `/mnt/data/Development/global-almanach/global.tricc`, does not exist) |
| **Outputs** | XLSFormCHTStrategy (pyxform + ODK Validate) and OpenSRPStrategy |

## Fixes found on Global ALMANACH

| Symptom | Cause | Fix |
|---------|-------|-----|
| build ran > 10 min (`danger-signs` 28 → 13 570 nodes) | generic flow names `r_`/`w_` collapsed onto one node per page → fake cycles → unrolled exponentially | task 19 (YAML id appended, growth guard) |
| CQL grammar errors on `continue-*_applicability` (`extraneous input 'yi_after_test'`) | `'{{after_test}}' = '…'`: a placeholder already inside quotes was quoted again | `render_placeholders` inserts the bare value between quotes |
| `${CHE_B23_DE101}` not found (109 `final.X` references) | YAML input had no diagnosis workflow: `proposed_diagnosis` never got its `pre_final`/`final` nodes | see *Diagnoses* below |
| `${B12S1_DE19}` not found | `save: CHE.B12S1.DE19` on two questions was ignored | see *Saves* below |
| OpenSRP: `FHIRPath operator 'coalesce' / 'isnull' / 'divided' / 'case'` | the questionnaire serializer had no such methods, and `BaseExportStrategy` stubs hid the shared serializer | fall back to `FhirpathSerializer`; it gains `multiplied`, `divided`, `modulo`, `round`, `abs`, `case` (empty-safe: an empty answer gives an empty result) |
| `token recognition error at: '−'` | `height-and-length-measurement`: a typographic minus (U+2212) | read as `-` in YAML expressions |
| `missing path for Rhombus` | a rhombus with several entries | task 19 (OR of the entries) |

### Diagnoses (oo `create_determine_diagnosis_activity`)

**Q4 answered (2026-12-05, 96cf074):** the generated segment is a **default**, as in oo
`execute_linked_process`: it is added only when the intervention proposes a
classification **and** no authored segment has the `determine-diagnosis` process; an
authored one is used as is (`test_authored_determine_diagnosis_segment_is_used`). Global
has no authored one, so its forms are unchanged.

- oo: each `proposed_diagnosis X` gets an accept/reject question `pre_final.X`, a
  calculate `final.X` = accepted OR added by hand (`tricc.manual.diag`), on a
  determine-diagnosis page; an authored `diagnosis X` node is an anchor whose
  reference is `"final.X" is true`.
- og: the same, as a **segment** in the `determine-diagnosis` process, placed by
  `COMMON_PROCESS` (after diagnostic testing, before medications)
  (`diagnosis_workflow.add_determine_diagnosis_segment`, used by YAML and drawio). Each
  question hangs off its own check, so a diagnosis not proposed hides only its own
  question. One proposed diagnosis per concept, most severe first.
- `final.CHE.B23.DE101` resolves to `CHE|final.B23.DE101` (the prefix wraps the code,
  `reference_to_scv`), exported `final_B23_DE101`; `pre_final_…` likewise.
- A YAML `diagnosis` node is a rhombus `anchor.X` gating on `final.X`.
- The drawio version (`create_diagnosis_workflow_activity`) called `ValueSet.construct`
  with the import commented out — any drawio project with a proposed diagnosis
  crashed. It now builds dict value sets like the YAML loader.

### Saves (oo `generate_save_calculate`)

oo makes one `autosave` calculate per saving node and chains them as versions. og
(reuse rule): **one calculate X per saved concept** over all its savers — `OR(ISTRUE(…))`
for yes/no and coded questions, `COALESCE(…)` for values — placed as an isolated
calculate (`strategies/transform/saves.py`). A concept already authored as a node is
not shadowed.

## Re-run on Global 7e60c2d (2026-12-05, after the answers to Q1–Q5)

Global changed since the first run: a fifth intervention `facility`, Q2 fixed in
`skin.activity.yaml`, and expressions now quote answer codes as **identifiers**.

| Symptom (first try on 7e60c2d, at e09b49f) | Cause | Fix |
|---|---|---|
| XLSForm validation failed on `child`, `yi`, `child_after_test`, `yi_after_test` (`${B7_B8_B9_DE03}`, `${obvious_no}`… do not exist; up to 130 unknown names per form) | `"CHE.B7.B8.B9.DE01" = "CHE.B7.B8.B9.DE03"` and `"OPT" in "Q"`: the option code is a CQL identifier, so og made it a reference; options are not graph nodes in og, so the export wrote `${…}` | `transform/option_codes.py` (4c5394b): as oo `process_reference` step 3, a name no node holds that is an option of a select in the same expression is the literal code (as the choice list holds it, `'B7.B8.B9.DE03'`) |
| `${B12S1_DE02}`, `${B7_DE06}`… (88 reads in 14 activity files) | `"CHE.B12S1.DE02" is true` (was `'CHE.B12S1.DE02' in "CHE.B10S1.DE05"`): an option concept read alone, no select in the expression | same step: read as its selection, `selected(${B10S1_DE05}, 'B12S1.DE02')` (`is false` → `not(…)`; an option offered by several selects → OR). oo has no rule for this form; see 15, Q6 |
| `*_after_test`: `${final_B23_DE94}`, `${B12S1_DE05}` unknown | the forms read the first form's accepted classifications (`final.X`) and compare encounter reads with option codes, but `requires` provided neither | `requires` (4c5394b): a required intervention provides `final.X` of its proposed diagnoses and its selects' option lists |

| plain XLSForm (ODK Validate), `child` / `yi` / `child_after_test`: `XPathMissingInstanceException` on `WFA` | og's `Zscore` read `instance('wfa')`, which no form provided, with bare operand names (relative to the instance item) and wrong LMS formulas (`/(s/l)`; `Izscore`). Present before this session too: the first run validated with pyxform only (CHT skips ODK Validate) | c8767fa: the WHO LMS tables of oo fix/20261203-dmn-builtin-zscore (`tricc_og/data/anthro`, a project table with the same id wins), written to the choices sheet and read as a secondary instance; `${…}` operands; correct formulas. oo inlines the table, which does not fit an XLSForm cell (wfa 72 k characters, limit 32 767) |
| ODK Validate, `child`: cycle `B14S2_DE05` ↔ `next_…_13` | Global replaced `save:` with explicit save calculates: the question `IN.B14S2.DE05` and the calculate `CHE.B14S2.DE05` both exported as `B14S2_DE05` (the export name drops the system) and merged into one row reading itself | 5287084: per code held in several systems, the system with the most nodes keeps the bare name, the others are prefixed (`IN_B14S2_DE05`, `W_EXPORT_NAME`) |
| ODK Validate, `child_after_test`: bad literal in `coamoxiclav_prereferral_diag` | `DiagnosisList` took `str()` of `COALESCE(final.X, enc_final.X)` (requires) as display text | ebd8bab: first reference's code, `xpath_literal` |

Q3 (0a00c30) also applies here: questions of the first form asked again in an
after-test form are pre-filled from the encounter (40 in `child_after_test`, 15 in
`yi_after_test`). Q5 (fbc33c4): no Global page shares its code with a node.

tricc_oo develop (`.desk-suites/oo-develop`, run read only from a scratch venv) does not
build Global 7e60c2d either: it stops with `Stashed node list was unchanged: loop likely`
on `che.referral` (versions 1–10 depending on each other). So it could not be used as the
reference for the `"OPT" is true` reading (15, Q7).

## Results

### Global ALMANACH

**Re-run 2026-12-08, Global 7618cc6 (`feature/global-tricc`), task 23:** all 10 jobs
**ok** (XLSForm with pyxform + ODK Validate, OpenSRP, for the 5 interventions), ~35 s.
The OpenSRP PlanDefinition actions now follow the XLSForm activity order (`child`:
evaluation, registration, follow-up-for-children, danger-signs…; before, a hash order that
changed per run). With `PYTHONHASHSEED=0`, compared with 657a900: XLSForm identical row for
row in all 5, OpenSRP Questionnaires identical. Without a fixed seed, the `enc_*` rows of
the two after-test forms change order between runs (a set in `requires`, see 23).

**Re-run 2026-12-06, Global 7e60c2d, og a08d80e (task 04):** all 15 jobs **ok** (XLSForm
with pyxform + ODK Validate, XLSForm/CHT, OpenSRP, for child, yi, child_after_test,
yi_after_test, facility), ~55 s. Compared with the same build at ab0f5e0:

- XLSForm and XLSForm/CHT: identical, row for row (same rows; relevance, calculation and
  constraint unchanged in all 10 forms). Global has no concept read across repeats.
- OpenSRP: 176 → 186 questionnaires, 641 → 655 items. The 10 new ones are loop copies of
  test activities (`appetite-test-Rr-204`, `malaria-test-Rr-205`, `urine-test-Rr-202`…), which
  shared a file name with their original and overwrote it; the XLSForm already had them as
  `_Rr_` groups. No existing item changed.
- Error log: the same lines (walk-cap "still waiting", 19).
- Seen, not changed (not 04): in `child`, 4 FHIRPath references name no item (`CHE_B13S2_DE02`,
  `CHE_B13S2_DE03`, `CHE_B24_DE05`, `amoxicillin`): the reference keeps the system in its
  `clean_name` base where the item name (`get_export_name`) drops it, or the item is a
  calculate the FHIR walk did not reach. Same at ab0f5e0.

**Re-run, Global 7e60c2d, og ebd8bab:**

| Intervention | XLSForm (pyxform + ODK Validate) | XLSForm/CHT (pyxform) | OpenSRP |
|---|---|---|---|
| child | **ok** | **ok** | **ok** |
| yi | **ok** | **ok** | **ok** |
| child_after_test | **ok** | **ok** | **ok** |
| yi_after_test | **ok** | **ok** | **ok** |
| facility (new) | **ok** | **ok** | **ok** |

The 15 jobs run in one process in about a minute (each intervention is loaded once per
output). Before the fixes, on
7e60c2d at e09b49f: OpenSRP 5/5 ok, XLSForm/CHT only `facility` ok. (Plain XLSForm, checked
afterwards at fbc33c4: child, yi, child_after_test failed ODK Validate; fixed by the last
three rows of the table above.) Errors left in the log: the walk-cap "still waiting" lines (readiness of nodes that wait on other pages,
unchanged, see 19 *Left*). Global warnings left (input data): 9 decision tables called by
no expression.

**First run, older Global copy (`.tricc-agents/…`), og 390ec4f:**

| Intervention | XLSForm/CHT | OpenSRP | Time |
|---|---|---|---|
| yi | **ok** (pyxform + ODK Validate) | **ok** | ~5 s (before 19: > 10 min, stopped) |
| child | fails on Global's `skin.activity.yaml`: `${s_symptoms_2m_p}` names no node (an authoring error: raw XLSForm text referencing a field Global does not define). With that one reference removed from the output, pyxform accepts the form | **ok** | ~5 s |

Global warnings left (input data, not og): `DrugDosage` tables `penicillin` and
`paracetamol_120` do not exist in `tables/`.

### Fixtures (XLSFormCHT + OpenSRP, 53 oo + 2 og fixtures + 5 project folders)

Each fixture is loaded alone, transformed and exported with both strategies
(`XLSFormCHTStrategy` validates with pyxform and ODK Validate).

| Commit | ok |
|--------|----|
| 13efcf7 (baseline, the fixtures og had then) | 36 / 40 |
| 015a19a (after 16–18, before 19) | 106 / 122 |
| 743229e (19 + Global fixes) | 108 / 124 |
| 8806393 (20) | 113 / 126 (+ project `calculate_functions`) |
| 390ec4f (21) | **121 / 126** |
| fbc33c4 (answers Q3–Q5, option codes) | **121 / 126** (the same 5) |
| ebd8bab (z-score, export names, diagnosis list) | **121 / 126** (the same 5) |
| a08d80e (task 04: per-repeat reads, FHIR skip, `repeat: -1`) | **121 / 126** (the same 5) |

The 5 left:

- `call_binding_steps`, `call_carry_over`, `call_free_standing` → OpenSRP: their tables
  are in the oo test project; loaded alone, `DMN('t_free')` names no table and stays a
  call. With the project (`test_calls.py`) they bind and expand, and project
  `calculate_functions` builds for both outputs.
- `inheritance_relevance_merge`, `inheritance_versioning_basic` → XLSForm: the oo
  fixtures read `age`, which no node defines (an unquoted `age >= 18`); pyxform rejects
  `${age}`. A fixture defect, also failing at baseline.

Project folders: `block_params`, `calculate_functions`, `decision_tables`,
`og_codes_only`, `requires` all build for XLSForm/CHT and OpenSRP.
