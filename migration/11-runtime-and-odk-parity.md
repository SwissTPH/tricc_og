# Task 11 — Runtime, drawio edges, ODK file parity

| Field | Value |
|-------|-------|
| **Status** | done |
| **Depends on** | 05, 07, 10 |
| **Verified** | `test_xlsform_export.py`, `test_cht_export.py`, `test_yaml_strategy.py`; ETAT ODK launch |

## Runtime

- **Python** `>=3.11` (pandas 3). **pandas** `>=3.0.5` (3.0.4 was yanked).
- Google Drive listing/download: `google-api-python-client`, `google-auth`, `google-auth-httplib2`, `requests`.
- Service account JSON: `auth/google.json` and/or `tricc_og/auth/google.json` (gitignored). Copied from `tricc_oo/auth/google.json`.
- `GOOGLE_AUTH_AVAILABLE` is false if the client libraries are missing — that is **not** a missing JSON. `get_drive_service()` logs the import error vs missing file separately.
- `ExcelWriter` creates the parent directory (`exist_ok=True`). Form ids are sanitized so `|` / `/` do not become extra folders.

## Drawio edges

- **Yes** / **continue** / empty on a boolean source (rhombus, select_yesno, calculate): edge `condition` is the rhombus **expression** or `ISTRUE(source)`.
- **No** / **non**: `not(expression)` / `ISFALSE`. This is a normal label, not `not management found`.
- A rhombus is **not** an XLSForm row; relevance on the Yes/No successors is the expression, not `${rhombus_id}`.
- Stash/processed sets are **per graph**. Sharing them across segments looks up another page’s `scv` in `G`.

## Option media / hint / help

Options are not graph nodes. `get_graph_or_option(graph, scv)` uses the graph node if present, else the select `value_set` concept (and drawio `replacement_map`).

Image, `hint-message`, and `help-message` edges attach to that target (`set_attach_attr`). Option images land on the concept as `image` / `data:image`; choices sheet has `media::image`.

## One XLSForm file (like oo)

- Walk every segment/activity into **one** survey/choices workbook.
- Each container is a `begin group` / `end group`.
- File name: `project.code` (e.g. `-c etat` → `etat.xlsx`) or `form_id` on the main start.
- Container order: `project.order` / segments / activities — not `set(implementations)`.

## Names and relevance

- `get_export_name`: concept **code**, then `_Ii_<n>` if `instance > 1`. Charset `[0-9A-Za-z_]` only (`clean_str` strips `|{}` and everything else).
- `${…}` in calculations uses the same helper.
- Relevance: oo `get_node_expression` / `get_prev_node_expression` with `in_edges` + edge `condition` (`visitors/node_expression.py`). `$this` → `.`; references → `${name}`; `not_available` is `select_one` + `SELECTED(node, 1)`. Plus node `applicability`. Calculates get a relevance column too.
- YAML parses node CQL **before** `process_edge` so Yes/No can snapshot the rhombus operation (same as drawio, which parses `CALCULATION_ATTR` in `get_nodes`). CQL `true`/`false` are `TriccStatic` booleans; `$this` stays `$this` until export (`.` in XLSForm).
- Operation → XLS / CQL / FHIRPath unit tests: `tricc_oo/tests/test_operation_expression.py` is the contract; og `tricc_og/tests/test_operation_expression.py` must match. CQL/FHIRPath via `FHIRStrategy.convert_expression_to_cql` / `convert_expression_to_fhirpath`.

## Calculates on the `.xlsx`

- Convert writes calculate rows to `df_calculate`, not mixed into the question walk.
- `export_as_xlsx` concatenates them onto the **survey sheet** of the file (before `version()` if that row already exists).
- Hidden `version()` (`version()`) is written for base XLSForm as well as CHT.

## Isolated calculates on the walk

Same as oo `manage_dangling_calculate` + stash `activity.calculates` with no `prev_nodes`.

og: `walktrhough_tricc_processed_stached` injects `iter_isolated_calculates` (calculate/rhombus/count/add with **no in-edges**) into `stashed_nodes` before the loop. Successors of those nodes are walked normally (`paracetamol_oral` → `paracetamol_oral_vol`).

The XLSForm leftover pass should not log “Found N dangling nodes” for ETAT when this works.

## Still later

- Repeat instance policy (`04`)
- Full unloop / goto snippet inject / inheritance (`05`)
- CHT pause/task split, pyxform zip + media files on disk
- Option image **files** next to the xlsx (column is stored; payload is in the codesystem)
