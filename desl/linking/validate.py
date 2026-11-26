"""Schema validation and deterministic repair of candidate links.

Validation and repair rules, in order:

1. a column without a table is re-attached to the first table that carries it;
2. a column that does not belong to its table is moved to a table that does;
3. a table that does not exist is replaced by the table of its column, else the link is
   dropped;
4. what survives must exist in the schema.

The heuristic is deterministic given the schema, which is what makes the port auditable.
"""

from __future__ import annotations

from typing import Any, Dict, List, Sequence

from .content_index import DbContentIndex


def _first(value: Any) -> Any:
    if isinstance(value, (list, tuple)):
        return str(value[0]) if value else None
    return value


def validate_links(matches: Sequence[Dict[str, Any]], index: DbContentIndex) -> List[Dict[str, Any]]:
    schema = index.schema()
    columns_index = index.columns_index()
    lowered = {table.lower(): {column.lower() for column in columns} for table, columns in schema.items()}

    valid: List[Dict[str, Any]] = []
    for match in matches:
        table = _first(match.get("table"))
        column = _first(match.get("column"))
        match["table"], match["column"] = table, column

        if not table and column:
            table = columns_index.get(str(column).lower(), [None])[0]
            match["table"] = table
        if not table:
            continue

        table_lower = table.lower()
        column_lower = str(column).lower() if column else None

        if table_lower in lowered:
            if column_lower and column_lower not in lowered[table_lower]:
                # the column exists elsewhere: keep the evidence, fix the table
                for candidate in columns_index.get(column_lower, []):
                    if candidate.lower() != table_lower:
                        match["table"] = candidate
                        table_lower = candidate.lower()
                        break
        elif column_lower and column_lower in columns_index:
            match["table"] = columns_index[column_lower][0]
            table_lower = match["table"].lower()
        else:
            continue

        if table_lower not in lowered:
            continue
        if column_lower and column_lower not in lowered[table_lower]:
            continue
        valid.append(match)
    return valid
