# Task 07 — XLSForm export on the og graph

| Field | Value |
|-------|-------|
| **Status** | done (ODK parity follow-ups in `11`) |
| **Depends on** | 01, 02, 03 |
| **Verified** | `test_xlsform_export.py`, `test_cht_export.py` |

## Goal

Make `XLSFormStrategy` emit a real workbook from an authored NetworkX graph (YAML or drawio), without `prev_nodes`.

## Locked

- Walk `in_edges` / `out_edges`; relevance from edge `condition` + node `applicability`.
- Do **not** AND the parent segment into every child relevance when that segment **is** the graph being exported.
- **One workbook per project** (like tricc_oo), not one file per segment/activity. Each container is a `begin group` / `end group` (ODK pages). File name from `project.code` or a `form_id` on the main start.
- Survey `name` / `${…}` use `get_export_name`: concept **code**, charset `[0-9A-Za-z_]` only (`|{}` and other punctuation → `_`).
- **Calculate rows go at the end of the survey sheet** (then `version()`), written onto the `.xlsx` in `export_as_xlsx`.
- Repeat / inheritance merge still out of scope.

## Work

- `UnlooopStrategy`: copy authored containers into `implementations`; unloop only when a cycle exists.
- Converter lookup by `display_type` and archetype aliases (`logic`→calculate, `display`→note, `segment`/`intervention`→start).
- Walk start is an `scv()` string; **stash/processed are per graph** (sharing them across pages looks up another graph’s scv).
- Isolated calculates (no in-edge from start) are injected into the walk like oo `activity.calculates` — not a post-pass “dangling” log.
- Export container order follows `project.order` / segments / activities, not a `set`.
- Pandas 3: `survey_row()` / object-dtype empty frames; create parent dirs before `ExcelWriter`.
- YAML tests: `basic_flow_with_calc`, `select_with_options`, yes/no relevance, one-file multi-container, names charset, calculates on the xlsx.

## Survey sheet layout (oo-like)

1. Optional CHT `inputs` wrapper (`finalize_survey`)
2. Per-container groups (questions/notes)
3. **Calculate** rows
4. Hidden `version()` (`version()`)

## Relevance

Same functions as tricc_oo (`get_node_expression` / `get_prev_node_expression` in `visitors/node_expression.py`), wired to NetworkX `in_edges` + edge `condition` instead of `prev_nodes`.

- **Yes** on rhombus/yesno/calculate: rhombus **expression** or `ISTRUE(source)` (a rhombus is not an XLSForm row).
- **No**: `not(…)` / `ISFALSE`.
- Unlabeled edges: `get_node_expression(pred, is_prev=True)` (same inherit as oo).
- Edge `condition` is AND-ed with the predecessor path (not the rhombus Yes-terms again).
- `$this` serializes to `.` (current node). Node/reference operands are `${name}`.
- `not_available` is a `select_one` with option `1`; as a previous node / Yes edge it is `SELECTED(node, 1)`.
- Calculates also get a relevance column.