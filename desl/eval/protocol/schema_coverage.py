"""Benchmark preparation and evaluation utilities.

These modules implement the dataset construction (Ambrosia CSV parsing, AmbiQT synthetic
databases and schema dumps) and the execution-based evaluation protocol used in the paper.
They are kept close to the reference implementations so that reported numbers stay
comparable; everything above them in the package is a thin, typed facade.
"""
from __future__ import annotations

import re
import sqlite3
import sys
from collections import defaultdict
from contextlib import closing
from pathlib import Path
from typing import TextIO

from ...io.records import normalize_gold
from .predictions import load_examples, prediction_statements
from .sqlite_readonly import connect_read_only


# ============================================================
# SQL parsing (ported from eval_schema.py)
# ============================================================

SQL_KEYWORDS = {
    'select','from','where','join','on','and','or','order','group','by','limit','having',
    'union','distinct','as','not','in','null','is','except','intersect','all','cross','exists',
    'like','between','any','some','asc','desc','left','right','inner','outer','full','case',
    'when','then','else','end','count','sum','avg','min','max','cast','substr','upper','lower',
    'length','round','abs','coalesce','ifnull','nullif','offset','values','set','into','with'
}


def split_select_items(select_clause):
    """Split SELECT items on commas (ignore commas inside parentheses)"""
    items = []
    depth = 0
    cur = []
    for ch in select_clause:
        if ch == '(':
            depth += 1; cur.append(ch)
        elif ch == ')':
            depth -= 1; cur.append(ch)
        elif ch == ',' and depth == 0:
            items.append(''.join(cur)); cur = []
        else:
            cur.append(ch)
    if cur: items.append(''.join(cur))
    return [x.strip() for x in items if x.strip()]


def unwrap_func(expr):
    """avg(col) -> [col]; MAX(a,b) -> [a,b]; count(*) -> []"""
    expr = expr.strip()
    m = re.match(r'^(\w+)\s*\((.*)\)$', expr, re.S)
    if not m:
        return [expr]
    inner = m.group(2).strip()
    if inner == '*' or not inner:
        return []
    inner = re.sub(r'^DISTINCT\s+', '', inner, flags=re.I).strip()
    out = []
    for sub in split_select_items(inner):
        out.extend(unwrap_func(sub))
    return out


def strip_string_literals(sql):
    """Replace '...' and "..." literals with placeholders so they do not interfere with regexes"""
    out = []
    i, n = 0, len(sql)
    while i < n:
        ch = sql[i]
        if ch == "'":
            j = i + 1
            while j < n:
                if sql[j] == "'":
                    if j + 1 < n and sql[j+1] == "'": j += 2; continue
                    break
                j += 1
            out.append("'?'"); i = j + 1
        elif ch == '"':
            j = i + 1
            while j < n and sql[j] != '"': j += 1
            content = sql[i+1:j]
            if ' ' in content: out.append("'?'")
            else: out.append(sql[i:j+1])
            i = j + 1
        else:
            out.append(ch); i += 1
    return "".join(out)


def split_union_sql(sql):
    parts = re.split(r'\b(UNION(?:\s+ALL)?|INTERSECT|EXCEPT)\b', sql, flags=re.I)
    return [p.strip() for i, p in enumerate(parts) if i % 2 == 0 and p.strip()]


def build_alias_map(sql):
    alias_map = {}
    for m in re.finditer(r'\b(?:FROM|JOIN)\s+"?(\w+)"?\s+(?:AS\s+)?(\w+)', sql, re.I):
        tbl, alias = m.group(1).lower(), m.group(2).lower()
        if alias not in SQL_KEYWORDS: alias_map[alias] = tbl
    for m in re.finditer(r'\b(?:FROM|JOIN)\s+"?(\w+)"?(?:\s+|$)', sql, re.I):
        tbl = m.group(1).lower()
        if tbl not in alias_map.values(): alias_map[tbl] = tbl
    return alias_map


