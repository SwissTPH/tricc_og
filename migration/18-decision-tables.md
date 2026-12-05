# Task 18 — Decision tables

| Field | Value |
|-------|-------|
| **Status** | done (quantities/UCUM, ODK secondary instances, built-in WHO tables not ported) |
| **Depends on** | 16, 17 |
| **oo specs** | feature/20261123-decision-tables, feature/20261123-dmn-named-overrides; partly 20261123-dmn-instance-lookup, 20261127-decision-table-quantities, fix/20261203-dmn-builtin-zscore |
| **Verified** | `test_decision_tables.py` (26) incl. the oo `decision_tables` project end to end; suite 260 passed, 10 skipped; Global ALMANACH's 33 tables / 32 `DrugDosage` calls expand |

## Design

oo expands a table call at the start of `process_pages`, then (calculate functions) at
instantiation. og has no per-use instantiation, so the expansion is a **transform step**
in `UnlooopStrategy.execute`, right **after goto / block resolution** — a rendered block
copy may hold a call — and before the unloop. The result is ordinary operations, so:

- every exporter handles it (no `DMN` operator reaches an exporter),
- the walk waits on the table inputs through plain references, like any calculate,
- node reuse is untouched: a call is part of a node's expression, not a node.

A project without tables skips the step, so a legacy drawio `DRUG_DOSAGE` keeps its
existing export.

## What changed

| File | Change |
|------|--------|
| `builders/decision_table.py` (new) | `DecisionTable`, `TableColumn`, `FunctionAlias`, `decode_table`, `load_decision_tables` (called by the runner), FEEL-subset `parse_cell` / `cell_matches`, `bind_call`, `expand_table`, `expand_table_calls`, `expand_project_tables`. |
| `models/operation.py` | `LIST_IF`, `FLOOR`, `TUPLE`, `NULL` operators; `LIST_IF` keeps list branches like `IFS`. |
| `builders/cql_to_operation.py` | `visitTupleSelector` → `TUPLE` [name, value, …] (it was silently read as the first element's name); `visitNullLiteral` → `NULL`. |
| `strategies/transform/unlooped.py` | `expand_project_tables` after `resolve_activity_links`. |
| `strategies/export/xls_form.py` | `tricc_operation_list_if` (`normalize-space(concat(if(c,'v',''), ' ', …))`), `tricc_operation_floor` (`int()`). |
| `strategies/export/operation_serializers.py` | `op_ifs`, `op_list_if`, `op_floor` for CQL and FHIRPath. |

## Semantics (same as oo)

- `DMN('t', a, b)` — positional inputs, table hit policy; `DMNFirst` forces first,
  `DMNList` forces rule_order (`LIST_IF`); `DMN('t.out')` picks an output column.
- `DrugDosage(table, age, weight)` is a built-in alias; project `aliases` map arguments to
  inputs by name (`table` marks the table name).
- A trailing `Tuple{input: value}` binds by name; `null` means "no value", so rows that
  test that input cannot match and are dropped at build time.
- An input left out is read from its column `concept`.
- Literal arguments fold rows away; a call that folds to one row is a literal.
- `integer` columns compare `floor(value)`.
- Errors (`E_DMN_TABLE_UNKNOWN`, `E_DMN_TABLE_NOT_STATIC`, `E_CALL_ARG_UNKNOWN`,
  `E_CALL_ARG_TWICE`, `E_CALL_ARITY`, `E_CALL_TUPLE_POSITION`, `E_DMN_CELL`,
  `E_DMN_TABLE_TWICE`) are logged and the authored expression is kept.

## Not ported

- Quantity columns with UCUM conversion (needs `ucumvert`); a quantity column is read
  as a plain number.
- ODK secondary-instance lookup for tables over `decision_table_max_inline_rows`; every
  table is inline (oo warns on the same).
- CHT `cht:extension-lib('dmn-<project>.js')`; CHT gets the inline expansion.
- Built-in WHO z-score tables; og keeps its `ZSCORE` operator.
- Fallbacks beyond the column concept (earlier call's argument, retrievals) — task 20.

## Also in this commit

- Block parameters now also bind from the intervention `args` (call arg > intervention
  arg > default), as oo does; Global ALMANACH's `order-test` block needs `after_test`.
