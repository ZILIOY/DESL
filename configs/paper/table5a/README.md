# Table 5(a): component ablations

All configurations use the Ambrosia ambiguous test cohort and the 8B+7B model
allocation. They inherit the shared inference settings in `configs/base.yaml`.
The `no_dse` recipe uses question surface words and adjacent word pairs as the
NSSL source-entity input. Joint removal (`no_dse_nssl`) uses a separate schema-only
prompt profile for interpretation and SQL generation.

| Configuration | DSE input | NSSL | Downstream context |
| --- | --- | --- | --- |
| `full.yaml` | Generated entities and associations | Full | Grounded schema links |
| `no_dse.yaml` | Surface words and adjacent word pairs | Full | Grounded schema links |
| `no_nssl.yaml` | Generated entities and associations | Disabled | Full schema, empty links |
| `no_dse_nssl.yaml` | Empty entities | Disabled | Schema-only interpretation and SQL prompts |
| `neural_only.yaml` | Generated | Neural linker | Validation and grouping retained |
| `symbolic_only.yaml` | Generated | Symbolic linker | Validation and grouping retained |
| `no_divergent.yaml` | Generated | Full, source terms for symbolic matching | Grounded links |
| `no_content.yaml` | Generated | Full, without value hints | Grounded links |
| `no_validation.yaml` | Generated | Full, without schema validation | Grouped candidates |

Run from the repository root after preparing data and model endpoints:

```bash
desl show --config configs/paper/table5a/no_dse.yaml
desl run --config configs/paper/table5a/no_dse.yaml --run-id table5a-no-dse
desl eval --predictions artifacts/table5a-no-dse/sql.json --dataset ambrosia --schema --ambig-only
```

Each preset has a distinct run ID. Use a fresh ID after changing an input or
configuration. Disabled modules retain an artifact with the corresponding empty
or lexical inputs and make no model calls. Downstream modules retain the same
question identities and gold SQLs. Model servers are needed only for active calls.

The ambiguity-type breakdown in Table 5(b) comes from the Scope, Attachment and
Vague summaries of the full, no-DSE and joint-removal runs; no separate generation
recipe is required. Table 5(c) uses the corresponding AmbiQT recipes in
[`../table5c/`](../table5c/).
