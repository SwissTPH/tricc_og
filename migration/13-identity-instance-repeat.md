# Task 13 — Instance and repeat as identity

| Field | Value |
|-------|-------|
| **Status** | done |
| **Depends on** | 04, 07, 11, 12 |
| **Verified** | `test_xlsform_export.py` (166 passed), ETAT ODK valid, 0 duplicate names, 87 groups |

## Why

Task `12` merged duplicate survey rows by OR-ing their relevance. That is right only
when the occurrences really are one collection. They often are not: the same concept is
authored several times **with different relevance and sometimes a different
calculation**, which is a `repeat` (see `04` for the instance/repeat distinction).

The authoring already said so — the ETAT drawio carries `repeat` on 85 elements and
`instance` on 73, mostly on `goto` — and every one of them was thrown away before it
reached a node. Four separate defects, each hiding the next:

1. **`to_scv_str` precedence** (`models/base.py`). The ternary swallowed the
   concatenation:

   ```python
   return (
       f"{system}|{code}" if system != "default" else str(code)
       + (f"|{version}" if version else "")
       + (f"::{instance}" if instance and with_instance else "")
   )
   ```

   parses as `A if cond else (B + C + D)`. Any node whose system is not `default` — every
   ETAT node — lost **version and instance**, so two instances shared one graph key. The
   parsers (`get_instance_from_scv`, `get_version_from_scv`) always expected
   `system|code|version::instance`; only the writer was wrong.

2. **`set_attribute` dropped almost everything** (`drawio_to_tricc.py`). `value` was
   assigned only for `link` / `parent` / `id` / `source` / `target`, and was never reset
   between iterations, so every other attribute (`instance`, `repeat`, `expression`,
   `applicability`, `priority`) was read from the XML and discarded — or leaked the
   previous attribute's value.

3. **The attribute list was shadowed.** `attributes` held the TYPE_MAP list and was then
   overwritten with the result dict, so from the second element of each type onward
   `set_attribute` iterated the previous element's keys.

4. **References never matched nodes.** A CQL reference keeps the authored dotted form
   (`etat.r.011`) while graph keys are scv (`etat|r.011`), so
   `p.startswith(r.value)` in `is_ready_to_process` could never be true: 92 nodes were
   blocked for good.

## Locked

- **Identity is `system|code|version::instance#repeat`.** `instance` and `repeat` are
  separate fields on `TriccRefMixin` because they are separate questions (`04`).
- **`get_export_name` suffixes both**: `_Ii_<instance>` then `_Rr_<repeat>`. Instance 1
  and repeat 0 add nothing, so existing names are unchanged.
- **Instance and repeat are identity, not type attributes.** They are applied to every
  element in `get_nodes`, not through the per-type TYPE_MAP attribute list, and
  `get_elm_scv` builds edge endpoints the same way — node creation and edge resolution
  must agree or an edge cannot find its node.
- **A container keeps its authored scv.** The activity *is* its start, so an
  `instance`/`repeat` on `activity_start` would rename the page.
- **`repeat=-1` is auto-numbered from 100**, memoised per drawio element id so resolving
  the same element twice gives one answer.
- **Dotted vs scv**: only a *reference* splits its first dotted segment off as the
  system (`get_reference_export_name`). A bare concept code such as `r.006` keeps all its
  dots — otherwise it would export as `006`.
- **A bare `${name}` resolves to the instance/repeat it means**: same suffix as the
  referencing row if it has one, else the latest, as `get_latest_matching_str` does.
- **Unreached nodes are still exported**, out of order, rather than dropped. No walk order
  exists for them (a cycle the transform left behind), but the nodes and every reference
  to them belong on the form. The coverage report lists them.

## Work

| File | Change |
|------|--------|
| `models/base.py` | `to_scv_str` precedence; `repeat` field; `SCV_INSTANCE_MARKER` / `SCV_REPEAT_MARKER`; `instance`/`repeat` are `Union[int, None]` |
| `visitors/tricc_project.py` | `scv_to_reference`, `reference_to_scv`, `get_repeat_from_scv`, `_strip_scv_suffix`; readiness compares in the dotted form; guard for a non-operation `expression` |
| `builders/drawio_to_tricc.py` | `set_attribute` value fix; attribute-list shadowing; `get_elm_scv_numbers` / `get_elm_scv`; `-1` auto numbering; module-level `transform_cql_to_operation` import; a CQL parse failure clears the attribute instead of leaving a `str` |
| `builders/drawio_type_map.py` | identity fields removed from `goto` / `activity_start` attribute lists |
| `builders/tricc_to_xls_form.py` | `REPEAT_SEPARATOR`, `_suffix_export_name`, `get_reference_export_name`; `calculate_sheet`; `convert(force=...)` |
| `models/operation.py` | `unique_operands` — `clean_and_list` raised on list operands (CASE / IFS branches) |
| `strategies/export/xls_form.py` | `_resolve_reference_suffixes`; unreached nodes exported; all calculates to the root |

## All calculates at the root

A calculate nested in a group is only evaluated while that group is relevant, so an
activity's applicability would never be computed from outside its own group.
`calculate_sheet` sends every calculate — including the bridge / rhombus / activity
markers, which used to be written straight into the group — to `df_calculate`, which
`_with_calculates_on_survey` appends after the last `end group`.

## ETAT

