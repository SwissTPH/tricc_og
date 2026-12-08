# tricc_oo → tricc_og migration log

This folder is the resume point if a session runs out of context.

Read in this order:

1. `00-plan.md` — scope, architecture decisions, what is explicitly deferred
2. Numbered task files — one file per task (`01-…`, `02-…`, …)
3. The **Status** line at the top of each task file (`done` / `partial` / `planned`)

## How to resume

- Start from the lowest numbered task that is not `done`.
- Task files record **decisions**, **files touched**, **what was verified**, and **what is left**.
- Do not re-litigate decisions marked **Locked** unless the user asks.
- `tricc_oo` is **not** the implementation target. It is the feature source. Change it only when a task file says so.

## Layout

| File | Role |
|------|------|
| `00-plan.md` | Overall plan and conceptual mapping |
| `01-careplan-hierarchy.md` | Project / Intervention / Segment / Activity / Task models |
| `02-yaml-strategy.md` | YAML input strategy on NetworkX + scv |
| `03-yaml-tests.md` | Fixtures and tests that should pass without the walk engine |
| `04-repeat-instances.md` | Repeat → instance policy (done 2026-12-06; one open FHIR point) |
| `05-walk-engine.md` | Why the walk differs; whether to change tricc_oo first |
| `06-oo-segment.md` | `TriccSegment` added in tricc_oo (main-start container) |
| `07-xlsform-export.md` | XLSForm export on NetworkX + YAML |
| `08-fhir-export.md` | FHIR Questionnaire export |
| `09-opensrp-export.md` | OpenSRP package (PD wrapper, Composition) |
| `10-cht-cht-hf.md` | CHT and CHT-HF XLSForm strategies |
| `11-runtime-and-odk-parity.md` | pandas 3, Drive auth, drawio edges/media, one xlsx, names, calcs, isolated walk, oo relevance wiring |
| `12-odk-validation-and-coverage.md` | pyxform validation, never-empty calculations, group relevance, duplicate merge, coverage checklist |
| `13-identity-instance-repeat.md` | instance/repeat in the scv, drawio attribute loss, reference resolution, calculates at the root |
| `14-odk-validate-and-logic-cycles.md` | ODK Validate wired in, relevant/calculation cycles, XPath function parity |

## Source / target

- Feature source: `/mnt/data/Development/tricc_oo`
- Implementation target: `/mnt/data/Development/tricc` (`tricc_og` package)
