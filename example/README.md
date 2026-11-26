# A first SQL run

This example uses **synthetic data** and requires neither Ambrosia nor AmbiQT. The question, “Which workshops has each member attended?”, has two readings: list workshops for each member, or find workshops that all members attended. The original SQL for building the sample database is in [schema.sql](schema.sql).

Run these commands from the repository root in a Python 3.10+ virtual environment:

```bash
python -m pip install .
desl run --config example/offline.yaml --input example/case.json --run-id example-offline
desl eval --predictions artifacts/example-offline/sql.json --dataset ambrosia
```

The first run uses fixed model replies, exercises all four stages, and prints the two interpretations and their SQL. The evaluation uses the Ambrosia execution-matching protocol on **one synthetic question**. Expect One Found = 100%, All Found = 100%, and `n=1`. The shared workshop is `SQL Basics`; the per-member interpretation returns five member/workshop pairs.

## Use model endpoints

```bash
cp example/config.template.yaml example/config.local.yaml
# Edit config.local.yaml to match your served model IDs and endpoint URLs.
desl run --config example/config.local.yaml --input example/case.json --run-id example-models
```

Each of `dse`, `nssl`, `interp`, and `sql` can use a different model and OpenAI-compatible endpoint. The template uses the paper's main Llama-8B/Qwen-Coder-32B stage allocation. If using the 7B serving example in [Model Setup](../docs/models.md), update both code stages to your actual served name and port. For a hosted service, set `api_key` to an environment variable reference such as `env:SQL_API_KEY` and export the key in your shell. `config.local.yaml` and run artifacts are ignored by Git. See [Configuration](../docs/configuration.md) for how to read and override the settings. Live outputs depend on the models; the offline score verifies the software path, not model accuracy.

To use a different SQLite database, create a JSON case with `db_file` (relative to the JSON file, or absolute) and `question`. `gold_queries` is only needed for evaluation. Use a new run ID for each run with these configs. For hosted inference, use databases whose schema and value hints you can share with the model provider.