def extract_tables(sql_fragment):
    alias_map = build_alias_map(sql_fragment)
    tables = set()
    for m in re.finditer(r'\b(?:FROM|JOIN)\s+"?(\w+)"?', sql_fragment, re.I):
        raw = m.group(1).lower()
        tables.add(alias_map.get(raw, raw))
    return tables


def extract_cols(sql_fragment):
    alias_map = build_alias_map(sql_fragment)
    skip = SQL_KEYWORDS | {'all','cross','exists','like','between','any','some'}
    cols = set()
    for m in re.finditer(r'([a-zA-Z_]\w*)\.(\w+)', sql_fragment):
        alias, col = m.group(1).lower(), m.group(2).lower()
        if alias not in skip:
            cols.add((alias_map.get(alias, alias), col))

    sel = re.search(r'SELECT\s+(.*?)\s+FROM', sql_fragment, re.I | re.S)
    if sel:
        tables = extract_tables(sql_fragment)
        for part in split_select_items(sel.group(1)):
            part = part.strip().split(' AS ')[0].strip()
            part = re.sub(r'^DISTINCT\s+', '', part, flags=re.I)
            if part == '*': continue
            for tok in unwrap_func(part):
                if '.' in tok or '(' in tok or tok == '*': continue
                if re.match(r'^["\']?\w+["\']?$', tok):
                    bare = tok.lower().strip('"\'')
                    if len(tables) == 1: cols.add((list(tables)[0], bare))
    return cols


def extract_clause_cols(sql_fragment, tables, db_cols):
    """Extract bare columns from WHERE/ORDER BY/GROUP BY/HAVING (validated against the DB schema)"""
    cols = set()
    if not db_cols: return cols
    for m in re.finditer(
            r'\b(?:WHERE|ORDER\s+BY|GROUP\s+BY|HAVING)\b(.*?)'
            r'(?=\b(?:WHERE|ORDER\s+BY|GROUP\s+BY|HAVING|LIMIT|UNION|INTERSECT|EXCEPT)\b|$)',
            sql_fragment, re.I | re.S):
        clause = m.group(1)
        for tok in re.findall(r'[a-zA-Z_]\w*', clause):
            low = tok.lower()
            if low in SQL_KEYWORDS or low in tables: continue
            for tbl in tables:
                if tbl in db_cols and low in db_cols[tbl]:
                    cols.add((tbl, low))
    return cols


def load_db_cols(db_path: str | Path) -> dict[str, set[str]] | None:
    """Read the column names of each user table without opening the DB for writes."""
    if not db_path:
        return None
    try:
        with closing(connect_read_only(db_path, allow_table_info=True)) as conn:
            schema = {}
            for (table,) in conn.execute("SELECT name FROM sqlite_master WHERE type='table'"):
                if table.startswith('sqlite_'):
                    continue
                quoted = table.replace('"', '""')
                schema[table.lower()] = {row[1].lower() for row in conn.execute(f'PRAGMA table_info("{quoted}")')}
            return schema
    except sqlite3.DatabaseError:
        return None


def extract_schema_from_sql(sql, db_cols=None, conservative=False):
    """Extract (tables, {(tbl, col)}) from one SQL statement"""
    sql = strip_string_literals(sql)
    fragments = split_union_sql(sql)
    all_tables, all_cols = set(), set()
    for frag in fragments:
        t = extract_tables(frag)
        c = extract_cols(frag)
        if db_cols:
            c.update(extract_clause_cols(frag, t, db_cols))
        all_tables.update(t); all_cols.update(c)
        if conservative and len(t) > 1:
            # Conservative mode: assign all bare columns in a multi-table query to every table
            sel = re.search(r'SELECT\s+(.*?)\s+FROM', frag, re.I | re.S)
            if sel:
                for part in split_select_items(sel.group(1)):
                    part = part.strip().split(' AS ')[0].strip()
                    part = re.sub(r'^DISTINCT\s+', '', part, flags=re.I)
                    if part == '*': continue
                    for tok in unwrap_func(part):
                        if '.' in tok or '(' in tok or tok == '*': continue
                        if re.match(r'^["\']?\w+["\']?$', tok):
                            for tbl in t: all_cols.add((tbl, tok.lower().strip('"\'')))
    return all_tables, all_cols


