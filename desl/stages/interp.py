"""Stage 3 - Intent Interpretation.

Turns ``(pruned DDL, grounded links, question)`` into up to ``max_interpretations``
mutually exclusive readings. The DDL is pruned at table granularity: every table that
appears in the link set keeps all of its columns, everything else is dropped, so the
interpreter reasons over the relevant slice of the schema while the full link evidence
stays in the prompt.
"""

from __future__ import annotations

from typing import Any, Dict, List

from .. import prompts
from ..data.registry import dump_for_prompts
from ..llm.base import LLMClient
from ..parsing import parse_interpretations
from .base import make_record, run_stage


def build_process(config, client: LLMClient):
    stage = config.interp

    def process(record: Dict[str, Any]) -> Dict[str, Any]:
        db_dump = dump_for_prompts(record)
        message_builder = prompts.interp_messages
        if config.ablation.prompt_profile == "schema_only":
            from ..prompts.ablation import interp_messages as message_builder
        messages = message_builder(
            db_dump,
            record.get("links") or [],
            record["question"],
            num_interpretations=config.max_interpretations,
            prune=config.ablation.nssl_enabled,
        )
        result = client.chat(
            messages,
            temperature=stage.model.temperature,
            max_tokens=stage.model.max_new_tokens,
            top_p=stage.model.top_p,
        )
        interpretations = parse_interpretations(result.text)
        if not interpretations:
            raise ValueError(f"no interpretations parsed from: {result.text[:120]!r}")
        interpretations = interpretations[: config.max_interpretations]
        return make_record(
            record,
            db_dump=db_dump,
            interpretations=interpretations,
            num_interpretations=len(interpretations),
            raw_prediction=result.text,
        )

    return process


def run(config, records: List[Dict[str, Any]], store, client: LLMClient):
    return run_stage(
        "interp",
        records,
        build_process(config, client),
        store=store,
        concurrency=config.run.concurrency if config.interp.model.provider != "dummy" else 1,
        desc="Interp",
        meter=client.meter,
    )
