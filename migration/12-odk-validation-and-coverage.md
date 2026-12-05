# Task 12 — ODK output validity and node coverage

| Field | Value |
|-------|-------|
| **Status** | done (coverage gap in `05` still open) |
| **Depends on** | 07, 11 |
| **Verified** | `test_xlsform_export.py` (148 passed), ETAT ODK → pyxform 4.3.0 valid, 0 warnings |

## Why

`XLSFormStrategy.validate()` was a stub returning `True`, so `etat.xlsx` shipped
invalid. Running pyxform on the committed
`tricc_og/tests/output/etat_odk/etat.xlsx` failed on the first row it reached:

```
[row : 5] Missing calculation.
```

Behind it: 97 of 111 calculate rows with an empty calculation,
108 duplicate rows, 25 rows with no `type`, 35 bare `select_one`,
149 `${…}` references to 32 names
the form never defined, and labels whose `${…}` was split by authoring markup.

## Locked

- **A calculate always has a calculation.** A node with no expression of its own
  is a *reached marker*: `calculation = 1`, path in `relevance`. That is the shape
  `convert_bridge` already used; `add_reached_marker` is now the one place it lives
  (bridge, rhombus, activity, and expression-less calculates).
- `convert_calculate` **must not drop** an expression-less node. Dropping it is what
  left `${stored_*}` / `${id_*}` dangling.
- **A rhombus is still not an XLSForm row** (`07`). It is written as an optional
  marker and `_prune_unreferenced_markers` removes it again unless some expression
  references it by name.
- **A container group is `<export_name>_grp`.** The container also owns a calculate
  under its plain name, and two survey rows may not share a name.
- **Group relevance** = the container `expression`, else `${container}>=1`. Dropped
  by `_prune_unresolved_group_relevance` when nothing defines that name (root
  containers), rather than shipping a broken reference.
- **One row per name.** Occurrences of a node across containers describe the same
  data point on different paths, so they merge into the first row with the
  relevances OR-ed (any unconditional occurrence wins and clears relevance).
- **`validate()` runs pyxform *and* ODK Validate** and `execute()` raises on failure.
  An invalid workbook is not an output. pyxform alone is not enough: it checks the
  workbook, not the relevant/calculation dependency graph, so a form with circular
  logic converts cleanly and is then refused by JavaRosa on the device (see `14`).
  `odk_validate = False` on a strategy whose target runtime is not ODK.
- Pandas 3: never write cells with `.at[...] = ...` on a frame built from
  `survey_row`; the block is read-only. Use `_set_column`.

## Work

`tricc_og/builders/tricc_to_xls_form.py`

- `TRICC_REACHED_CALCULATION = "1"`, `add_reached_marker()`.
- `convert_calculate` falls back to the marker instead of returning.
- `convert_bridge` / `convert_rhombus` / `convert_activity` go through the helper.
- `convert_basic`: unmapped display type falls back to `note` / `calculate` with a
  warning ("Question with no type" is fatal); dropped a dead
  `get_archetype(node).scv()` that crashed on nodes without an archetype.
- `ODK_TRICC_TYPE_MAP`: `hint-message` → `note` (the code is `hint-message`, the
  map only had `hint`, so 25 rows came out typeless).
- `convert_input`: a yes/no select with no `value_set` gets the shared `yes_no`
  list; a select that still has no list is exported as `text` with a warning.
- `start_group` / `end_group` / `group_export_name` / `get_group_relevance`.

`tricc_og/strategies/export/xls_form.py`

- `_merge_duplicate_rows`, `_repair_label_references`, `_prune_unreferenced_markers`,
  `_prune_unresolved_group_relevance`, `_set_column`, `_cell`, `_survey_names`.
- `validate()` on pyxform; `report_coverage()`.

`tricc_og/visitors/node_expression.py`

- Rhombus `prev_exp.copy(keep_node=True)` guarded by `isinstance(TriccOperation)`;
  it hit `BaseModel.copy()` as soon as a rhombus was actually converted.

## Coverage report

`report_coverage()` writes `<form>_coverage.csv` next to the workbook and logs the
summary. Rows are `kind` / `status` / `code` / `export_name` / `detail`:

| kind | statuses |
|------|----------|
| `concept` (code system) | `survey`, `choices`, `attached`, `structural`, `MISSING` |
| `node` (container graphs) | `survey`, `structural`, `extra`, `UNREACHED`, `MISSING` |
| `duplicate_name` | `DUPLICATE` |
| `dangling_reference` | `UNDEFINED` |

**Only a display node can be a gap.** `produces_survey_row` decides what the form was
ever going to contain: a **display calculate** (calculate / count / add / output / logic
/ bridge, and an activity's applicability calculate) or a **display node** (note,
message, question). Everything else — rhombus, goto, start, end, link, edge, page,
option — is structure that gets folded into its neighbours' expressions and is
`structural`, never `MISSING`. Counting those as gaps buried the real ones.

- `extra` — a structural node that *did* get a row, because something referenced it by
  name instead of inlining it. Worth seeing rather than passing silently.
- `attached` — a hint / help / image concept, which reaches the form as a column on the
  question it annotates rather than as a row.
- A concept is matched through the instance/repeat suffixes too, so a node
  instantiated as `ringer_lactate_rate_Rr_100` still answers for its concept.

`UNREACHED` is the honest one: the walk converts a node only once every
predecessor is processed, so a cycle starves everything behind it.

## ETAT status

| | before | after |
|--|--------|-------|
| pyxform | fails on row 5 | **valid, 0 warnings** |
| empty calculations | 97 | 0 |
| duplicate rows | 108 (50 names) | 0 |
| rows with no type | 25 | 0 |
| bare `select_one` | 35 | 0 |
| dangling `${…}` | 149 (32 names) | 0 |
| graph nodes on the form | 254 / 466 | 408 / 466 |

## Still open

- **44 nodes in 3 containers are `UNREACHED`** — `etat|Circulation` (26),
  `etat|Treatment_convulsions_age_2_weeks_2_dose` (12), `etat|Airway` (6).
  Each container still contains cycles after `UnlooopStrategy`, e.g.
  `etat|Additional_bolus_septic_shock_non_SAM → etat|c.014 → etat|Additional_bolus_septic_shock_non_SAM`.
  This is task `05` (full unloop), not an export bug: no walk order exists.
  27 of the 107 `MISSING` concepts are these nodes.
- The remaining 80 `MISSING` concepts are help/hint text and option codes, which
  are columns (`hint`, `help`, `media::image`) or choices rows, not survey rows.
- `required` and `constraint` are never populated for ETAT.
- Merging duplicates keeps the **first** position; a question shared by several
  activities is therefore asked at the earliest point that needs it.
