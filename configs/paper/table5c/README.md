# Table 5(c): AmbiQT component configurations

These recipes use the pinned AmbiQT test cohort, the 8B+7B model allocation and
three SQL variants per interpretation.

| Configuration | Components |
| --- | --- |
| `full.yaml` | Full DESL |
| `no_dse.yaml` | Surface-word input to NSSL, without generated associations |
| `no_dse_nssl.yaml` | Schema-only interpretation and SQL generation |

```bash
desl run --config configs/paper/table5c/no_dse_nssl.yaml --run-id table5c-joint
desl eval --predictions artifacts/table5c-joint/sql.json --dataset ambiqt --schema
```

Prepare the databases and pinned cohort as described in
[`docs/data.md`](../../../docs/data.md). Execution evaluation reports the total
and ambiguity-type summaries. The same configuration fields and run records are
used as for [`Table 5(a)`](../table5a/).
