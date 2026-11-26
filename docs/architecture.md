# Architecture

DESL answers an ambiguous question with a **set** of SQL candidates. Four prompt-only
stages do the work; nothing is fine-tuned.

```
question ──► DSE ──► NSSL ──► Intent Interpretation ──► SQL Translation ──► candidates
              │        │                │                      │
        entities   grounded links   interpretations      SQL variants
```

## Stage contracts

A *question record* is a plain dictionary that accumulates one key per stage, which is what
makes stages independently re-runnable and artifacts inspectable:

| key | written by | content |
|---|---|---|
| `db_file`, `question`, `question_type`, `ambig_type`, `gold_queries`, `db_dump` | data layer | the example |
| `entities` | DSE | `[{entity, divergent_entities[]}]` |
| `links` | NSSL | `[{entity, matched_schema:[{table, column, value, confidence}]}]` |
| `interpretations` | Intent Interpretation | `[{interpretation, note}]` |
| `candidates` | SQL Translation | `[{interpretation, note, sqls:[{sql, reason}]}]` |
| `error` | any stage | short message when the question failed |

`desl/io/records.py` documents the accepted shapes and keeps readers tolerant of the
compatibility key `results`.

## Modules

**DSE — Divergent Semantic Expansion.** One call with the serialized schema and the
question; the answer is a JSON array of source entities with divergent associations. The
parser drops generic verbs, punctuation-only items and spans almost as long as the question.

**NSSL — Neuro-Symbolic Schema Linking.** Five cooperating parts, each switchable
(`nssl_parts` during an experiment):

1. *content hints* — fuzzy search of database cells for every original entity, capped at
   `max_value_hints` and shared by one request;
2. *neural linker* — one call over schema, hints and original entities;
3. *symbolic linker* — RapidFuzz over table and column names, gated by `thresholds`, and
   optionally triggered by divergent terms;
4. *validation* — a candidate must exist in the schema; a misplaced column is re-attached by
   a deterministic rule, a bogus table is dropped;
5. *merge* — candidates are grouped under their original entity and de-duplicated.

Optional enrichments (`fk_expansion`, `graph_enrichment`) add the referenced table of a
foreign key, or tables adjacent in the foreign-key graph. Both are off in the paper's
configuration.

**Intent Interpretation.** Receives the table-pruned DDL (every table implicated by the
link set, with all its columns), the link evidence and the question, and returns mutually
exclusive readings with a short note each.

**SQL Translation.** One request per interpretation, asking for `sql_variants` queries, with
an optional BM25 retrieval block from local SQLite documentation (`retrieval`).

## Evaluation protocol

`desl/eval` scores candidates by **execution agreement**, not string match: each candidate is
executed (with a statement timeout), duplicate results are collapsed, and the result sets are
compared against every gold query. Two headline numbers follow:

* **One Found** (oracle accuracy) — at least one gold execution is recovered;
* **All Found** — every gold execution is recovered.

Recall / precision / F1 are also reported per ambiguity subtype (`Scope`, `Attachment`,
`Vague` for Ambrosia; `Column`, `Table`, `Split`, `Aggregation` for AmbiQT). When
`--schema` is given, the same evaluation file is re-read to compute table- and column-level
grounding metrics for the link set and for the final SQL candidates.

## Engineering guarantees

* **Resume.** Each stage writes an append-only `.jsonl` journal keyed by
  `db_file|||question`; re-running a command continues where it stopped, and the last
  occurrence of a record wins while output order follows first appearance.
* **Determinism of prompts.** Prompts are pure functions of the artifacts, de-duplication
  preserves first-appearance order, and the generated SQL rule text is asserted to be
  byte-identical to the reference (see `desl/prompts/rules.assert_parity`).
* **Append-only storage.** Stage journals support incremental writes and iteration. The
  current CLI and evaluator materialize question records in memory between stages.
* **Loud failures.** A question that raises is stored with an `error` field, counted in
  `run.json`, and makes the CLI exit non-zero.

## Layout

```
desl/
├── config.py        strict YAML -> dataclasses, --set overrides
├── prompts/         templates.py (verbatim texts), rules.py (constraint switches), render.py
├── data/            registry.py facade over benchmarks/ (Ambrosia/AmbiQT preparation)
├── linking/         content_index.py, symbolic.py, validate.py, merge.py
├── stages/          dse.py, nssl.py, interp.py, sql.py + base.py harness
├── eval/            runner.py facade over protocol/ (execution + coverage metrics)
├── baselines/       direct.py
└── io/              jsonl_store.py, records.py, manifest.py
```
