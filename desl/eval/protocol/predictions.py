"""Input adapters shared by execution and schema evaluation."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from ...io.records import sql_entries


def _as_list(value: Any) -> list[Any]:
    return value if isinstance(value, list) else [value]


def _statement(item: Any) -> str | None:
    if isinstance(item, dict):
        item = item.get("sql") or item.get("generated_sql")
    elif isinstance(item, list) and item:
        item = item[0]
    return item if isinstance(item, str) and item.strip() else None


def load_examples(path: str | Path) -> list[dict[str, Any]]:
    """Read a list of prediction records from a consolidated JSON artifact."""
    with Path(path).open(encoding="utf-8") as handle:
        payload = json.load(handle)
    records = payload.get("results") if isinstance(payload, dict) else payload
    if not isinstance(records, list) or any(not isinstance(row, dict) for row in records):
        raise ValueError(f"{path}: expected a list of prediction records or a 'results' list")
    meta = payload.get("meta") if isinstance(payload, dict) else None
    expected = meta.get("expected_questions") if isinstance(meta, dict) else None
    if expected is not None and (type(expected) is not int or expected != len(records)):
        raise ValueError(f"{path}: expected {expected} predictions, got {len(records)}")
    if not records:
        raise ValueError(f"{path}: no prediction records to evaluate")
    return records


def standardize(record: dict[str, Any]) -> dict[str, Any]:
    """Provide evaluator ``results`` for Direct or stage-4 prediction records."""
    if record.get("results") is not None:
        return record
    if record.get("sql_predictions") is not None:
        sqls = [
            {"sql": sql, "reason": item.get("reason", "") if isinstance(item, dict) else ""}
            for item in _as_list(record["sql_predictions"])
            if (sql := _statement(item)) is not None
        ]
        return {**record, "results": [{"sqls": sqls}] if sqls else []}
    return {**record, "results": sql_entries(record)}


def prediction_statements(record: dict[str, Any]) -> list[str]:
    """Extract SQL in artifact order, preserving duplicate predictions."""
    statements = []
    for entry in _as_list(standardize(record)["results"]):
        if isinstance(entry, dict) and ("sqls" in entry or "generated_sqls" in entry):
            items = _as_list(entry.get("sqls", entry.get("generated_sqls")))
        else:
            items = [entry]
        for item in items:
            if (sql := _statement(item)) is not None:
                statements.append(sql)
    return statements
