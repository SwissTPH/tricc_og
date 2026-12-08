# Task 05 — Walk engine / whether to change tricc_oo first

| Field | Value |
|-------|-------|
| **Status** | partial (identity unloop restored; isolated calculates on the walk) |
| **Depends on** | 01, 02, 03 |

## Question

Should `tricc_oo` be modified first so the walk can be swapped for NetworkX?

## Answer for this slice

**No.** YAML load, careplan containers, and structural tests do not use the walk. Changing oo now would be a second moving target.

## Why the walk is different

| | tricc_oo | tricc_og |
|--|----------|----------|
| Graph | `prev_nodes` / `next_nodes` lists on each node | `networkx.MultiDiGraph` |
| Node id | `node.id` (drawio / generated) | `scv()` string |
| Conditions | mostly on the node (`relevance`, `expression`) | on the **edge** (`condition`) plus node `applicability` |
| Ready check | all `prev_nodes` processed + calculate refs | all `in_edges` sources processed + calculate refs |
| Latest version | `last` / `version` on the node | latest matching `scv` prefix (`OrderedSet.get_latest_matching_str`) |
| Unloop | clone nodes, rewrite prev/next | `make_instance()`, new `scv`, copy subgraph |

oo walk: `tricc_oo/visitors/tricc.py` (`walkthrough_tricc_processed_stached`).

og walk: `tricc_og/visitors/tricc_project.py` (`walktrhough_tricc_processed_stached`).

## If we later change tricc_oo to ease replacement

Only if a feature is still easier to prove in oo than to re-author against the og graph:

1. Stop growing `prev_nodes` as the source of truth; keep them as a derived view from a graph, **or**
2. Add a NetworkX graph **alongside** prev/next (high cost, two structures), **or**
3. Implement the feature only in og (preferred).

Do **not** port `set_prev_next_node` into og.

## Blocker already in og

`UnlooopStrategy` is restored: copy authored containers into `implementations`; call `unloop_from_node` only when NetworkX finds a cycle. Full prev_nodes-style unloop / goto inject / inheritance is still later.

## Isolated calculates (oo `activity.calculates`)

Drawio pages often have calculates with **no edge from start** (`r.006.*`, `paracetamol_oral*`). oo collects them in `manage_dangling_calculate` and the walk stashes `activity.calculates` with no `prev_nodes`.

og: `walktrhough_tricc_processed_stached` injects `iter_isolated_calculates(G, start)` into `stashed_nodes` before the loop. Referenced calculates are also stashed via `add_dangling_node` after a successful visit. The XLSForm “Found N dangling nodes” post-pass should be empty when this works.

## Goto note

**Corrected 2026-08-28.** A `goto` is a *reference* to an activity, and resolving it is
**implementation-graph work, not input work**.

- tricc_oo expanded a `goto` into `bridge → activity -reference-> wait` plus
  `bridge → wait`. Those nodes existed only because the oo graph was flat
  `prev_nodes` / `next_nodes` and needed explicit markers for "enter the activity" and
  "the activity finished, carry on". **Do not port that pattern**: in og an activity is a
  subgraph container, so the container boundary already carries it.
- Drawio currently resolves the `goto` eagerly at load
  (`DrawioStrategy.process_activities`, `nx.relabel_nodes` onto the shared
  `TriccActivity`). That is too early, and it collapses every reuse onto one node — the
  authored `instance` / `repeat` on the `goto` is lost. YAML should **not** copy this.
- The authored graph keeps the `goto` with its `link`, `instance` and `repeat`. The
  transform resolves it: same activity when the reuse is the same collection, an instance
  of it when `instance` / `repeat` say otherwise (`04`, `13`).
