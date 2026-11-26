"""Output parsing and SQL clean-up.

Every stage receives free-form text and must recover JSON. Models occasionally wrap their
answer in fences, add prose or leave a trailing comma, so recovery is implemented once here
and used by all four stages.

``json_repair`` is the last resort: models occasionally emit trailing commas or single
quotes, and the paper's numbers were produced with that tolerance enabled.
"""

from __future__ import annotations

import ast
import json
import re
from typing import Any, Dict, List, Optional

try:  # pragma: no cover - dependency is declared, this keeps linting simple
    from json_repair import repair_json
except Exception:  # pragma: no cover
    repair_json = None  # type: ignore


_FENCED = re.compile(r"```(?:json|JSON)?\s*(.*?)\s*```", re.DOTALL)


def _largest_bracket_span(text: str, opening: str, closing: str) -> Optional[str]:
    start = text.find(opening)
    end = text.rfind(closing)
    if start == -1 or end == -1 or end <= start:
        return None
    return text[start : end + 1]


def extract_json_block(text: str, *, kind: str = "list") -> str:
    """Recover a JSON document from an LLM answer.

    ``kind`` is ``"list"`` for ``[...]`` answers (entities, links, SQL variants) or
    ``"dict"`` for ``{...}`` answers (interpretations).
    """
    if not text:
        return "" if kind == "list" else "{}"
    opening, closing = ("[", "]") if kind == "list" else ("{", "}")
    fenced = _FENCED.search(text)
    if fenced:
        inner = fenced.group(1).strip()
        if inner.startswith(opening):
            return inner
        span = _largest_bracket_span(inner, opening, closing)
        if span:
            return span
    span = _largest_bracket_span(text, opening, closing)
    return span or text.strip()


def parse_json(text: str, *, kind: str = "list") -> Any:
    """Parse an LLM answer into Python data, repairing common JSON damage."""
    block = extract_json_block(text, kind=kind)
    try:
        return json.loads(block)
    except Exception:
        pass
    try:
        data = ast.literal_eval(block)
        if isinstance(data, (list, dict)):
            return data
    except Exception:
        pass
    if repair_json is not None:
        try:
            return json.loads(repair_json(block))
        except Exception:
            pass
    return [] if kind == "list" else {}


# --------------------------------------------------------------------------- stage parsers
def parse_entities(text: str, question: str = "") -> List[Dict[str, Any]]:
    """Stage 1 answer -> ``[{entity, divergent_entities}]``, noise filtered out."""
    data = parse_json(text, kind="list")
    stop_terms = {
        "list",
        "show",
        "show me",
        "display",
        "table",
        "database",
        "query",
        "select",
        "find",
        "give me",
    }
    out: List[Dict[str, Any]] = []
    seen = set()
    if isinstance(data, list):
        for item in data:
            if not isinstance(item, dict) or not item.get("entity"):
                continue
            entity = str(item["entity"]).strip()
            lowered = entity.lower()
            if question and len(entity) > len(question) * 0.8 and len(question) > 10:
                continue  # a "span" nearly as long as the question is noise
            if lowered in stop_terms or entity in {".", ",", "?", "!"}:
                continue
            if entity in seen:
                continue
            seen.add(entity)
            divergent = item.get("divergent_entities", [])
            if isinstance(divergent, str):
                divergent = [divergent]
            out.append(
                {
                    "entity": entity,
                    "divergent_entities": [str(d).strip() for d in divergent if str(d).strip()],
                }
            )
    return out


def parse_links(text: str) -> List[Dict[str, Any]]:
    data = parse_json(text, kind="list")
    return [item for item in data if isinstance(item, dict)] if isinstance(data, list) else []


def parse_interpretations(text: str) -> List[Dict[str, str]]:
    """Stage 3 answer -> ``[{interpretation, note}]``."""
    data = parse_json(text, kind="dict")
    entries = data.get("interpretations") if isinstance(data, dict) else None
    if not isinstance(entries, list):
        return []
    out: List[Dict[str, str]] = []
    for item in entries:
        if isinstance(item, str):
            text_value, note = item, ""
        elif isinstance(item, dict):
            text_value = item.get("interpretation") or item.get("explanation") or ""
            note = item.get("note", "")
        else:
            continue
        text_value = str(text_value).strip()
        if text_value:
            out.append({"interpretation": text_value, "note": str(note)})
    return out


def parse_sql_variants(text: str) -> List[Dict[str, str]]:
    """Stage 4 answer -> ``[{sql, reason}]``, cleaned and de-duplicated."""
    data = parse_json(text, kind="list")
    variants: List[Dict[str, str]] = []
    seen = set()
    if not isinstance(data, list):
        return variants
    for item in data:
        if isinstance(item, dict):
            raw_sql = item.get("sql", "")
            reason = str(item.get("reason", ""))
        elif isinstance(item, str):
            raw_sql, reason = item, ""
        else:
            continue
        sql = clean_sql(raw_sql)
        if not sql:
            continue
        key = " ".join(sql.split())
        if key in seen:
            continue
        seen.add(key)
        variants.append({"sql": sql, "reason": reason})
    return variants


def parse_direct_sqls(text: str) -> List[str]:
    """Baseline answer -> plain SQL strings (the direct prompt lists them)."""
    data = parse_json(text, kind="list")
    sqls: List[str] = []
    if isinstance(data, list):
        for item in data:
            if isinstance(item, str):
                sqls.append(item)
            elif isinstance(item, dict) and item.get("sql"):
                sqls.append(str(item["sql"]))
    elif isinstance(data, dict):
        for key in ("sqls", "sql_predictions", "queries"):
            if key in data:
                return parse_direct_sqls(json.dumps(data[key]))
    return [clean_sql(sql) for sql in sqls if clean_sql(sql)]


# --------------------------------------------------------------------------- sql clean-up
def clean_sql(sql: str) -> str:
    """Strip fences, keep the first statement, collapse ``SELECT .`` and end with ``;``."""
    if not sql:
        return ""
    text = str(sql).replace("```sql", "").replace("```", "")
    if ";" in text:
        text = text.split(";")[0]
    text = re.sub(r"SELECT\s*\.", "SELECT ", text, flags=re.IGNORECASE)
    text = text.strip()
    return text + ";" if text else ""
