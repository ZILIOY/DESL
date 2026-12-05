# Configuration

Start with the [endpoint template](../example/config.template.yaml) to use your own models, or the [offline example](../example/offline.yaml) to test the pipeline without contacting a model server. Both inherit the shared settings in [`configs/base.yaml`](../configs/base.yaml). Read [Model Setup](models.md) for instructions on running vLLM or connecting to a hosted API.

## See the settings for a run

A run-specific YAML overrides its base file. `--set` overrides values from the merged YAML. `desl show` prints the resolved settings without loading a dataset or calling a model; it redacts literal API keys.

```bash
desl show --config example/config.template.yaml
desl show --config example/config.template.yaml --set sql_variants=2 --set run.concurrency=1
```

For a completed run, check `artifacts/<run_id>/run.json` for the configuration snapshot and stage counts. The snapshot records DESL's settings, not the checkpoint revision or server settings behind an endpoint. Record those separately for a benchmark run.

## Connect a model to each stage

Copy the endpoint template to `example/config.local.yaml` and edit that copy. The four model blocks are independent: `dse` expands question terms, `nssl` proposes schema links, `interp` interprets the question, and `sql` generates SQL. They can share one endpoint or use different ones.

| Field under each stage's `model` | What it sets |
| --- | --- |
| `provider` | Use `openai` for a standard OpenAI-compatible endpoint, including vLLM. Use `dummy` for fixed replies in the offline example. |
| `name`, `base_url` | Served model ID and API base URL (for example, `http://localhost:8000/v1`). The name must match what the server exposes. |
| `api_key` | Use an environment reference such as `env:SQL_API_KEY` for a hosted service. Do not put the key itself in the YAML. |
| `temperature`, `top_p` | Sampling settings requested from the server. If `top_p` is unset, DESL leaves it to the server. |
| `max_new_tokens`, `timeout` | Limit on generated tokens per request and the client timeout in seconds. The server's context window, checkpoint path, and quantization are set on the server, not here. |

## Control the pipeline

| Field | What it changes |
| --- | --- |
| `max_interpretations` | Maximum number of **parsed interpretations retained** for SQL generation. It does not ask the model to produce that many. The shared base retains up to 3; the offline example retains up to 2. |
| `sql_variants` | Number of SQL candidates **requested in one call per interpretation**. It is not a call count or a hard output cap. The shared base requests 3; the offline example requests 1. |
| `thresholds.table`, `.column`, `.value` | Fuzzy-match cutoffs on a 0–100 scale (defaults: **85 / 80 / 85**). Table and column cutoffs apply to symbolic matching; the value cutoff applies to database-value hints for the neural linker. |
| `nssl_parts` | Switches for neural and symbolic linking, value hints, validation, and divergent terms. The block also sets the symbolic-term and hint limits. |
| `ablation` | DSE input mode, NSSL enablement and the grounded/schema-only prompt profile. See [Component ablations](ablations.md). |
| `nssl.prompt` | How linking instructions are packaged: `plain` sends separate system/user messages; `chatml` embeds role markers inside one user message. This changes the message format, not the linking algorithm. Paper presets inherit `chatml`; the endpoint and offline examples explicitly use `plain`. |
| `sql_rules` | Controls the optional [SQL prompt rules](#sql-prompt-rules). |

For example, with two retained interpretations and `sql_variants: 3`, the SQL stage makes **two calls**, each asking for **three queries**. The model may return a different number.

### SQL prompt rules

The SQL prompt always carries four rules (schema adherence, column ownership, `UNION`
logic, table aliases). Two optional constraints sit behind switches:

| Field | Effect |
| --- | --- |
| `sql_rules.requested_columns_only` (default `true`) | Ask for only the columns the interpretation needs, instead of every convenient column. |
| `sql_rules.single_row_extrema` (default `false`) | Answer "smallest/largest/most/least/top" with `ORDER BY … LIMIT 1` rather than a `MIN`/`MAX` subquery. |

For AmbiQT, two dataset-specific instructions (default to `INNER JOIN`, avoid `CAST`) are
appended automatically from `data.name`; there is no switch for them. These are prompt
instructions, not post-generation checks, and the Direct baseline has its own prompt.

Paper presets set both switches explicitly: Ambrosia leaves `single_row_extrema` off,
while AmbiQT turns it on. `requested_columns_only: true` is recommended for general use;
`single_row_extrema` is task-dependent because `LIMIT 1` returns only one row, including
when extrema are tied. These settings specify the released recipes, not identical model
outputs. Sampling and serving settings can change generated candidates.

## Choose the input and output

- **Single SQLite case:** `desl run --input example/case.json --config example/offline.yaml`. The case supplies the question and database path; the benchmark split and subset are not loaded. Use the template above if you want model inference instead of fixed replies.
- **Benchmark batch:** `data.name`, `data.root`, `data.split`, and `data.subset` select the input. `data.limit` and `data.sample_method` control sampling; `run.seed` controls random selection of questions, not model sampling. See [Benchmark Data](data.md).
- **Run artifacts:** `run.out_dir` and `--run-id` select the output directory. `run.concurrency` controls question-level parallelism within a stage. With `run.resume: false`, use a new run ID. If resuming, reuse the same inputs and settings; use a fresh ID after changing either.

For paper experiments, start from the relevant recipe and see [Paper Experiments](results.md) for the distinction between scoring saved predictions and regenerating them.

`--stages` accepts an ordered prefix of `dse,nssl,interp,sql`, for example
`--stages dse,nssl`. It does not skip modules or load a later stage independently.
