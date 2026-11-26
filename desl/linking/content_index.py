"""Database-content index used for value hints.

Implements the database-content index: it opens every SQLite file read-only, indexes
tables/columns/foreign keys into a graph, and can fuzzy-search the string columns for a
term (the "database-content hints" of the NSSL module).

One connection per (thread, database) with a small LRU keeps file descriptors bounded
while the stage runs with dozens of worker threads.
"""

from __future__ import annotations

import os
import sqlite3
import threading
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

import networkx as nx
from rapidfuzz import fuzz, process

STOP_WORDS = {
    "show", "list", "give", "tell", "display", "provide", "find", "get", "select", "count",
    "what", "which", "who", "where", "when", "how", "why",
    "the", "a", "an", "and", "or", "of", "in", "on", "at", "to", "for", "with", "by", "from",
    "is", "are", "was", "were", "be", "been", "being",
    "details", "information", "data", "record", "table", "row", "column",
}

MAX_VALUES_PER_COLUMN = 500
MAX_MATCHES_PER_TERM = 3


class DbContentIndex:
    """Read-only view of one SQLite file plus fuzzy value search."""

    def __init__(self, db_path: str) -> None:
        self.db_path = db_path
        self.conn: Optional[sqlite3.Connection] = None
        self.valid_schema: Dict[str, set] = {}
        self.columns_by_name: Dict[str, List[str]] = {}
        self.fk_map: Dict[Tuple[str, str], str] = {}
        self.string_columns: List[Tuple[str, str]] = []
        self.graph = nx.Graph()
        self._column_values: Dict[Tuple[str, str], List[str]] = {}
        if not os.path.exists(db_path):
            return
        try:
            self.conn = sqlite3.connect(f"{Path(db_path).resolve().as_uri()}?mode=ro", uri=True, check_same_thread=False)
            self.conn.row_factory = sqlite3.Row
            self._load_schema()
            self._load_string_columns()
        except Exception as exc:  # pragma: no cover - corrupt synthetic db
            print(f"[db-index] cannot open {db_path}: {exc}")

    # ------------------------------------------------------------------ schema
    def _load_schema(self) -> None:
        if self.conn is None:
            return
        cursor = self.conn.cursor()
        for row in cursor.execute("SELECT name FROM sqlite_master WHERE type='table';").fetchall():
            table = row["name"]
            if table.startswith("sqlite_"):
                continue
            self.graph.add_node(table.lower())
            columns = {info["name"] for info in cursor.execute(f"PRAGMA table_info('{table}');")}
            self.valid_schema[table] = columns
            for column in columns:
                self.columns_by_name.setdefault(column.lower(), []).append(table)
            try:
                for fk in cursor.execute(f"PRAGMA foreign_key_list('{table}');"):
                    referenced = fk[2]
                    self.fk_map[(table.lower(), str(fk[3]).lower())] = referenced
                    if referenced:
                        self.graph.add_edge(table.lower(), referenced.lower())
            except Exception:
                pass

    def _load_string_columns(self) -> None:
        if self.conn is None:
            return
        cursor = self.conn.cursor()
        for table in self.valid_schema:
            for info in cursor.execute(f"PRAGMA table_info('{table}');"):
                declared = str(info["type"]).upper()
                if any(token in declared for token in ("TEXT", "CHAR", "CLOB")):
                    self.string_columns.append((table, info["name"]))

    def values(self, table: str, column: str) -> List[str]:
        key = (table, column)
        if key in self._column_values:
            return self._column_values[key]
        values: List[str] = []
        if self.conn is not None:
            try:
                cursor = self.conn.execute(
                    f'SELECT DISTINCT "{column}" FROM "{table}" '
                    f'WHERE "{column}" IS NOT NULL LIMIT {MAX_VALUES_PER_COLUMN}'
                )
                values = [str(row[0]) for row in cursor.fetchall() if row[0]]
            except Exception:
                values = []
        self._column_values[key] = values
        return values

    # ------------------------------------------------------------------ search
    def search_value(self, term: str, threshold: int = 85) -> List[Dict[str, object]]:
        """Up to three ``{table, column, value, confidence}`` hits for one term."""
        if not term:
            return []
        text = str(term).strip()
        if len(text) < 2 or text.lower() in STOP_WORDS:
            return []
        matches: List[Dict[str, object]] = []
        for table, column in self.string_columns:
            candidates = self.values(table, column)
            if not candidates:
                continue
            for value, score, _ in process.extract(
                text, candidates, scorer=fuzz.token_sort_ratio, limit=2, score_cutoff=threshold
            ):
                matches.append(
                    {
                        "table": table,
                        "column": column,
                        "value": value,
                        "confidence": round(score / 100.0, 2),
                        "source_entity": text,
                    }
                )
        # highest confidence first, one entry per (table, column, value)
        unique: Dict[Tuple[str, str, str], Dict[str, object]] = {}
        for match in sorted(matches, key=lambda item: item["confidence"], reverse=True):
            key = (str(match["table"]), str(match["column"]), str(match["value"]))
            unique.setdefault(key, match)
        return list(unique.values())[:MAX_MATCHES_PER_TERM]

    # ------------------------------------------------------------------ accessors
    def schema(self) -> Dict[str, set]:
        return self.valid_schema

    def columns_index(self) -> Dict[str, List[str]]:
        return self.columns_by_name

    def fk_pairs(self) -> Dict[Tuple[str, str], str]:
        return self.fk_map

    def table_graph(self) -> nx.Graph:
        return self.graph

    def close(self) -> None:
        if self.conn is not None:
            self.conn.close()
            self.conn = None


_local = threading.local()


def get_index(db_path: str, *, cache_size: int = 10) -> DbContentIndex:
    """Thread-local index cache (a worker only sees a handful of databases)."""
    cache: Dict[str, DbContentIndex] = getattr(_local, "cache", None) or {}
    _local.cache = cache
    if db_path in cache:
        return cache[db_path]
    if len(cache) >= cache_size:
        oldest = next(iter(cache))
        cache.pop(oldest).close()
    index = DbContentIndex(db_path)
    cache[db_path] = index
    return index