def extract_gold_schema(sql, db_path, db_cols=None):
    """gold SQL -> schema (exact entity mapping plus PRAGMA fallback)"""
    if db_cols is None:
        db_cols = load_db_cols(db_path)
    tables, cols = extract_schema_from_sql(sql, db_cols=db_cols)
    # PRAGMA fallback: look up unmapped bare columns in the DB schema
    clean = strip_string_literals(sql)
    bare_unresolved = set()
    sel = re.search(r'SELECT\s+(.*?)\s+FROM', clean, re.I | re.S)
    if sel:
        for part in split_select_items(sel.group(1)):
            part = part.strip().split(' AS ')[0].strip()
            part = re.sub(r'^DISTINCT\s+', '', part, flags=re.I)
            if part == '*': continue
            for tok in unwrap_func(part):
                if '.' in tok or '(' in tok or tok == '*': continue
                if re.match(r'^["\']?\w+["\']?$', tok):
                    c = tok.lower().strip('"\'')
                    if not any(p[1] == c for p in cols):
                        bare_unresolved.add(c)
    if bare_unresolved and db_cols:
        for tbl in tables:
            if tbl in db_cols:
                for c in bare_unresolved:
                    if c in db_cols[tbl]: cols.add((tbl, c))
    return tables, cols


def extract_link_schema(item):
    """Extract (tables, cols) from matched_schema/links"""
    tables, cols = set(), set()
    links = item.get("links", item.get("matched_schema_links", []))
    if not isinstance(links, list): return tables, cols
    for li in links:
        if not isinstance(li, dict): continue
        ms = li.get("matched_schema", li.get("matched_schema_links", []))
        if isinstance(ms, list):
            for m in ms:
                tbl = (m.get("table") or "").lower()
                col = (m.get("column") or "").lower()
                if tbl: tables.add(tbl)
                if tbl and col: cols.add((tbl, col))
        else:
            tbl = (li.get("table") or "").lower()
            col = (li.get("column") or "").lower()
            if tbl: tables.add(tbl)
            if tbl and col: cols.add((tbl, col))
    return tables, cols


def extract_pred_schema(item):
    """Extract (tables, cols) from the predicted SQL"""
    pred_sqls = []
    dedup = item.get("evaluation", {}).get("deduplicated_preds", [])
    if isinstance(dedup, list): pred_sqls.extend(s for s in dedup if isinstance(s, str))
    pred_sqls.extend(prediction_statements(item))
    if item.get("results") is not None and item.get("sql_predictions") is not None:
        # Coverage has always included both sources when both are present.
        pred_sqls.extend(prediction_statements({"sql_predictions": item["sql_predictions"]}))
    seen = set(); unique_preds = []
    for s in pred_sqls:
        if s and s not in seen: seen.add(s); unique_preds.append(s)

    all_tables, all_cols = set(), set()
    for sql in unique_preds:
        t, c = extract_schema_from_sql(sql, conservative=True)
        all_tables.update(t); all_cols.update(c)
    return all_tables, all_cols


def compute_coverage(gold_tables, gold_cols, pred_tables, pred_cols):
    tr = len([t for t in gold_tables if t in pred_tables or any(p[0]==t for p in pred_cols)]) / len(gold_tables) if gold_tables else 0.0
    tp = len([t for t in pred_tables if t in gold_tables or any(p[0]==t for p in gold_cols)]) / len(pred_tables) if pred_tables else 0.0
    cr = len(gold_cols & pred_cols) / len(gold_cols) if gold_cols else 0.0
    cp = len(gold_cols & pred_cols) / len(pred_cols) if pred_cols else 0.0
    return tr, tp, cr, cp


def f1_val(r, p):
    return round(2 * r * p / (r + p), 4) if r + p > 0 else 0.0


# ============================================================
# Main entry point: evaluate schema coverage for one eval JSON file
# ============================================================

