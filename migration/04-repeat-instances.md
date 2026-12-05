# Task 04 — Repeat and instance

| Field | Value |
|-------|-------|
| **Status** | done for repeat (`13`); encounter-wide instance skip/merge still open |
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

Repeat is **not** implemented as encounter-wide skip/merge yet.

When it is:

1. A **new** repeating integer for a concept creates **another instance from the beginning** (new graph node, `instance` distinguishes `scv`).
2. Another capture of the **same concept with the same integer reuses** that instance (same `scv`, no second node).
3. This is **not** the same as activity `instance` (goto / unloop of a whole activity). Capture `repeat` and activity `instance` must not be silently mixed later.

## What YAML already does (from task 02)

- Stores `repeat` on `node.attributes['repeat']`.
- If `repeat` is set on a capture node, sets `node.instance = repeat` so two `weight` nodes (`repeat: 1` and `repeat: 2`) do not collide in NetworkX. **Superseded by `13`**: `repeat` is now its own field and its own scv segment, so it no longer has to borrow the instance slot.
- Same `(system, code, repeat)` inside one container reuses the existing node and only aliases the YAML id.

## What is left

- Skip asking when that instance already has a value (export / transform).
- No inheritance across positive repeats (`repeat=1` value must not merge into `repeat=2`).
- [x] Activity-level `repeat` overrides node-level `repeat`, exempting `populate`/`input` and instance-carrying descendants (`13`).
- [x] `repeat=-1` local-only slot — og allocates from 100 at import (`13`).
- `GetRepeatedValue("weight", 2)` operation.

Do not start this until YAML load tests are green and the walk/unloop file is restored.
