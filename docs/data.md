# Benchmark data

Use the upstream benchmark distributions for questions, reference SQL, and databases. Install the benchmark adapters with `python -m pip install '.[benchmark]'`. The root-level [`data/`](../data/README.md) directory is a local staging area, not a dataset download. Set `data.root` if the benchmark files are stored somewhere else. The [SQLite example](../example/README.md) needs neither the benchmark adapters nor the benchmark data.

| Benchmark | Where to obtain it | Cohort used in the paper |
| --- | --- | --- |
| Ambrosia | [Project site](https://ambrosia-benchmark.github.io/) and [upstream repository](https://github.com/saparina/ambrosia) | 3,819 test questions: 1,149 ambiguous and 2,670 non-ambiguous |
| AmbiQT | [Upstream repository](https://github.com/testzer0/AmbiQT), including benchmark metadata, scripts, and the database bundle | 2,323 evaluated questions: 1,097 column, 890 table, 272 split, and 64 aggregation |

## Directory layout

```text
data/
├── ambrosia/
│   └── data/
│       ├── ambrosia.csv
│       └── …                    # Preserve the SQLite paths referenced by the CSV
└── AmbiQT/
    ├── benchmark/
    │   └── {col-synonyms,tbl-synonyms,tbl-split,tbl-agg}/
    │       └── validation.json
    ├── spider/
    │   └── tables.json
    └── db-content/
        └── database/            # Source SQLite databases
```

- **Ambrosia:** Use the `split` column in the upstream `ambrosia.csv`. A new split by database changes the evaluation cohort.
- **AmbiQT:** The reported 2,323 questions are an evaluation cohort, not the number of raw validation rows. The edited questions use derived SQLite databases. Pin the dataset and database-generation versions together; keep source and derived databases separate and do not substitute one synthetic variant for another.

Treat each benchmark and its derivatives according to its upstream terms. When sharing reproduction artifacts, record the benchmark version, example IDs, and database fingerprints. Matching only the total question count does not establish that the same questions and databases were evaluated.
