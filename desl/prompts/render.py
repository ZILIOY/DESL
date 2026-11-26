"""Prompt rendering helpers.

These functions turn intermediate artifacts (db dumps, link sets, schemas) into the
exact text blocks the prompts expect. They are the part of the pipeline where a silent
formatting change would quietly move every metric, so they live in one place, are pure,
and are covered by parity tests.

Two details are handled explicitly:

* de-duplicating candidate strings through ``list(set(...))`` would make the order inside
  a rendered prompt depend on Python's hash seed. :func:`stable_unique`
  keeps first-appearance order. Semantics are unchanged and lines are identical as a
  set, which is what the parity test asserts.
* ``PROMPT_SCHEMA_LINKING_V2`` embeds a Qwen chat template (``<|im_start|>...``) in its
  own text. :func:`split_chat_template` recovers the system/user halves so the same
  content can be sent as ordinary chat messages to any backend.
"""

from __future__ import annotations

import re
from typing import Any, Dict, Iterable, List, Sequence, Tuple


def stable_unique(items: Iterable[str]) -> List[str]:
    """De-duplicate preserving first-appearance order (deterministic, unlike ``set``)."""
    return list(dict.fromkeys(items))


# --------------------------------------------------------------------------- schema
def schema_summary(db_dump: str) -> str:
    """``- Table 'X' has columns: [...]`` lines used by the SQL prompt."""
    summary: List[str] = []
    tables = re.findall(r'CREATE TABLE\s+[`"\[]?(\w+)[`"\]]?\s*\((.*?)\);', db_dump, re.S | re.I)
    for table_name, content in tables:
        cols: List[str] = []
        for line in content.split("\n"):
            line = line.strip()
            if not line or line.upper().startswith(
                ("FOREIGN", "PRIMARY", "UNIQUE", "CHECK", "CONSTRAINT", ")")
            ):
                continue
            match = re.match(r'[`"\[]?(\w+)[`"\]]?', line)
            if match:
                cols.append(match.group(1))
        if cols:
            summary.append(f"- Table '{table_name}' has columns: {cols}")
    return "\n".join(summary)


def prune_ddl(ddl: str, links: Sequence[Dict[str, Any]]) -> str:
    """Keep only the statements that mention a linked table.

    Note the granularity: the dump is split on ``;`` and every fragment is kept whose text
    contains a linked table name *anywhere*, so a table that merely references a linked table
    through ``FOREIGN KEY ... REFERENCES`` is retained as well.
    That is deliberate here (it keeps join partners available to the interpreter) and is
    covered by ``tests/test_parsing_and_render.py``.
    """
    used_tables = set()
    for link in links:
        for match in link.get("matched_schema", []) or []:
            table = match.get("table")
            if table:
                used_tables.add(str(table).lower())
    if not used_tables:
        return ddl

    pruned: List[str] = []
    for statement in ddl.split(";"):
        statement = statement.strip()
        if not statement:
            continue
        if any(re.search(rf"\b{re.escape(table)}\b", statement, re.IGNORECASE) for table in used_tables):
            pruned.append(statement + ";")
    return "\n".join(pruned) if pruned else ddl


def schema_from_sql(sql: str) -> Tuple[set, set]:
    """Very small helper kept for symmetry with the evaluation module."""
    tables = set(re.findall(r"\bFROM\s+([`\"\[]?\w+)", sql, re.IGNORECASE))
    return tables, set()


# --------------------------------------------------------------------------- links
def _sql_side_candidates(matches: Sequence[Dict[str, Any]]) -> List[str]:
    out: List[str] = []
    for match in matches:
        table, column, value = match.get("table"), match.get("column"), match.get("value")
        if value:
            out.append(f"Value '{value}' in {table}.{column}")
        elif column:
            out.append(f"Column {table}.{column}")
        elif table:
            out.append(f"Table {table}")
    return stable_unique(out)


def links_block_for_sql(links: Sequence[Dict[str, Any]]) -> str:
    """``- 'entity' maps to: ...`` block (SQL translation prompt)."""
    lines: List[str] = []
    for link in links:
        entity = link.get("entity", "Unknown Term")
        candidates = _sql_side_candidates(link.get("matched_schema", []) or [])
        if candidates:
            lines.append(f"- '{entity}' maps to: {', '.join(candidates)}")
    return "\n".join(lines) if lines else "No specific mappings."


def links_block_for_interp(links: Sequence[Dict[str, Any]]) -> str:
    """``- 'entity' refers to / could mean ...`` block (intent interpretation prompt)."""
    lines: List[str] = []
    for link in links:
        entity = link.get("entity", "")
        candidates: List[str] = []
        for match in link.get("matched_schema", []) or []:
            table, column, value = match.get("table"), match.get("column"), match.get("value")
            if value:
                candidates.append(f"Value '{value}' in column {table}.{column}")
            elif column:
                candidates.append(f"Column {table}.{column}")
            elif table:
                candidates.append(f"Table {table}")
        candidates = stable_unique(candidates)
        if not candidates:
            continue
        if len(candidates) == 1:
            lines.append(f"- '{entity}' refers to: {candidates[0]}")
        else:
            lines.append(f"- '{entity}' could mean: {', '.join(candidates)}")
    return "\n".join(lines)


# --------------------------------------------------------------------------- retrieval
REFERENCE_HEADER = "\n### Reference Knowledge (retrieved from SQLite documentation):"


def reference_block(
    chunks: Sequence[Dict[str, Any]], *, top_k: int = 3, max_chars: int = 600
) -> str:
    """BM25 retrieval snippet appended to the SQL prompt (paper Table 11 diagnostic)."""
    if not chunks:
        return ""
    lines = [REFERENCE_HEADER]
    for chunk in chunks[:top_k]:
        source = f"{chunk.get('page', '')}.html#{str(chunk.get('section', ''))[:60]}"
        lines.append(f"[{source}]")
        lines.append(str(chunk.get("text", ""))[:max_chars])
    return "\n".join(lines)


# --------------------------------------------------------------------------- templates
def split_chat_template(prompt: str) -> Tuple[str, str]:
    """Split a Qwen-style templated prompt into ``(system, user)`` halves.

    ``PROMPT_SCHEMA_LINKING_V2`` starts with ``<|im_start|>system`` and carries a user
    turn; sending that raw text to an OpenAI-compatible endpoint would template it
    twice. Splitting keeps the content identical while using the ordinary chat path.
    """
    system_match = re.search(r"<\|im_start\|>system\s*(.*?)<\|im_end\|>", prompt, re.S)
    user_match = re.search(r"<\|im_start\|>user\s*(.*?)<\|im_end\|>", prompt, re.S)
    if not system_match or not user_match:
        return "", prompt
    return system_match.group(1).strip(), user_match.group(1).strip()