def compute_schema_coverage(eval_json_path, dataset_type="ambrosia", ambig_only=False):
    """
    Input: path to an eval JSON file
    Output: (summary_dict, per_item_list)
      summary: {ambig_type/subtype/total: {recall, prec, f1, all_found, ...}}
      per_item: [{question, ambig_type, gold_schema, link_schema, pred_schema, coverage, missing, ...}]
    """
    results = load_examples(eval_json_path)

    stats = defaultdict(lambda: {
        "gold_t":0,"gold_c":0,"link_t_hit":0,"link_t_pred":0,"link_c_hit":0,"link_c_pred":0,
        "link_t_all":0,"link_c_all":0,"final_t_hit":0,"final_t_pred":0,"final_c_hit":0,"final_c_pred":0,
        "final_t_all":0,"final_c_all":0,"count":0
    })
    per_item = []
    db_cols_cache = {}

    for item in results:
        if ambig_only:
            qt = str(item.get("question_type", "")).lower()
            if qt == "unambig": continue

        golds = normalize_gold(item)
        db = item.get("db_file", "")
        q = (item.get("question") or "")[:150]
        ambig_type = str(item.get("ambig_type", "unknown")).lower()
        if not golds: continue

        if db not in db_cols_cache:
            db_cols_cache[db] = load_db_cols(db)
        db_cols = db_cols_cache[db]

        # Gold
        gold_t, gold_c = set(), set()
        for g in golds:
            gt, gc = extract_gold_schema(g, db, db_cols)
            gold_t.update(gt); gold_c.update(gc)
        if not gold_t and not gold_c: continue

        # Link
        link_t, link_c = extract_link_schema(item)

        # Pred
        pred_t, pred_c = extract_pred_schema(item)

        # Coverage
        lt_r, lt_p, lc_r, lc_p = compute_coverage(gold_t, gold_c, link_t, link_c)
        ft_r, ft_p, fc_r, fc_p = compute_coverage(gold_t, gold_c, pred_t, pred_c)

        for sk in [ambig_type, "__total__"]:
            s = stats[sk]
            s["gold_t"] += len(gold_t); s["gold_c"] += len(gold_c)
            s["link_t_hit"] += int(lt_r * len(gold_t)) if gold_t else 0
            s["link_t_pred"] += len(link_t)
            s["link_c_hit"] += int(lc_r * len(gold_c)) if gold_c else 0
            s["link_c_pred"] += len(link_c)
            s["final_t_hit"] += int(ft_r * len(gold_t)) if gold_t else 0
            s["final_t_pred"] += len(pred_t)
            s["final_c_hit"] += int(fc_r * len(gold_c)) if gold_c else 0
            s["final_c_pred"] += len(pred_c)
            s["link_t_all"] += 1 if lt_r >= 1.0 else 0
            s["link_c_all"] += 1 if lc_r >= 1.0 else 0
            s["final_t_all"] += 1 if ft_r >= 1.0 else 0
            s["final_c_all"] += 1 if fc_r >= 1.0 else 0
            s["count"] += 1

        per_item.append({
            "question": q, "ambig_type": ambig_type,
            "gold_schema": {"tables": sorted(gold_t), "cols": sorted([[t,c] for t,c in gold_c])},
            "link_schema": {"tables": sorted(link_t), "cols": sorted([[t,c] for t,c in link_c])},
            "pred_schema": {"tables": sorted(pred_t), "cols": sorted([[t,c] for t,c in pred_c])},
            "coverage": {
                "link_table_recall": round(lt_r,4), "link_table_prec": round(lt_p,4),
                "link_col_recall": round(lc_r,4), "link_col_prec": round(lc_p,4),
                "final_table_recall": round(ft_r,4), "final_table_prec": round(ft_p,4),
                "final_col_recall": round(fc_r,4), "final_col_prec": round(fc_p,4),
            },
            "missing_cols": {
                "vs_link": sorted([[t,c] for t,c in (gold_c - link_c)]),
                "vs_final": sorted([[t,c] for t,c in (gold_c - pred_c)]),
            }
        })

    summary = {}
    for k, s in stats.items():
        def r(hit, gold): return round(hit*100/gold, 2) if gold else 0.0
        def p(hit, pred): return round(hit*100/pred, 2) if pred else 0.0
        summary[k] = {
            "count": s["count"], "gold_tables": s["gold_t"], "gold_col_pairs": s["gold_c"],
            "link_table_recall": r(s["link_t_hit"], s["gold_t"]),
            "link_table_prec": p(s["link_t_hit"], s["link_t_pred"]),
            "link_table_f1": f1_val(r(s["link_t_hit"],s["gold_t"])/100, p(s["link_t_hit"],s["link_t_pred"])/100)*100,
            "link_col_recall": r(s["link_c_hit"], s["gold_c"]),
            "link_col_prec": p(s["link_c_hit"], s["link_c_pred"]),
            "link_col_f1": f1_val(r(s["link_c_hit"],s["gold_c"])/100, p(s["link_c_hit"],s["link_c_pred"])/100)*100,
            "link_col_all_found": round(s["link_c_all"]*100/s["count"],2) if s["count"] else 0.0,
            "final_table_recall": r(s["final_t_hit"], s["gold_t"]),
            "final_table_prec": p(s["final_t_hit"], s["final_t_pred"]),
            "final_table_f1": f1_val(r(s["final_t_hit"],s["gold_t"])/100, p(s["final_t_hit"],s["final_t_pred"])/100)*100,
            "final_col_recall": r(s["final_c_hit"], s["gold_c"]),
            "final_col_prec": p(s["final_c_hit"], s["final_c_pred"]),
            "final_col_f1": f1_val(r(s["final_c_hit"],s["gold_c"])/100, p(s["final_c_hit"],s["final_c_pred"])/100)*100,
            "final_col_all_found": round(s["final_c_all"]*100/s["count"],2) if s["count"] else 0.0,
        }

    return summary, per_item


