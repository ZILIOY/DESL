#!/usr/bin/env python3
"""Per-question token and time accounting for a finished run (paper Table 12).

    python scripts/audit_tokens.py artifacts/<run_id> [--json]

Reads ``run.json`` (stage totals written by the pipeline) and the stage journals, and prints

* tokens per question and per call, split into input/output, per stage and in total;
* wall clock per stage and per question;
* the share of the total runtime spent in SQL translation.

Numbers include retries, which is what a deployment actually pays for.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any, Dict, List

STAGES = ("dse", "nssl", "interp", "sql", "direct")


def collect(run_dir: Path) -> Dict[str, Any]:
    manifest_path = run_dir / "run.json"
    if not manifest_path.exists():
        raise SystemExit(f"{manifest_path} not found - point at an artifact directory, not a stage file")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    stages = manifest.get("stages", {})
    rows: List[Dict[str, Any]] = []
    total_in = total_out = total_calls = 0
    total_seconds = 0.0
    for name in STAGES:
        stats = stages.get(name)
        if not stats:
            continue
        questions = stats.get("questions") or 1
        prompt_tokens = stats.get("prompt_tokens", 0)
        completion_tokens = stats.get("completion_tokens", 0)
        calls = stats.get("calls", 0) or 0
        seconds = stats.get("seconds", 0.0)
        rows.append(
            {
                "stage": name,
                "questions": stats.get("questions", 0),
                "failed": stats.get("failed", 0),
                "calls": calls,
                "in_per_q": round(prompt_tokens / questions, 1),
                "out_per_q": round(completion_tokens / questions, 1),
                "seconds_per_q": round(seconds / questions, 3),
                "seconds": round(seconds, 1),
            }
        )
        total_in += prompt_tokens
        total_out += completion_tokens
        total_calls += calls
        total_seconds += seconds
    questions = max((r["questions"] for r in rows), default=0) or 1
    sql_seconds = next((r["seconds"] for r in rows if r["stage"] == "sql"), 0.0)
    return {
        "run": manifest.get("run_id", run_dir.name),
        "stages": rows,
        "total": {
            "questions": questions,
            "calls": total_calls,
            "in_per_q": round(total_in / questions, 1),
            "out_per_q": round(total_out / questions, 1),
            "seconds_per_q": round(total_seconds / questions, 3),
            "seconds": round(total_seconds, 1),
            "sql_share": round(sql_seconds / total_seconds, 3) if total_seconds else 0.0,
        },
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("run_dir", help="artifact directory containing run.json")
    parser.add_argument("--json", action="store_true", help="emit JSON instead of a table")
    args = parser.parse_args()

    report = collect(Path(args.run_dir))
    if args.json:
        print(json.dumps(report, indent=2))
        return 0

    print(f"run {report['run']}\n")
    print(f"{'stage':8s} {'n':>6s} {'failed':>7s} {'calls':>7s} {'in/q':>9s} {'out/q':>9s} {'s/q':>7s}")
    for row in report["stages"]:
        print(
            f"{row['stage']:8s} {row['questions']:6d} {row['failed']:7d} {row['calls']:7d} "
            f"{row['in_per_q']:9.1f} {row['out_per_q']:9.1f} {row['seconds_per_q']:7.3f}"
        )
    total = report["total"]
    print(
        f"{'total':8s} {total['questions']:6d} {'':7s} {total['calls']:7d} "
        f"{total['in_per_q']:9.1f} {total['out_per_q']:9.1f} {total['seconds_per_q']:7.3f}"
    )
    print(f"\nSQL translation share of wall clock: {total['sql_share']:.1%}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
