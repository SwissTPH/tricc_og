# Task 19 — Segment instances, reuse inside a segment, versions

| Field | Value |
|-------|-------|
| **Status** | done; Q1 answered 2026-12-05: loop copies stay repeats ≥ 200 (kept as is) |
| **Depends on** | 05, 13, 16 |
| **oo specs** | fix/20260914-skip-display-not-path, docs/pipeline §6 (`get_version_inheritance`, `merge_expressions`), fix/20260902-expression-recursion-hang-guard (as a growth guard) |
| **Verified** | `test_segment_instances.py` (7); full suite 277 passed, 10 skipped; Global ALMANACH yi and child build in about 5 s each (before: >10 min, stopped) |

## The rule (from the user)

- **Unlooping concerns segments only.** A node cannot be shared between segments: a
  node reached from several segments gets **one instance per segment**.
- **Inside a segment a node is reused**, never copied per use: one activity with
  several entries, its context the OR of the entry conditions.

## How oo does it, and the og mapping

| oo | og |
|----|----|
| one instance per **use** (every goto clones the page) | one instance per **segment** (`segments.apply_segment_instances`); inside a segment the goto targets one container, with as many entries as uses |
| prev/next walk decides the context of each clone | the context of a reused node is the OR of its entries: XLSForm `_merge_duplicate_rows` for rows; for a **rhombus with several entries**, `node_expression` now ORs the entries (it used to log `missing path for Rhombus` and lose the context) |
| skip an "already captured" question at walk time (20260914: skip the display, not the path) | an input authored in segments 1 and k is instance k in segment k, with `attributes["skip_if_captured"]`; the XLSForm row gets `and ${x} = ''` per earlier instance. Only the row: what follows it is not hidden |
| a later version inherits the value (`GET_INHERITED_VALUE`) | a read in segment k of a concept split across segments is `COALESCE(x::k, …, x)` (`_inherited_reads`, edge conditions included) |
| same name = versions, merged by `merge_expressions` | `versions.apply_versions`: same scv after instancing = same concept in the same segment → **one formula**: `OR(latest, ISTRUE(prev) …)` for booleans, `COALESCE(latest, …, earliest)` otherwise; set on each node of the concept so the kept survey row has all versions. Same name **on one page**: the loader keeps one node and records the other formulas in `attributes["versions"]` (it used to drop them). Inputs are reused, not versioned |
| loops broken by the walk (`loop_guard`) | `unroll_cycles`: a loop inside a segment is unrolled once; the copies are **repeats** numbered from 200 (`unloop_copy`), not instances — the instance slot means "segment". A growth guard stops when the graph passes `max(200, 5 × nodes)` |

### Segments and ownership

1. Segments are taken in process order. Each one owns the containers it reaches through
   resolved gotos (BFS). A goto to another segment is a jump, not ownership.
2. A container already owned by an earlier segment is copied for the later one
   (`copy_for_segment`, `instance = k`); nested containers are copied when that
   segment's walk reaches them, so two uses inside one segment share the copy.
3. Concepts authored directly in several segments: instance k in segment k (first
   segment keeps no suffix). `project.attributes["segment_instances"]` lists them.

## Found on Global ALMANACH

- **Generic flow names collapsed** — oo makes `r_`, `w_`, `lk_`, `next_` unique with a
  random suffix; og keys nodes by scv, so every `r_` on a page was one node, wiring
  unrelated paths into fake cycles. `unroll_cycles` then multiplied them
  (`danger-signs`: 28 → 13 570 nodes). Flow nodes whose name ends in `_` (or clashes)
  now get the YAML id appended: `r_6hBxrOpGquVm8HDvDikt_1`.
- The export walk cap (fixed 1000 iterations) scales with the graph size; when it is
  reached it now names the nodes still waiting.

## Left

- Nodes that wait on a reference to another page are still exported "out of order"
  after the walk cap (about 20 per Global build, unchanged from before the sync); the
  readiness check does not see nodes processed in other containers.
- ~~Open question Q1 (15)~~ answered: unloop copies stay **repeats** (≥ 200), confirmed by the user.
