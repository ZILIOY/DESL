"""Symbolic (lexical) linking with RapidFuzz.

The symbolic branch is what keeps NSSL honest: a table/column name only counts as a match
if it clears a similarity cut-off, so lexical evidence can veto neural guesses.

Symbolic matching with two properties beyond a plain name lookup:

* cut-offs are parameters (:class:`desl.config.ThresholdSpec`) instead of literals, so the
  paper's Table 7 sweep is a config change rather than a source edit;
* the divergent-term expansion can be switched off (``NsslSpec.divergent_terms``), which is
  the "w/o divergent terms" ablation row.
"""

from __future__ import annotations

from typing import Any, Dict, List, Sequence

from rapidfuzz import fuzz, process

from .content_index import DbContentIndex

MIN_TERM_LENGTH = 3


def symbolic_candidates(
    entities: Sequence[Dict[str, Any]],
    index: DbContentIndex,
    *,
    thresholds,
    use_divergent_terms: bool = True,
    max_terms_per_entity: int = 5,
) -> List[Dict[str, Any]]:
    """Table and column matches for each entity (and optionally its divergent terms).

    Every candidate is attributed to the *original* entity so the downstream grouping can
    merge neural and symbolic evidence per entity, exactly as the paper describes.
    """
    schema = index.schema()
    if not schema:
        return []

    table_names = list(schema.keys())
    flat_columns: List[tuple[str, str]] = [(table, column) for table, columns in schema.items() for column in columns]
    column_names = [column for _, column in flat_columns]

    matches: List[Dict[str, Any]] = []
    for entity in entities:
        original = str(entity.get("entity", "")).strip()
        if not original:
            continue
        terms = [original]
        if use_divergent_terms:
            terms += [str(term) for term in entity.get("divergent_entities", []) or []]

        for term in terms[:max_terms_per_entity]:
            term = term.strip()
            if len(term) < MIN_TERM_LENGTH:
                continue
            best_table = process.extractOne(term, table_names, scorer=fuzz.token_sort_ratio)
            if best_table and best_table[1] >= thresholds.table:
                matches.append(
                    {
                        "source_entity": original,
                        "table": best_table[0],
                        "column": None,
                        "value": None,
                        "confidence": round(best_table[1] / 100.0, 2),
                        "origin": f"symbolic-table:{term}",
                    }
                )
            for column, score, position in process.extract(
                term,
                column_names,
                scorer=fuzz.token_sort_ratio,
                limit=3,
                score_cutoff=thresholds.column,
            ):
                table = flat_columns[position][0]
                matches.append(
                    {
                        "source_entity": original,
                        "table": table,
                        "column": column,
                        "value": None,
                        "confidence": round(score / 100.0, 2),
                        "origin": f"symbolic-column:{term}",
                    }
                )
    return matches
