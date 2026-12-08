# Task 04 — Repeat and instance

| Field | Value |
|-------|-------|
| **Status** | done (2026-12-06): repeat (`13`), segment instance skip and inheritance (`19`), per-repeat reads, FHIR/OpenSRP skip, `repeat: -1` in YAML (this task); see *What is left* and *Open* |
| **Depends on** | 01, 02 |

## Instance vs repeat (locked)

They answer two different questions and are **not exclusive** — a node may carry both.

| | `instance` | `repeat` |
|---|---|---|
| Question | *where* does the collection happen? | *how many times* is it collected? |
| Intent | the **same** collection, which may land at different points of an intervention but must not happen twice | a deliberate **re-ask**, so the answer may differ |
| Value inheritance | **yes** — once collected, later instances reuse the value | **no** — each repeat collects afresh |
| Example | "get the fever measurement; depending on complaint or sign it may happen sooner or later in the intervention" | "check whether the fever status is still the same as at the previous repeat" |
| Who sets it | the unloop, automatically | the author |

A repeat deliberately does **not** check whether the previous repeat was shown: there
are paths where it does not apply.

`repeat=-1` means only *"do not inherit the previous value"*. The number carries no
meaning, so import allocates one from **100** upward; that start value exists purely so
an auto-allocated slot cannot collide with a hand-authored `repeat=1..n`.

Because they are different questions, both belong to identity:
`system|code|version::instance#repeat` (see `13`). Do **not** port the tricc_oo
`instance` mechanism — in og the unloop allocates instances, and the only requirement on
the export is that `get_export_name` gives a different answer for each.

## Policy (locked)

Implemented through segment instances (`19`) and the follow-up of 2026-12-06 (below).

1. A **new** repeating integer for a concept creates **another instance from the beginning** (new graph node, `instance` distinguishes `scv`).
2. Another capture of the **same concept with the same integer reuses** that instance (same `scv`, no second node).
3. This is **not** the same as activity `instance` (goto / unloop of a whole activity). Capture `repeat` and activity `instance` must not be silently mixed later.

## What YAML already does (from task 02)

- Stores `repeat` on `node.attributes['repeat']`.
- If `repeat` is set on a capture node, sets `node.instance = repeat` so two `weight` nodes (`repeat: 1` and `repeat: 2`) do not collide in NetworkX. **Superseded by `13`**: `repeat` is now its own field and its own scv segment, so it no longer has to borrow the instance slot.
- Same `(system, code, repeat)` inside one container reuses the existing node and only aliases the YAML id.
- (2026-12-06) `repeat: -1` takes a number from drawio's counter (from 100), once per YAML
  node, and is marked `repeat_local` (a08d80e). Before, every `-1` node of a page shared one
  cache entry: two captures were folded into one node with a self-loop, exported `x_Rr_-1`.

## What is left

- [x] Skip asking when that instance already has a value (export / transform).
  Transform: `19` (`attributes["skip_if_captured"]`, 9822539). XLSForm and CHT write
  `and ${x} = ''` on the row only (CHT checked by test, 46dbe40). FHIR/OpenSRP wrote that
  XPath text into the FHIRPath `enableWhenExpression`; the strategy now writes the skip in
  its own language (`skip_if_captured_expression`):
  `%resource.repeat(item).where(linkId='x').answer.empty()` (46dbe40). In the same commit:
  FHIRPath references kept only the base of an scv (`x::2` → `'x'`), so the inherited
  `COALESCE(x::2, x)` read one item twice (now `fhir_link_id` keeps `_Ii_`/`_Rr_`), and a
  segment instance or repeat of an activity overwrote the first one's questionnaire (named
  by code alone; now `measure-Ii-2`). See *Open* for skips across questionnaires.
- [x] No inheritance across positive repeats (`repeat=1` value must not merge into
  `repeat=2`) (53fd218). Instances were already per (system, code, version, repeat), but
  `_inherited_reads` grouped by (system, code) and took `matches[0]`, so a read with no
  repeat could become `COALESCE` of the repeat-2 instances. A read now takes the key of its
  own repeat: an scv suffix (`#n`) names one; none means the base collection. Repeat 1 and
  no repeat are one key (both export with no suffix: "an omitted repeat means 1"). A skip
  lists only earlier instances of the same repeat (already the case, now tested).
  `GetRepeatedValue` keeps its concept as a plain reference (a `COALESCE` there broke both
  serializers). Tests: `test_repeat_one_never_feeds_repeat_two`,
  `test_reads_and_skips_stay_inside_their_repeat` (`test_segment_instances.py`).
- [x] Activity-level `repeat` overrides node-level `repeat`, exempting `populate`/`input` and instance-carrying descendants (`13`).
- [x] `repeat=-1` local-only slot — og allocates from 100 at import (`13`; YAML too since
  a08d80e). Such a slot is `repeat_local` in both loaders: never instanced, skipped or
  inherited across segments ("do not inherit the previous value"; oo
  `goto_snippet_repeat_minus_one`).
- [x] `GetRepeatedValue("weight", 2)` operation — `21` (390ec4f: XLSForm
  `tricc_operation_get_repeated_value`, FHIRPath `op_get_repeated_value`); the OpenSRP
  package checked end to end (8037947, `test_get_repeated_value_through_opensrp`). No CQL
  is exported by og (no Library), so there is no CQL form to check.
- [x] Policy 1–2 checked on YAML load (a08d80e, `test_same_repeat_reuses_the_node_and_a_new_one_is_another`):
  same (concept, repeat) on one page → one node with several entries; on another page of
  the segment → the same scv, one survey field; in a later segment → instance k, skipped
  once captured (`19`); a new integer → another node.

## Open

- **Skip and inherited reads across FHIR questionnaires.** og's FHIR/OpenSRP writes one
  Questionnaire per container, and every reference is `%resource.repeat(item)…`, i.e. the
  same questionnaire. A skip or a `COALESCE` that names an item of an earlier segment (another
  questionnaire) therefore reads nothing: the later item is always shown and the read falls
  back to the local instance. This is true of every cross-page reference in og's FHIR export,
  not only of instances. **Recommendation:** a separate FHIR task: read earlier segments
  through the encounter (SDC launch context / `initialExpression`, as done for `requires`, 15
  Q3), which is also what oo feature/20261117-activity-procedure-dedup does for OpenSRP.
- `GetRepeatedValue` reads the base instance of the repeat it names; it does not inherit
  across segment instances of that repeat (`x::2#2`). Nothing in the fixtures or in Global
  needs it.

(Precondition met: YAML load tests green, walk/unloop restored.)
