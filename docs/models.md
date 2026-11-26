# Model setup

DESL is the API client. The inference server loads the checkpoint and serves it under a model name. Keep a reusable experiment configuration separate from the machine-specific paths needed to start that server.

| Layer | What to set |
| --- | --- |
| Experiment YAML | Per-stage model ID, endpoint, prompt profile, generation settings, and stage options. Use the [local example](../configs/examples/local_ambrosia.yaml) as a starting point. |
| Local model server | Checkpoint path, served model alias, dtype or quantization, context length, GPU assignment, and server version. Keep local paths outside tracked configs. |
| Hosted API | Provider, API endpoint, and model ID in the YAML. Supply credentials as `env:VARIABLE_NAME`; never put the key itself in the YAML or on the command line. |

For machine-specific endpoint changes, copy the example to `configs/examples/local_ambrosia.local.yaml`. Git ignores `*.local.yaml` under `configs/`; keeping the copy beside the example preserves its relative `base` path.

## Local vLLM example

Install vLLM in the model-serving environment. Set `LLAMA_WEIGHTS` and `QWEN_WEIGHTS` to your local checkpoint directories. Start the two servers in separate terminals, each with its own GPU allocation if they cannot share one GPU. The aliases and ports match the [example YAML](../configs/examples/local_ambrosia.yaml).

Terminal 1:

```bash
python -m vllm.entrypoints.openai.api_server \
  --model "${LLAMA_WEIGHTS:?Set LLAMA_WEIGHTS to your local checkpoint path}" \
  --served-model-name desl-llama8b --port 8000 \
  --dtype float16 --max-model-len 8192
```

Terminal 2:

```bash
python -m vllm.entrypoints.openai.api_server \
  --model "${QWEN_WEIGHTS:?Set QWEN_WEIGHTS to your local checkpoint path}" \
  --served-model-name desl-qwen7b --port 8001 \
  --dtype float16 --max-model-len 8192
```

These commands illustrate endpoint wiring, not a paper reproduction recipe. For a reproducible run, record the exact checkpoint and revision, server version, quantization and context window, concurrency, prompt profile, and decoding settings. A local directory name or a hosted model alias alone does not identify the model revision. See [Paper experiments](results.md) for the published comparison and runtime conditions.
