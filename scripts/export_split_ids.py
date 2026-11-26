#!/usr/bin/env python3
"""Pin the exact question set of a completed run.

The Ambrosia test split is produced by a seeded shuffle over database files
(``utils/resplit_ambrosia.py``), so it depends on numpy's RNG and on the input ordering.
Regenerating it months later can silently yield a different subset -- which is exactly the
kind of drift that makes a paper row irreproducible.

This script extracts the *identity list* (database file + question) from a stage artifact
and writes it under ``splits/``; ``data.split_ids`` then filters a freshly
loaded dataset down to those questions, so every run works on the same rows.

    python scripts/export_split_ids.py artifacts/old/sql.json --name ambrosia_test
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from desl.io.records import iter_json_records, portable_uid


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("artifact", help="consolidated stage JSON or JSONL from a completed run")
    parser.add_argument("--name", required=True, help="output name, e.g. ambrosia_test")
    parser.add_argument("--out-dir", default="data/splits")
    parser.add_argument("--only", choices=["all", "ambig", "nonambig"], default="all")
    args = parser.parse_args()

    ids = []
    for record in iter_json_records(args.artifact):
        if args.only == "ambig" and not str(record.get("question_type", "")).lower().startswith("ambig"):
            continue
        if args.only == "nonambig" and str(record.get("question_type", "")).lower().startswith("ambig"):
            continue
        ids.append(portable_uid(record))

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    target = out_dir / f"{args.name}.txt"
    target.write_text("\n".join(ids) + "\n", encoding="utf-8")
    print(json.dumps({"written": str(target), "count": len(ids), "only": args.only}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
