"""Single-call baseline: question + schema -> SQL list (no decomposition).

This is the "Direct" row of the paper's tables. It reuses the same data layer, storage and
evaluation as the full pipeline; only the prompt differs.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List

from .. import prompts
from ..config import PipelineConfig
from ..data.registry import dataset_statistics, dump_for_prompts, load_records
from ..io.jsonl_store import StageStore
from ..io.manifest import RunManifest, StageTimer
from ..parsing import parse_direct_sqls
from ..stages.base import make_record, run_stage


def build_process(config: PipelineConfig, client):
    stage = config.sql
    dataset_type = config.data.name
    variants = config.sql_variants

    def process(record: Dict[str, Any]) -> Dict[str, Any]:
        db_dump = dump_for_prompts(record)
        messages = prompts.direct_messages(dataset_type, db_dump, record["question"], num_variations=variants)
        result = client.chat(
            messages,
            temperature=stage.model.temperature,
            max_tokens=stage.model.max_new_tokens,
            top_p=stage.model.top_p,
        )
        sqls = parse_direct_sqls(result.text)
        if not sqls:
            raise ValueError("no SQL candidates parsed")
        return make_record(
            record,
            db_dump=db_dump,
            sql_predictions=sqls,
            raw_prediction=result.text,
        )

    return process


def run_direct(config: PipelineConfig) -> int:
    records = load_records(
        config.data.name,
        split=config.data.split,
        subset=config.data.subset,
        root=config.data.root,
        limit=config.data.limit,
        sample_method=config.data.sample_method,
        seed=config.run.seed,
        split_ids=config.data.split_ids,
    )
    if not records:
        raise ValueError("no input questions matched the requested dataset and split")
    run_id = config.run.resolve_run_id()
    artefact_dir = Path(config.run.out_dir) / run_id
    artefact_dir.mkdir(parents=True, exist_ok=config.run.resume)
    print(f"Direct baseline  run={run_id}  questions={dataset_statistics(records)}")

    manifest = RunManifest.create(run_id, artefact_dir, config.to_dict(redact_secrets=True), notes="direct baseline")
    from ..llm import build_client

    client = build_client(config.sql.model, max_retries=config.run.max_retry, cache=False)
    store = StageStore(artefact_dir / "direct.json", resume=config.run.resume)
    stats = manifest.start_stage("direct")
    with StageTimer(stats):
        result = run_stage("direct", records, build_process(config, client), store=store,
                           concurrency=config.run.concurrency, meter=client.meter)
    store.finalize(meta={"stage": "direct", "dataset": config.data.name, "expected_questions": len(records)})
    stats.questions, stats.failed, stats.calls = result.questions, result.failed, result.tokens["calls"]
    stats.prompt_tokens = result.tokens["prompt_tokens"]
    stats.completion_tokens = result.tokens["completion_tokens"]
    manifest.finish_stage(stats)
    print(f"  {result.summary()}")
    return 1 if result.failed else 0
