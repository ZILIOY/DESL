"""Stage 1 - Divergent Semantic Expansion (DSE).

Input : question + read-only schema.
Output: ``entities`` = original source entities with their divergent associations.

The model is asked for a strict JSON array of ``{entity, divergent_entities}``; the parser
then drops generic verbs, punctuation-only items and spans almost as long as the question
(see :func:`desl.parsing.parse_entities`).
"""

from __future__ import annotations

from typing import Any, Dict, List

from .. import prompts
from ..data.registry import dump_for_dse
from ..llm.base import LLMClient
from ..parsing import parse_entities
from .base import make_record, run_stage


def build_process(config, client: LLMClient):
    stage = config.dse

    def process(record: Dict[str, Any]) -> Dict[str, Any]:
        if config.ablation.dse_mode != "expanded":
            from .ablation import lexical_entities

            db_dump = dump_for_dse(record)
            entities = lexical_entities(record["question"]) if config.ablation.dse_mode == "lexical" else []
            return make_record(record, db_dump=db_dump, entities=entities, num_entities=len(entities),
                               links=[], num_links=0, raw_prediction="")
        db_dump = dump_for_dse(record)
        messages = prompts.dse_messages(db_dump, record["question"])
        result = client.chat(
            messages,
            temperature=stage.model.temperature,
            max_tokens=stage.model.max_new_tokens,
            top_p=stage.model.top_p,
        )
        entities = parse_entities(result.text, record["question"])
        return make_record(
            record,
            db_dump=db_dump,
            entities=entities,
            num_entities=len(entities),
            raw_prediction=result.text,
        )

    return process


def run(config, records: List[Dict[str, Any]], store, client: LLMClient):
    return run_stage(
        "dse",
        records,
        build_process(config, client),
        store=store,
        concurrency=config.run.concurrency if config.dse.model.provider != "dummy" else 1,
        desc="DSE",
        meter=client.meter,
    )
