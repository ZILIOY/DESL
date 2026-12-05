# Paper experiments

## Main comparison

Tables 2 and 3 report the **Llama-3.1-8B + Qwen2.5-Coder-32B** configurations with the paper's **1:3** candidate setting. Llama handles expansion and interpretation, while Qwen handles schema linking and SQL generation. The two benchmarks have separate recipes; their SQL rule settings are explicit in each preset.

| Paper table | Evaluation cohort                           | One Found | All Found |
| ----------- | ------------------------------------------- | --------: | --------: |
| Table 2     | Ambrosia ambiguous subset (1,149 questions) |     85.0% |     41.1% |
| Table 3     | AmbiQT evaluation cohort (2,323 questions)  |     82.0% |     38.7% |

These are values reported in the [paper](https://doi.org/10.1177/24056456261514066). Reproduced results from the repository's code might vary. Baseline rows marked with a dagger in the paper are cited results from prior work.

See the [configuration index](../configs/paper/README.md) for supported experiments and
[Component ablations](ablations.md) for Table 5 configurations and evaluation.

## Two reproduction tasks

- **Recompute scores from fixed predictions.** This needs a prediction artifact, the exact benchmark cohort and databases, and the evaluation protocol; it does not require model inference. Keep the AmbiQT official evaluation distinct from the unified SQL execution metrics.
- **Regenerate predictions and score them.** This additionally needs exact model/checkpoint revisions, prompt rules, decoding settings, and serving settings. See [Benchmark data](data.md) and [Model setup](models.md). Model sampling and serving settings can lead to run-to-run variation.

## Interpreting runtime comparisons

The conditions reported for Table 12 are one RTX 4090 (24 GB), vLLM 0.7.3, and 50 client threads; the 7B/8B models use FP16 with an 8k context window and the 32B model uses 4-bit AWQ with a 6k window. AmbiQT runtime includes preprocessing. Wall-clock seconds per question means total elapsed time divided by question count under concurrent execution, not the latency of an individual request.
