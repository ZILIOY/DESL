"""Stage 2 - Neuro-Symbolic Schema Linking (NSSL).

Pipeline for one question:

1. **content hints** - fuzzy search the database cells for every *original* entity and keep
   the best matches (at most ``nssl_parts.max_value_hints``);
2. **neural linker** - one LLM call over schema + hints + original entities, returning
   ``{table, column, value, source_entity}`` candidates;
3. **symbolic linker** - RapidFuzz over table and column names, gated by the threshold
   vector, optionally triggered by divergent terms too;
4. **validation / repair** - every candidate must exist in the schema (or be repairable);
5. **merge** - group candidates under their original entity and de-duplicate.

Steps 2 and 3 can be switched off independently (``neural-only`` / ``symbolic-only``
ablation rows), as can hints, validation and divergent-term usage.
"""

from __future__ import annotations

from typing import Any, Dict, List

from .. import prompts
from ..data.registry import dump_for_prompts
from ..linking import (
    count_links,
    enrich_with_table_graph,
    expand_foreign_keys,
    get_index,
    group_by_entity,
    symbolic_candidates,
    validate_links,
)
from ..llm.base import LLMClient
from ..parsing import parse_links
from .base import make_record, run_stage


def content_hints(entities: List[Dict[str, Any]], index, limit: int, threshold: int = 85) -> str:
    """``'value' found in Table.column`` lines shared by the single neural request."""
    hits: List[Dict[str, Any]] = []
    for entity in entities:
        hits.extend(index.search_value(entity.get("entity", ""), threshold=threshold))
    unique: Dict[tuple, Dict[str, Any]] = {}
    for hit in hits:
        unique.setdefault((hit["table"], hit["column"], hit["value"]), hit)
    if not unique:
        return "None"
    return "\n".join(
        f"'{hit['value']}' found in {hit['table']}.{hit['column']}"
        for hit in list(unique.values())[:limit]
    )


def build_process(config, client: LLMClient):
    stage = config.nssl
    parts = config.nssl_parts
    thresholds = config.thresholds

    def process(record: Dict[str, Any]) -> Dict[str, Any]:
        if not config.ablation.nssl_enabled:
            return make_record(record, links=[], num_links=0, raw_prediction="")
        db_dump = dump_for_prompts(record)
        entities = record.get("entities") or []
        index = get_index(record["db_file"])

        candidates: List[Dict[str, Any]] = []
        raw_prediction = ""

        if parts.neural:
            hints = (
                content_hints(entities, index, parts.max_value_hints, thresholds.value)
                if parts.content_hints else "None"
            )
            messages = prompts.nssl_messages(
                db_dump,
                hints,
                record["question"],
                [entity["entity"] for entity in entities],
                profile=stage.prompt,
            )
            result = client.chat(
                messages,
                temperature=stage.model.temperature,
                max_tokens=stage.model.max_new_tokens,
                top_p=stage.model.top_p,
            )
            raw_prediction = result.text
            for link in parse_links(result.text):
                link.setdefault("origin", "neural")
                candidates.append(link)

        if parts.symbolic:
            candidates.extend(
                symbolic_candidates(
                    entities,
                    index,
                    thresholds=thresholds,
                    use_divergent_terms=parts.divergent_terms,
                    max_terms_per_entity=parts.max_symbolic_terms_per_entity,
                )
            )

        if parts.validation:
            candidates = validate_links(candidates, index)
        if parts.fk_expansion:
            candidates = expand_foreign_keys(candidates, index.fk_pairs())
        if parts.graph_enrichment:
            candidates = enrich_with_table_graph(candidates, index.table_graph())

        links = group_by_entity(candidates, entities)
        return make_record(
            record,
            db_dump=db_dump,
            links=links,
            num_links=count_links(links),
            raw_prediction=raw_prediction,
        )

    return process


def run(config, records: List[Dict[str, Any]], store, client: LLMClient):
    return run_stage(
        "nssl",
        records,
        build_process(config, client),
        store=store,
        concurrency=config.run.concurrency if config.nssl.model.provider != "dummy" else 1,
        desc="NSSL",
        meter=client.meter,
    )
