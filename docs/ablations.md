# Component ablations

## Run an experiment

Choose a recipe in [`configs/paper/table5a`](../configs/paper/table5a/)
or [`configs/paper/table5c`](../configs/paper/table5c/), configure the active
model endpoints, and run:

```bash
desl run --config configs/paper/table5a/full.yaml --run-id ablation-full
desl eval --predictions artifacts/ablation-full/sql.json --dataset ambrosia --schema --ambig-only
```

The configuration and per-module calls are recorded in `run.json`. All four
artifact files are written even when DSE or NSSL is disabled. A disabled module
performs input adaptation without sending a model request.

## Module inputs

- `ablation.dse_mode: expanded` uses DSE generation.
- `ablation.dse_mode: lexical` supplies retained question surface words and adjacent
  word pairs as NSSL source entities, with empty divergent associations.
- `ablation.dse_mode: none` supplies no entities and requires NSSL to be disabled.
- `ablation.nssl_enabled: false` clears the link set and keeps the full schema
  available to the interpreter.
- `ablation.prompt_profile: grounded` uses the shared interpretation and SQL
  templates, including empty mappings when NSSL is disabled.
- `ablation.prompt_profile: schema_only` uses the schema-only interpretation and
  SQL templates for joint removal. It requires NSSL to be disabled.

NSSL component switches remain in `nssl_parts`: `neural`, `symbolic`,
`divergent_terms`, `content_hints` and `validation`. The divergent-term switch
changes symbolic matching inputs; removing DSE instead uses the lexical adapter.
Turning off neural linking avoids model-client construction for that module.

## Evaluation

Use one pinned cohort for the compared runs. Ambrosia recipes select the Ambig
subset; Table 5(b) uses its Scope, Attachment and Vague summaries. AmbiQT recipes
use `splits/ambiqt_test.txt`. Execution and schema metrics have separate
denominators and are reported by the existing evaluator.

The recipes specify the implemented component combinations. Recomputing saved
predictions and generating new predictions are separate reproduction tasks;
see [Paper experiments](results.md).
