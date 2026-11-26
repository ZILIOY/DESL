"""Merge, de-duplicate and optionally enrich candidate links.

Grouping mirrors the paper: every retained link is attributed to its *original* entity, so
``{entity: [links]}`` is the unit handed to the intent interpreter.

The two enrichment steps (foreign-key expansion, table-graph path inference) exist in the
Optional enrichments. Foreign-key expansion adds the referenced table when a foreign-key
column is linked; table-graph inference connects linked tables that are adjacent in the
foreign-key graph. Both are **off by default** because the paper's configuration does not use
them; when enabled, additions are attributed to the entity being processed so they take
effect in the final link set.
"""

from __future__ import annotations

from typing import Any, Dict, List, Sequence, Tuple

import networkx as nx


def _key(link: Dict[str, Any]) -> Tuple[Any, Any, Any]:
    return (link.get("table"), link.get("column"), link.get("value"))


def expand_foreign_keys(
    matches: Sequence[Dict[str, Any]], fk_map: Dict[Tuple[str, str], str]
) -> List[Dict[str, Any]]:
    """Add the referenced table whenever a foreign-key column is linked."""
    out = list(matches)
    seen = {_key(link) for link in matches}
    for link in matches:
        table = str(link.get("table") or "").lower()
        column = link.get("column")
        if not column:
            continue
        referenced = fk_map.get((table, str(column).lower()))
        if not referenced:
            continue
        new_key = (referenced, None, None)
        if new_key in seen:
            continue
        seen.add(new_key)
        out.append(
            {
                "table": referenced,
                "column": None,
                "value": None,
                "confidence": 0.85,
                "source_entity": link.get("source_entity", ""),
                "origin": "fk-expansion",
            }
        )
    return out


def enrich_with_table_graph(
    matches: Sequence[Dict[str, Any]], graph: nx.Graph, *, max_hops: int = 4
) -> List[Dict[str, Any]]:
    """Connect linked tables that are adjacent (within ``max_hops``) in the FK graph."""
    if graph is None or len(graph.nodes) == 0:
        return list(matches)
    out = list(matches)
    present = {str(link.get("table") or "").lower() for link in matches if link.get("table")}
    tables = sorted(present)
    for i, start in enumerate(tables):
        for end in tables[i + 1 :]:
            if start not in graph.nodes or end not in graph.nodes:
                continue
            try:
                path = nx.shortest_path(graph, source=start, target=end)
            except nx.NetworkXNoPath:
                continue
            if not 1 < len(path) <= max_hops:
                continue
            for node in path:
                if node in present:
                    continue
                out.append(
                    {
                        "table": node,
                        "column": None,
                        "value": None,
                        "confidence": 0.8,
                        "source_entity": "",
                        "origin": "graph-path",
                    }
                )
                present.add(node)
    return out


def group_by_entity(
    matches: Sequence[Dict[str, Any]], entities: Sequence[Dict[str, Any]]
) -> List[Dict[str, Any]]:
    """Attach every match to its original entity (original + divergent terms), de-duplicated."""
    by_source: Dict[str, List[Dict[str, Any]]] = {}
    for link in matches:
        by_source.setdefault(str(link.get("source_entity", "")), []).append(link)

    grouped: List[Dict[str, Any]] = []
    for entity in entities:
        original = str(entity.get("entity", ""))
        if not original:
            continue
        terms = [original] + [str(term) for term in entity.get("divergent_entities", []) or []]
        collected: List[Dict[str, Any]] = []
        seen = set()
        for term in terms:
            for link in by_source.get(term, []):
                key = _key(link)
                if key in seen:
                    continue
                seen.add(key)
                collected.append(
                    {
                        "table": link.get("table"),
                        "column": link.get("column"),
                        "value": link.get("value"),
                        "confidence": link.get("confidence", 0.9),
                        "origin": link.get("origin", ""),
                    }
                )
        grouped.append({"entity": original, "matched_schema": collected})
    return grouped


def count_links(links: Sequence[Dict[str, Any]]) -> int:
    return sum(len(entry.get("matched_schema", []) or []) for entry in links)
