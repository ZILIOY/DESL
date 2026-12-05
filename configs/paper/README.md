# Paper configurations

Run these commands from the repository root after following [Benchmark data](../../docs/data.md)
and [Model setup](../../docs/models.md). Each YAML selects the models, cohort, and decoding
settings; edit endpoint addresses and provide API keys through environment variables.

| Experiment | Configurations |
| --- | --- |
| Table 1: backbone allocation | [Llama-8B + Qwen-7B](table1/llama8b_qwen7b_ambrosia.yaml), [Llama-8B + Qwen-32B](table1/llama8b_qwen32b_ambrosia.yaml), [DeepSeek + Qwen-32B](table1/ds32_qwen32b_ambrosia.yaml), [DeepSeek](table1/ds32_only_ambrosia.yaml); each has an `_ambiqt.yaml` counterpart in [table1/](table1/) |
| Tables 2–3: Direct baselines | [table2/](table2/): one configuration per model and benchmark |
| Tables 5(a)–5(b): Ambrosia component ablations | [table5a/](table5a/): nine module/component configurations and ambiguity-type summaries |
| Table 5(c): AmbiQT component configurations | [table5c/](table5c/): full, without DSE, and without DSE/NSSL |
| Table 6: DSE backbone | [Llama-8B](table6/dse_llama8b.yaml), [Qwen-7B](table6/dse_qwen7b.yaml), [Mistral-7B](table6/dse_mistral7b.yaml) |
| Table 7: linking thresholds | [table7/](table7/), including the [85/80/85 default](table7/th_85_80_85.yaml) |
| Table 11: documentation retrieval | [table11/](table11/); prepare a documentation index before running |

```bash
desl show --config configs/paper/table1/llama8b_qwen32b_ambrosia.yaml
desl run --config configs/paper/table1/llama8b_qwen32b_ambrosia.yaml --run-id ambrosia-32b
desl eval --predictions artifacts/ambrosia-32b/sql.json --dataset ambrosia --schema

# Direct uses its own single-call prompt, not the DESL SQL-stage rule switches.
desl baseline --config configs/paper/table2/direct_qwen32b_ambrosia.yaml
```

For schema coverage, pass `--schema` to `desl eval`. To generate predictions for both
ambiguous and non-ambiguous Ambrosia questions, set `data.subset=all` before running.
See [Component ablations](../../docs/ablations.md) for module inputs and prompt profiles.

## SQL rule settings

All presets request only the columns required by an interpretation. Ambrosia presets leave
`sql_rules.single_row_extrema` disabled; AmbiQT presets enable it and automatically include
the benchmark's join and cast instructions. These are the release's generation settings,
not a guarantee of identical model outputs. See [Configuration](../../docs/configuration.md)
and [Paper experiments](../../docs/results.md).

## Documentation retrieval

Build a local index from SQLite documentation pages:

```bash
python -m pip install '.[retrieval]'
python scripts/build_doc_index.py --help
```

Set `retrieval.index_dir` to the directory containing `chunks.jsonl`, or set
`retrieval.cache_file` to a precomputed JSONL cache. Retrieval is enabled only when a
`retrieval` block is configured; an unavailable index is an error, not a fallback to plain SQL.
