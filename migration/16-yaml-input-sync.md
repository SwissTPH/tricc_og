# Task 16 — YAML input: oo develop features

| Field | Value |
|-------|-------|
| **Status** | done (groups are recorded but not yet exported as their own XLSForm groups) |
| **Depends on** | 02, 13 |
| **oo specs** | fix/20261203-yaml-flow-node-types, fix/20261203-yaml-called-activity-not-main, fix/20261012-yaml-edge-labels, feature/20261009-yaml-page-groups, feature/20261120-questionnaire-pages, feature/20260902-not-available-title-options, feature/20261008-start-node-is-the-activity, feature/20261111-block-params-and-start-node (phases 1–5) |
| **Verified** | `test_yaml_input_sync.py` (8), all 53 oo fixtures + 1 og fixture load; full suite 222 passed, 10 skipped |

## What changed

| Area | Change |
|------|--------|
| Schema (`strategies/input/yaml.py`) | `YamlNode`: `concept`, `args`, `static`, `page`, `asGroup`, `group`, `source`, `unit*`, `severity`, `remote_reference`, `trigger`, `priority`, `intervention`/`condition` (create_task), `required` may be an expression, text fields may be `{lang: text}`. `YamlOption`: `concept`, `is_none`. `YamlEdge.id`. `YamlGroup`, `YamlParam`. `YamlActivity`: `name`, `intent`, `groups`, `params`, `outputs`, `requires`, `extension`, `formId`; `title` optional; `process` defaults to **none**. Unknown keys (`ui`, `formatVersion`) are ignored. |
| Node types | `block` / `snippet` → `goto` flagged `block` with `args`; `block_start` / `snippet_start` → an activity flagged `block`; `create_task` / `continue_with` → `bridge` with `W_CREATE_TASK`; unknown type → `E_YAML_NODE_TYPE` (logged, node skipped). |
| link_out | a `link_out` names a `link_in`; in og that jump **is an edge** (`_link_out_edges`). oo walked it by reference; if the edge closes a loop the unloop handles it. |
| Called activity | only a declared `process` makes a start page; a called `activity_start` has `trigger = None`. The container kind still comes from the root type, as before. |
| Title | the activity `title` (else `name`, else `id`) titles the container; the root node needs no name. |
| not_available | options on a `not_available` are attached like a select (title + several reasons). |
| Groups | `groups` are stored on `container.attributes["groups"]`, node membership on `node.attributes["group"]`; unknown parents / cycles warn. |
| Goto at load | **YAML no longer resolves a goto at load** (it relabelled the goto onto the target, which `05`/`13` had already marked as wrong for drawio). It records `attributes["activity"]`, like drawio; `UnlooopStrategy.resolve_activity_links` resolves it. `test_goto_link_resolved_to_target_container` became `test_goto_link_recorded_at_load_resolved_by_transform`. |
| `attributes` type | `AttributesMixin.attributes` is `Dict[str, Any]` (was `str | TriccBaseModel`), so flags, lists and dicts survive validation. |

## Blocks (oo 20261111) mapped onto node reuse

oo clones a block page for **every call** (one clone per page × instance × bound values)
and inlines it with entry/exit bridges. og does not:

- **One copy per distinct set of bound arguments** (`instantiate_block`). Two calls with
  the same arguments are the same content, so they resolve to **one container with two
  entries**, exactly like a shared activity; its context is the OR of the entries.
- Binding: call argument > parameter default; unknown argument `E_CALL_ARG_UNKNOWN`,
  missing required `E_PARAM_REQUIRED`, value outside `options` `E_PARAM_OPTION` (logged).
- `{{param}}` placeholders: kept raw at load (`attributes["template"]`), rendered in the
  transform — raw in text, quoted in expressions unless `{{p|raw}}` — then parsed.
- `outputs` as a list keeps those names; every other field of the copy gets a `_b<n>`
  suffix so copies cannot collide. `outputs` left out: every field is an output, so the
  same name in two copies is two **versions** of one concept (task 19).
- The block page itself is a template: it is never added to `implementations`.
- Two consecutive calls that resolve to the same reused container leave a self-loop;
  it is dropped (one collection), not unrolled.

Not ported: oo phases 6–9 (static decisions, dead concepts, extension points),
expression arguments as caller calculates, abstract concepts.

## asGroup / page (oo 20261120)

- Resolution per goto: goto value > start value > `True` (`resolve_as_group`).
  A shared container called with both values logs `E_AS_GROUP_CONFLICT` and stays a group.
- XLSForm (`start_group`): `asGroup: false` keeps the group — it carries the activity
  relevance — but without label or `field-list`; `page: false` drops `field-list`.
- FHIR flat sections (`_Ss_<n>`, SDC `itemControl=page`) are **not** ported.

## Edge labels (oo fix 20261012)

og YAML already routes an edge `value` through drawio `process_edge` (Yes/No/factor/
condition). Two gaps, found on Global ALMANACH ("Select Yes No … have unsuported edge"):

- **`follow` was not a label**: the list had only the misspelling `folow`. Both are
  accepted now (Global uses `follow` 52 times).
- **`Answer('code')`** → `selected(source, code)`; the authored code may be qualified
  (`CHE.B3.DE08`) while the option stores the bare code, so the option is looked up in
  the source's value set by both forms. On a yes/no question `Answer("yes")` / `("no")`
  is the Yes / No path (`ISTRUE` / `ISFALSE`). Shared with drawio, which gets it too.
  oo rewrites `Answer` into a condition rhombus; og does not need the extra node, the
  condition lives on the edge.

## Fixtures

- The 33 oo fixtures og did not have were copied; the 19 shared ones were **re-synced to
  the oo version** (quoted CQL identifiers `"age" >= 18`, edge `id`, `form_id`). All
  existing og tests pass on the oo versions.
- `og_block_args_reuse.yaml` (og only): three calls of one block, two with the same args.

## Left

- Export YAML `groups` as their own XLSForm groups (only recorded today).
- The activity applicability exported as `1` instead of the OR of its entries is
  pre-existing; it is task 19's job.
