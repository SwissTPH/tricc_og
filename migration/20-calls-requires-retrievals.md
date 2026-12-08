# Task 20 — Calculate functions, requires, retrievals

| Field | Value |
|-------|-------|
| **Status** | done (dictionary/library functions, binding steps, retrievals as read nodes, requires); Q3 done 2026-12-05 (re-asked question inherits the encounter value, 0a00c30); left: see below |
| **Depends on** | 17, 18, 19 |
| **oo specs** | feature/20261125-calculate-functions (phases 1–2), feature/20261109-project-retrievals, feature/20261125-requires-and-implied-retrievals (§1–3), feature/20261201-logic-library-retrievals (dictionary part only) |
| **Verified** | `test_calls.py` (16, ported from oo `test_calculate_functions.py` / `test_requires.py` with the oo fixtures and the oo `calculate_functions` project); full suite 293 passed, 10 skipped; projects `calculate_functions` and `requires` build for XLSForm/CHT and OpenSRP |

## Mapping: oo walk binding → og transform binding

oo binds a call when the prev/next walk instantiates the node holding it, with
`processed_nodes` telling what was collected "before". og binds in the transform
(`strategies/transform/calls.py`, replaces the plain `expand_project_tables` step),
walking the containers in **export order** and each container in **topological order**;
a free-standing calculate (no edge in) is placed just before the first node that reads it
(expression or `${x}` in a text), else at the end. That order is the "earlier" of the
spec.

| oo step (§2.3) | og |
|---|---|
| passed value | used as is; recorded for carry-over |
| passed `null` | no value, nothing looked up (`''` in XLSForm, `{}` in FHIRPath) |
| 1. fallback concept, `get_last_version` | a reference to the concept **if a node collects it earlier** in that order. It reads the one node of the concept in the segment (versions merged, task 19) |
| 2. earlier call of the same function (DMN: same table + output) | the argument **as written** is carried over and re-read here, so a concept collected again in between gives its merged node |
| 3. retrieval listed on the parameter | a hidden read node (below) |
| 4. none | null |

Each binding goes to `project.attributes["data_needs"]` (calculate, function, parameter,
step `passed`/`null`/`form`/`earlier_call`/`retrieval`/`none`, source), the oo data needs
report. A free-standing calculate that holds a call, is read by nobody, has no `save` and
is not a terminology concept is dropped (§2.5).

DMN inputs get the same steps through a `binder` hook in `decision_table.bind_call`
(without it, a left-out input still reads its column concept, as in task 18).

## Functions

- **Library** (tricc.yaml `libraries`): `define function F(p Type, …) returns T: body`,
  with `@param.p: fallback=<concept> retrievals=#a,#b` in the comment above
  (`parse_library`).
- **Dictionary**: a terminology concept with `function-parameter` extensions (`name`,
  `type`, `fallback` Coding, `retrieval`) and an optional `function-body` expression
  (`dictionary_functions`).
- **Link**: a library function and a dictionary concept with the same code are one
  function (`link_functions`): parameters and fallbacks from either, the body from the one
  that has it. `E_FUNCTION_TWICE` for two bodies, `E_FUNCTION_SIGNATURE_MISMATCH` for
  parameter lists or fallbacks that differ.
- **Call**: expanded inline as `( body[p := bound value] )`. Calls inside the bound
  arguments are expanded first.

## Retrievals

`"#code"` (legacy) and `Retrieve('code')` read a dictionary entry; `Retrieve('concept',
window[, field])` is an implied read (`'encounter'` → context encounter, `null` → any
time). A quoted `"#x@P3M"` is refused with `E_RETRIEVAL_QUOTED_IMPLIED`, and a
non-literal argument with `E_RETRIEVAL_STATIC`. Each distinct read is **one hidden read
node per container** (archetype `populate`, display `input`, `attributes["retrieval"]`),
hung off the container start. It is reused, never copied per use, and named
`r_<code>`, or `r_<concept>_<window|any>[_<field>]` for implied reads. The reference
is rewritten to it. Exports write it as any populate input (CHT input, FHIR hidden
item).

## requires (oo §1–2)

oo makes each required concept an encounter read processed first, so it is the
**first version**; a node of the intervention with the same name is a later version.
og already models "an earlier value" as inheritance, so
(`strategies/transform/requires.py`):

- each required concept the intervention **reads** gets one encounter read
  `enc_<code>` (populate, `context: encounter`) in the first segment;
- a reference to a concept the intervention never collects reads `enc_<code>`;
- a reference to one it collects again reads `COALESCE(<code>, enc_<code>)`, which is
  the encounter value until the new one is given (oo's first/later version).
- **the question asked again inherits the value** (15 Q3, 0a00c30): an input of the
  intervention that collects a required concept again, and is not a repeat, is a
  later version of the encounter read, as in oo (`get_version_inheritance`: an input
  later version gets `GET_INHERITED_VALUE(prev versions)` as its expression). og sets
  `attributes["inherit"] = [enc_<code>]` on it; exports write it as oo does:
  XLSForm `calculation = coalesce(${enc_x})`, CHT `coalesce(., ${enc_x})` (the
  answer given is kept), FHIR / OpenSRP an SDC `initialExpression`. A repeat (node or
  page `repeat`) keeps the previous behaviour: no pre-fill, `COALESCE` in expressions.
  On Global: 40 questions pre-filled in `child_after_test`, 15 in `yi_after_test`
  (the outcome and test questions of the first form).
- a required intervention also provides `final.X` for each of its proposed diagnoses
  (its determine-diagnosis segment persists them) and the option lists of its selects
  (`required_options`), so an `*_after_test` form resolves `"final.X" is true` and
  `"Q" = "OPT"` on an encounter read (4c5394b).

Sources: intervention `requires: [ids]` (the concepts of the inputs and calculates of
the required interventions' YAML activities, plus `final.X` of their proposed diagnoses,
computed by the runner; an unknown id is
`E_REQUIRES_UNKNOWN`) and activity `requires: [concept]` (must be a terminology
concept, else `E_REQUIRES_UNKNOWN`).

## Left

- `@retrieve: false` constant folding of pure functions, and CQL Helper functions for
  FHIR (oo writes calls to functions that may read records as CQL). og always inlines.
- Logic-library retrievals (`define "#code"` in a library, 20261201) and the retrieval
  catalogue fields beyond the node itself (`LatestDate`, medication fields, #75/#76).
  The read node records window and field; exports do not use them yet.
- The CHT contact-summary keys for implied retrievals.
- The standalone `call_*` fixtures still fail OpenSRP in the fixture sweep (task 22):
  their tables live in the oo test project, so loaded alone their `DMN()` calls stay
  unknown. With the project (as in `test_calls.py`) they bind and expand.