| | after `12` | after `13` |
|--|--------|--------|
| survey rows | 495 | 523 |
| duplicate names | 0 (by OR-merge) | 0 |
| rows carrying a real `_Rr_` | 0 | 47 |
| graph nodes on the form | 408 / 466 | 436 / 486 |
| nodes never reached and dropped | 44 | 0 |
| calculates nested in a group | 211 | 0 |
| dangling `${…}` | 0 | 0 |
| pyxform | valid | valid, 0 warnings |

## Implementation graph (goto resolution)

`UnlooopStrategy` now builds an implementation graph before unlooping, instead of
adding the authored container to `implementations` unchanged.

- **The import no longer resolves a goto.** `DrawioStrategy.process_activities` only
  records the target on `link_node.attributes['activity']`. Resolving it at load time
  collapsed every reuse onto one shared `TriccActivity` and lost the authored
  `instance` / `repeat`.
- **No bridge/wait expansion.** tricc_oo turned a goto into
  `bridge -> activity -reference-> wait` plus `bridge -> wait`, because its graph was
  flat `prev_nodes` / `next_nodes` and needed explicit nodes for "enter the activity"
  and "carry on afterwards". An og activity is a subgraph container, so the container
  boundary already is that.
- **A goto with a `repeat` instantiates its target** (`instantiate_activity`): a copy of
  the container and its subgraph, becoming its own export group with its own relevance.
  A repeated activity may contain gotos of its own, so new containers join the work
  queue; the instance cache is what stops a self-reaching activity looping.
- **A goto without a repeat resolves to the shared activity.** That is one collection
  reached from several places, so it stays one node and `_merge_duplicate_rows` (task
  `12`) ORs its paths — which is now the merge's only job.
- **Instance is deliberately not used to instantiate.** og does not port the tricc_oo
  goto-instance mechanism: instance allocation belongs to the unloop (`04`).

### Repeat propagation

The activity repeat is pushed onto in-scope descendants and **overrides** a node-level
repeat, so every collection inside the copy is a distinct field. Two exemptions, both
because the value is inherited rather than asked:

| Descendant | Repeated? |
|---|---|
| plain capture | yes, gets the activity repeat |
| own `repeat=n` | yes, activity repeat wins |
| `populate` / `input` | **no** — pre-filled from outside the form |
| carries an `instance` | **no** — collect-once, later occurrences inherit it |

The instance exemption is new; `tricc_oo/docs/tricc-elements.md` was updated to match.

## ETAT after goto resolution

| | before | after |
|--|--------|-------|
| survey rows | 523 | 919 |
| export groups | 44 | 87 |
| duplicate names | 0 | 0 |
| graph node instances on the form | 436 | 744 |
| pyxform | valid | valid, 0 warnings |

`Oxygen therapy C`, called with `repeat="4"` and `repeat="5"`, is now two groups —
`Oxygen_therapy_C_WHO_update_2016_Rr_4_grp` and `..._Rr_5_grp` — each with its own
relevance and its own copy of the questions inside.

## CQL constructs with no visitor

Once `set_attribute` stopped dropping `expression`, authored CQL was parsed for real and
one gap showed up in the output: the relevance of `triage_m_s002` contained a **Python
list repr**.

```
(["'opt_none'", '${triage_s008}'] and Count(${triage_s008})>1 and ...
```

`cqlToXlsFormVisitor` overrides `visitMembershipExpression` (`x in y`) but not
`visitNegateMembershipExpression` (`x not in y`), so the negated form fell through to
`visitChildren` / `aggregateResult`, which aggregates children into a plain
`[left, right]` list. That list then reached `tricc_operation_and`, which `str()`-ed it
into the middle of the expression.

- `visitNegateMembershipExpression` added; both forms now share `_membership_operation`,
  and the `in` / `contains` keyword is found by scanning the child tokens instead of a
  fixed child index.
- **`find_unvisited_operand` refuses any parse holding a raw list** under an operator
  that does not expect one (only `CASE` and `IFS` do — one list per branch). The
  expression is dropped with an error naming the construct, rather than corrupting the
  form. This is the general guard: any other rule missing a visitor is now caught.
- `FUNCTION_MAP` was missing most of tricc_oo's names, so `Count(...)` fell through to
  `NATIVE` and was emitted verbatim — `Count(${x})` where XLSForm wants
  `count-selected(${x})`. The names og has operators for are now mapped.

```
count-selected(${triage_s008})>1 and not(selected(${triage_s008}, 'opt_none'))
```

Zero list reprs remain anywhere in the ETAT form.

## Still open

- `instance=-1` (14 occurrences) is not auto-numbered; it is logged and ignored.
- Some authored CQL does not parse (`((whole_blood_20ml}`, `... charts`); those
  expressions are dropped with a warning.
- **62 of the 65 option codes used in `selected(...)` are not in the choices sheet**
  (293 occurrences). Expressions emit a qualified code (`etat.triage.s004.1`, and
  sometimes `etat|triage.s005.1`) while the choices sheet stores the bare code
  (`a.002`). pyxform does not check the second argument of `selected()`, so the form
  validates and those conditions are simply always false. **Pre-existing** — identical
  counts in the workbook committed before this work — and not fixed here because it
  needs a decision on which side is authoritative.
- 139 rows across 101 names still go through the `12` OR-merge. These are repeat-less
  reuses — one collection reached from several activities — so merging is correct for
  them, but it is worth confirming against the source that none of them was meant to be
  a repeat.
