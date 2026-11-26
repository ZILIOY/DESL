"""Load one question and its read-only SQLite schema without benchmark dependencies."""

from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from pathlib import Path
from typing import Any


def load_case(case_path: str | Path, *, dataset: str = "ambrosia") -> dict[str, Any]:
    """Read a JSON case; resolve its database path relative to the case file."""
    path = Path(case_path).resolve(strict=True)
    case = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(case, dict):
        raise ValueError("input must be a JSON object")
    required = ("question", "db_file")
    for key in required:
        if not isinstance(case.get(key), str) or not case[key].strip():
            raise ValueError(f"input requires a non-empty {key!r} string")
    gold = case.get("gold_queries", [])
    if not isinstance(gold, list) or not all(isinstance(sql, str) and sql.strip() for sql in gold):
        raise ValueError("gold_queries must be a list of non-empty SQL strings")
    db = (path.parent / case["db_file"]).resolve(strict=True)
    if not db.is_file():
        raise ValueError(f"not a SQLite file: {db}")
    with closing(sqlite3.connect(f"{db.as_uri()}?mode=ro", uri=True)) as conn:
        ddl = [
            sql.rstrip(";\n ") + ";"
            for (sql,) in conn.execute(
                "SELECT sql FROM sqlite_schema WHERE type IN ('table', 'view') "
                "AND name NOT GLOB 'sqlite_*' AND sql IS NOT NULL ORDER BY type, name"
            )
        ]
    if not ddl:
        raise ValueError(f"SQLite database has no user tables or views: {db}")
    return {
        "question": case["question"].strip(),
        "db_file": str(db),
        "db_dump": "\n".join(ddl),
        "gold_queries": gold,
        "question_type": case.get("question_type", "ambig"),
        "ambig_type": case.get("ambig_type", "Scope"),
        "dataset": dataset,
    }
