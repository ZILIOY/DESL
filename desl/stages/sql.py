"""Stage 4 - SQL Translation.

One request per interpretation, asking for ``sql_variants`` distinct queries. Optional
retrieval (paper Table 11) injects BM25 passages from local SQLite documentation before
the interpretation block.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from .. import prompts
from ..data.registry import dump_for_prompts
from ..llm.base import LLMClient
from ..parsing import parse_sql_variants
from .base import make_record, run_stage


def build_process(config, client: LLMClient, retriever: Optional[Any] = None):
    stage = config.sql
    dataset_type = config.data.name

    def process(record: Dict[str, Any]) -> Dict[str, Any]:
        db_dump = dump_for_prompts(record)
        links = record.get("links") or []
        candidates: List[Dict[str, Any]] = []

        for index, interpretation in enumerate(record.get("interpretations") or []):
            reference = None
            if retriever is not None:
                reference = retriever.render(
                    db_file=record.get("db_file", ""),
                    question=record["question"],
                    interp_index=index,
                )
            message_builder = prompts.sql_messages
            if config.ablation.prompt_profile == "schema_only":
                from ..prompts.ablation import sql_messages as message_builder
            messages = message_builder(
                db_dump,
                links,
                interpretation["interpretation"],
                num_variations=config.sql_variants,
                dataset_type=dataset_type,
                rule_options=config.sql_rules,
                reference=reference,
            )
            result = client.chat(
                messages,
                temperature=stage.model.temperature,
                max_tokens=stage.model.max_new_tokens,
                top_p=stage.model.top_p,
            )
            variants = parse_sql_variants(result.text)
            candidates.append(
                {
                    "interpretation": interpretation["interpretation"],
                    "note": interpretation.get("note", ""),
                    "sqls": variants,
                    "raw_prediction": result.text,
                }
            )
        if not any(candidate["sqls"] for candidate in candidates):
            raise ValueError("no SQL candidates parsed")
        return make_record(record, db_dump=db_dump, candidates=candidates)

    return process


def run(config, records: List[Dict[str, Any]], store, client: LLMClient, retriever=None):
    return run_stage(
        "sql",
        records,
        build_process(config, client, retriever),
        store=store,
        concurrency=config.run.concurrency if config.sql.model.provider != "dummy" else 1,
        desc="SQL",
        meter=client.meter,
    )
