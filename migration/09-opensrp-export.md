# Task 09 — OpenSRP strategy (partial)

| Field | Value |
|-------|-------|
| **Status** | done (core package); StructureMap/CQL still later |
| **Depends on** | 08 |

## Done

- Intervention PlanDefinition with **one** `available-care` wrapper action and nested per-process children
- Child actions: `definitionCanonical` → Questionnaire, `tricc-process` + `tricc-process-order` extensions
- QuestionnaireResponse → Bundle **extraction** StructureMap (FML + JSON) per process
- Questionnaire `targetStructureMap` + `planDefinitions` + SDC profile + app-id tag
- Composition sections: Questionnaires, PlanDefinitions, ValueSets, CodeSystems, StructureMaps
- Package layout: `output/<form_id>/{Composition.json,plan-definition/,questionnaire/,structure-map/,contract/,code-system/}`
- RelatedPerson contract JSON

## Explicitly later

- Task / planning StructureMaps
- Pause / after-pause questionnaires
- CQL helper libraries
- Push / compile scripts
- CarePlan eligibility / schedule
