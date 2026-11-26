# DESL -- common tasks. `make help` lists everything.
SHELL := /bin/bash
PY ?= python
CONFIG ?= configs/paper/table1/llama8b_qwen7b_ambrosia.yaml
RUN_ID ?= $(shell date +%Y%m%d_%H%M%S)
EXTRAS ?=

.PHONY: help install serve-llama8b serve-qwen7b serve-qwen32b run eval smoke test lint clean

help:
	@grep -E '^[a-zA-Z0-9_-]+:.*?## .*$$' $(MAKEFILE_LIST) | awk 'BEGIN{FS=":.*?## "}{printf "  \033[36m%-16s\033[0m %s\n", $$1, $$2}'

install:  ## install the package with dev extras
	$(PY) -m pip install -e ".[dev]"

serve-llama8b:  ## vLLM server for DSE/Interp (port 8000)
	$(PY) -m vllm.entrypoints.openai.api_server --model meta-llama/Meta-Llama-3.1-8B-Instruct \
	  --served-model-name meta-llama/Meta-Llama-3.1-8B-Instruct --dtype float16 \
	  --max-model-len 8192 --gpu-memory-utilization 0.9 --port 8000

serve-qwen7b:  ## vLLM server for NSSL/SQL (port 8001)
	$(PY) -m vllm.entrypoints.openai.api_server --model Qwen/Qwen2.5-Coder-7B-Instruct \
	  --served-model-name Qwen/Qwen2.5-Coder-7B-Instruct --dtype float16 \
	  --max-model-len 8192 --gpu-memory-utilization 0.9 --port 8001

serve-qwen32b:  ## vLLM server for 32B AWQ (port 8002, needs >=24 GB at 6k context)
	$(PY) -m vllm.entrypoints.openai.api_server --model Qwen/Qwen2.5-Coder-32B-Instruct-AWQ \
	  --served-model-name Qwen/Qwen2.5-Coder-32B-Instruct --quantization awq_marlin \
	  --max-model-len 6144 --gpu-memory-utilization 0.95 --port 8002

run:  ## run the full pipeline for CONFIG
	$(PY) -m desl run --config $(CONFIG) $(EXTRAS)

eval:  ## evaluate a stage-4 artifact: make eval PRED=artifacts/<run>/sql.json DS=ambrosia
	$(PY) -m desl eval --predictions $(PRED) --dataset $(DS) --schema

smoke:  ## run the SQLite example and check its SQL offline
	@set -e; id=$$($(PY) -c 'import uuid; print("example-" + uuid.uuid4().hex[:8])'); \
	$(PY) -m desl run --config example/offline.yaml --input example/case.json --run-id "$$id"; \
	$(PY) -m desl eval --predictions "artifacts/$$id/sql.json" --dataset ambrosia

test:  ## run the unit tests
	$(PY) -m pytest -q

lint:  ## byte-compile every module (cheap syntax gate)
	$(PY) -m compileall -q desl

clean:  ## remove local artifacts and caches
	rm -rf artifacts .pytest_cache **/__pycache__ __pycache__