def print_schema_summary(summary, title=""):
    """Print the schema coverage summary table"""
    if not summary: return
    print()
    print("=" * 80)
    print("Schema Coverage: %s" % title)
    print("=" * 80)
    subtypes = sorted([k for k in summary if k != "__total__"])
    total = summary.get("__total__", {})
    print("%-15s %6s | %8s %8s %8s %8s | %8s %8s %8s %8s" % (
        "Subtype", "Count", "Link_R", "Link_P", "LC_all", "",
        "Final_R", "Final_P", "FC_all", ""))
    print("-" * 100)
    for sk in subtypes:
        s = summary[sk]
        print("%-15s %6d | %7.1f%% %7.1f%% %7.1f%% %7s | %7.1f%% %7.1f%% %7.1f%% %7s" % (
            sk, s["count"],
            s["link_col_recall"], s["link_col_prec"], s["link_col_all_found"], "",
            s["final_col_recall"], s["final_col_prec"], s["final_col_all_found"], ""))
    print("-" * 100)
    if total:
        print("%-15s %6d | %7.1f%% %7.1f%% %7.1f%% %7s | %7.1f%% %7.1f%% %7.1f%% %7s" % (
            "TOTAL", total["count"],
            total["link_col_recall"], total["link_col_prec"], total["link_col_all_found"], "",
            total["final_col_recall"], total["final_col_prec"], total["final_col_all_found"], ""))
    print()


class Tee:
    """Mirror stdout to a UTF-8 log without taking ownership of stdout."""

    def __init__(self, filepath: str | Path, mode: str = "w") -> None:
        self.file = open(filepath, mode, encoding="utf-8")
        self.stdout: TextIO = sys.stdout

    def write(self, data: str) -> int:
        """Write text to both streams."""
        self.stdout.write(data)
        return self.file.write(data)

    def flush(self) -> None:
        """Flush both streams."""
        self.stdout.flush()
        self.file.flush()

    def close(self) -> None:
        """Close only the log file."""
        self.file.close()
