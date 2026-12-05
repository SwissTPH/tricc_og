# Task 22 — End to end: oo fixtures and Global ALMANACH

| Field | Value |
|-------|-------|
| **Status** | done (Global child XLSForm blocked by a Global authoring error, open question Q2 in 15) |
| **Depends on** | 16–21 |
| **Inputs** | the 53 oo YAML fixtures + 2 og fixtures (`tricc_og/tests/data/yaml`), the 4 project folders (`tests/data/projects`), Global ALMANACH (`.tricc-agents/global-almanach-tricc-project/global.tricc`, read only; the path given in the task, `/mnt/data/Development/global-almanach/global.tricc`, does not exist) |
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

## Results

### Global ALMANACH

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
