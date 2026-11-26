"""Evaluation drivers.

The metric code is **not** reimplemented here: :mod:`desl.eval.protocol.evaluate_sql`
implements the execution-based protocol used in the paper, including timeouts,
de-duplication, category summaries and a console log.

Two conveniences are added on top:

* :func:`normalize_predictions` adapts this repository's stage-4 records (``candidates``)
  to the record shape the evaluator expects (``results[].sqls[].sql``), so one evaluator
  serves both freshly generated predictions and stored artifacts;
* :func:`schema_coverage` wraps the schema-coverage computation and writes its
  JSON next to the evaluation file.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, Optional

from .protocol.predictions import load_examples, standardize


def normalize_predictions(src: str | Path, dst: str | Path) -> Path:
    """Write an evaluator-ready copy of a consolidated prediction JSON file."""
    dst = Path(dst)
    standard = [standardize(record) for record in load_examples(src)]
    dst.parent.mkdir(parents=True, exist_ok=True)
    with dst.open("w", encoding="utf-8") as handle:
        json.dump({"results": standard}, handle, ensure_ascii=False)
    return dst


def evaluate(
    predictions_file: str | Path,
    dataset_type: str,
    output_dir: str | Path,
    *,
    verbose: bool = False,
    remove_duplicates: bool = False,
    benchmark_root: Optional[str] = None,
    no_schema_check: bool = False,
    normalize: bool = True,
) -> Path:
    """Run the evaluation protocol and return the path of the produced eval JSON."""
    from .protocol import evaluate_sql as evaluator

    predictions_file = Path(predictions_file)
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    if normalize:
        predictions_file = normalize_predictions(
            predictions_file, output_dir / f"{predictions_file.stem}__normalized.json"
        )

    argv = [
        "--predictions_file",
        str(predictions_file),
        "--dataset_type",
        dataset_type,
        "--output_dir",
        str(output_dir),
    ]
    if verbose:
        argv.append("--verbose")
    if remove_duplicates:
        argv.append("--remove_duplicates")
    if no_schema_check:
        argv.append("--no_schema_check")
    if benchmark_root:
        argv += ["--benchmark_root", str(benchmark_root)]

    return evaluator.main(argv)


def schema_coverage(
    eval_json: str | Path,
    dataset_type: str,
    output_dir: str | Path,
    *,
    ambig_only: bool = False,
) -> Dict[str, Any]:
    """Compute schema-grounding metrics and persist them next to the evaluation file."""
    from .protocol.schema_coverage import compute_schema_coverage, print_schema_summary

    summary, _ = compute_schema_coverage(str(eval_json), dataset_type=dataset_type, ambig_only=ambig_only)
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    target = output_dir / f"schema_coverage_{Path(eval_json).name}"
    target.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print_schema_summary(summary, title=f"Schema coverage ({dataset_type}, ambig_only={ambig_only})")
    return summary


def headline_metrics(eval_json: str | Path, *, subset: str = "Total") -> Dict[str, float]:
    """Return ``Ambig[subset]`` metrics with One/All Found as percentages."""
    payload = json.loads(Path(eval_json).read_text(encoding="utf-8"))
    metrics = payload["summary_metrics"]["Ambig"][subset]
    return {
        "one_found": round(metrics["one_found"] * 100, 2),
        "all_found": round(metrics["all_found"] * 100, 2),
        "recall": round(metrics["recall"], 4),
        "precision": round(metrics["precision"], 4),
        "f1": round(metrics["f1_score"], 4),
        "count": metrics["count"],
    }
