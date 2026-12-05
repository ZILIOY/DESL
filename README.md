# DESL: Ambiguity-Aware Text-to-SQL

[Paper](https://doi.org/10.1177/24056456261514066)

DESL generates a **set of candidate SQL queries** for questions that admit more than one interpretation. It expands the question’s semantics, grounds the resulting associations in database tables, columns, and values, and translates each interpretation into SQL without fine-tuning the language models.

## Method Pipeline

![DESL pipeline: semantic expansion, schema linking, intent interpretation, and SQL translation](docs/figures/desl-pipeline.png)

*Figure 2 from the paper. “Give me the types that every magazine has.” can ask for the types associated with each magazine, or for the types shared by all magazines.*

| Stage | Role | Output |
| --- | --- | --- |
| **1. Divergent Semantic Expansion (DSE)** | Identifies key entities in the question and proposes related expressions. | Entities and semantic associations |
| **2. Neuro-Symbolic Schema Linking (NSSL)** | Combines LLM proposals, fuzzy matching, and database-value hints, then validates the proposed links against the database. | Validated schema links |
| **3. Intent Interpretation** | Uses the schema links and relevant table structure to distinguish plausible readings of the question. | Natural-language interpretations |
| **4. SQL Translation** | Translates each interpretation into candidate queries. `sql_variants` sets how many queries to request in one call per interpretation. | Candidate SQL queries |

## Quick Start

From the repository root, in a Python 3.10+ virtual environment:

```bash
python -m pip install .
desl run --config example/offline.yaml --input example/case.json --run-id example-offline
desl eval --predictions artifacts/example-offline/sql.json --dataset ambrosia
```

The [SQLite example](example/README.md) runs all four stages and prints SQL for two interpretations. It uses fixed model replies, so no GPU, model endpoint, or benchmark download is needed. The execution check should report One Found and All Found of 100% on the one synthetic question.

To use your own models, copy the [endpoint template](example/config.template.yaml) to `example/config.local.yaml` and set the model and endpoint for each stage. See [Configuration](docs/configuration.md) for what the settings control, and [Model Setup](docs/models.md) for local vLLM and hosted API settings.

## Component Ablations

The repository includes runnable presets for the component ablations in Table 5. See [Table 5(a) and (b)](configs/paper/table5a/), [Table 5(c)](configs/paper/table5c/), and [Ablation details](docs/ablations.md) for the implemented inputs and prompt settings.

## Datasets and Evaluation

The repository includes benchmark adapters and a separate evaluator. `run` generates predictions from benchmark inputs; `eval` compares the execution results of predicted and reference SQL queries. This allows equivalent SQL with different syntax to receive credit. **One Found** means the candidates recover at least one reference result; **All Found** means they recover every reference result.

- **Prepare the data:** See [Benchmark Data](docs/data.md) for Ambrosia and AmbiQT downloads and the expected SQLite layout.
- **Check the paper’s results:** See [Paper Experiments](docs/results.md) for the main comparison and the distinction between scoring fixed predictions and generating new ones.

## Repository Structure

| Path | Contents |
| --- | --- |
| [`desl/stages/`](desl/stages/) and [`desl/linking/`](desl/linking/) | Four-stage generation and schema linking |
| [`desl/prompts/`](desl/prompts/) and [`desl/llm/`](desl/llm/) | Prompt assembly and model clients |
| [`desl/data/`](desl/data/) and [`desl/eval/`](desl/eval/) | Benchmark adapters and execution-based evaluation |
| [`configs/`](configs/) and [`tests/`](tests/) | Experiment settings and code tests |

## Component Ablations

Table 5 recipes follow the same YAML configuration and CLI as the main runs:

- [Table 5(a)](configs/paper/table5a/): full DESL, module removal, neural/symbolic
  linking, divergent terms, content hints and schema validation.
- Table 5(b): Scope, Attachment and Vague summaries from the corresponding
  Ambrosia component runs.
- [Table 5(c)](configs/paper/table5c/): the three AmbiQT component configurations.

```bash
desl show --config configs/paper/table5a/no_dse.yaml
desl run --config configs/paper/table5a/no_dse.yaml --run-id no-dse-ambrosia
desl eval --predictions artifacts/no-dse-ambrosia/sql.json --dataset ambrosia --schema --ambig-only
```

Configure endpoints for active modules and use a separate run ID for each
experiment. Disabled modules adapt their inputs without calling a model. See
[Component ablations](docs/ablations.md) for the input and prompt definitions.

## Citation

```bibtex
@article{desl_webintelligence,
  title   = {{DESL}: Divergent Expansion and Schema Linking for Ambiguity-Aware Text-to-{SQL} Generation},
  journal = {Web Intelligence},
  doi     = {10.1177/24056456261514066},
  note    = {In press}
}
```
