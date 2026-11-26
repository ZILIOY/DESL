"""Record contracts shared by every stage.

A *question record* travels through the pipeline and accumulates keys stage by stage:

======================  ==========================================================
key                     produced by / meaning
======================  ==========================================================
``db_file``             data layer - absolute path to the SQLite file
``question``            data layer - the natural language question
``question_type``       data layer - ``ambig`` / ``unambig``
``ambig_type``          data layer - Scope/Attachment/Vague (Ambrosia) or
                        Column/Table/Split/Agg (AmbiQT)
``gold_queries``        data layer - list of gold SQL statements
``db_dump``             data layer - serialized read-only schema used in prompts
``entities``            stage 1 - ``[{entity, divergent_entities[]}]``
``links``               stage 2 - ``[{entity, matched_schema:[{table, column,
                        value, confidence}]}]``
``interpretations``     stage 3 - ``[{interpretation, note}]``
``candidates``          stage 4 - ``[{interpretation, note, sqls:[{sql, reason}]}]``
``error``               any stage - short string when the question failed
======================  ==========================================================

Stage 4 output can appear under ``candidates`` or under the older key ``results`` (which
the file itself also uses for the list of question records). :func:`sql_entries` accepts both
shapes, so stored artifacts evaluate without conversion.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, Iterable, Iterator, List

UID_SEP = "|||"


def uid(record: Dict[str, Any]) -> str:
    """Stable identity of a question inside one run: full database path + question text."""
    return f"{record.get('db_file', '')}{UID_SEP}{record.get('question', '')}"


def normalize_question(text: str) -> str:
    """Whitespace/case/punctuation-insensitive form of a question.

    Stored questions can differ by a trailing period or extra whitespace, and attachment
    questions may carry the suffix ``Show them in one table.``; identity comparison must not
    depend on those differences.
    """
    import re

    text = str(text).lower()
    text = re.sub(r"\s+", " ", text).strip()
    return text.rstrip(" .?!")


def portable_uid(record: Dict[str, Any]) -> str:
    """Identity that survives moving the data tree and benign text edits."""
    import os

    db_file = os.path.basename(str(record.get("db_file", "")))
    return f"{db_file}{UID_SEP}{normalize_question(record.get('question', ''))}"


def normalize_gold(record: Dict[str, Any]) -> List[str]:
    """Gold SQLs as a clean list (some files store them newline-separated)."""
    gold = record.get("gold_queries", [])
    if isinstance(gold, str):
        return [line.strip() for line in gold.split("\n") if line.strip()]
    if isinstance(gold, (list, tuple)):
        return [str(item).strip() for item in gold if str(item).strip()]
    return []


def base_record(record: Dict[str, Any]) -> Dict[str, Any]:
    """Strip stage outputs, keeping only the question-level fields."""
    keep = (
        "db_file",
        "question",
        "question_type",
        "ambig_type",
        "gold_queries",
        "db_dump",
        "lazy_load",
        "extra_table_map",
        "extra_map",
        "split_map",
        "new_table_name",
    )
    return {key: record[key] for key in keep if key in record}


def interpretation_entries(record: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Stage 3 entries of a record, accepting the known key spellings."""
    entries = record.get("interpretations")
    if entries is None:
        entries = record.get("explanations", [])
    if isinstance(entries, dict):
        entries = [entries]
    clean = []
    for entry in entries or []:
        if isinstance(entry, str):
            entry = {"interpretation": entry, "note": ""}
        text = str(entry.get("interpretation", "")).strip()
        if not text:
            continue
        clean.append({"interpretation": text, "note": str(entry.get("note", ""))})
    return clean


def sql_entries(record: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Stage 4 entries of a record; accepts ``candidates`` and the compatibility key ``results``."""
    entries = record.get("candidates")
    if entries is None:
        entries = record.get("results")
    if isinstance(entries, dict):
        entries = [entries]
    clean = []
    for entry in entries or []:
        if not isinstance(entry, dict):
            continue
        sqls = []
        for item in entry.get("sqls", []) or []:
            if isinstance(item, dict):
                text = str(item.get("sql", "")).strip()
                reason = str(item.get("reason", ""))
            elif isinstance(item, (list, tuple)) and item:
                text, reason = str(item[0]).strip(), ""
            else:
                text, reason = str(item).strip(), ""
            if text:
                sqls.append({"sql": text, "reason": reason})
        if sqls or entry.get("interpretation"):
            clean.append(
                {
                    "interpretation": str(entry.get("interpretation", "")),
                    "note": str(entry.get("note", "")),
                    "sqls": sqls,
                }
            )
    return clean


def flatten_sqls(record: Dict[str, Any]) -> List[str]:
    """All predicted SQL strings of one question, order preserved, duplicates kept."""
    out: List[str] = []
    for entry in sql_entries(record):
        for item in entry["sqls"]:
            out.append(item["sql"])
    return out


def iter_json_records(path: str | Path) -> Iterator[Dict[str, Any]]:
    """Stream question records from a consolidated stage JSON or a JSONL file."""
    path = Path(path)
    if path.suffix == ".jsonl":
        with path.open(encoding="utf-8") as handle:
            for line in handle:
                line = line.strip()
                if line:
                    yield json.loads(line)
        return
    payload = json.loads(path.read_text(encoding="utf-8"))
    records = payload.get("results", payload) if isinstance(payload, dict) else payload
    for record in records:
        yield record
