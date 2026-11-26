"""Benchmark preparation and evaluation utilities.

These modules implement the dataset construction (Ambrosia CSV parsing, AmbiQT synthetic
databases and schema dumps) and the execution-based evaluation protocol used in the paper.
They are kept close to the reference implementations so that reported numbers stay
comparable; everything above them in the package is a thin, typed facade.
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import multiprocessing
import os
import sqlite3
import sys
from collections import defaultdict
from collections.abc import Sequence
from contextlib import closing, redirect_stdout
from pathlib import Path
from queue import Empty
from tempfile import TemporaryDirectory
from typing import Any, List, Tuple

from tqdm import tqdm

from ...io.records import normalize_gold
from .metrics import evaluate_predicted_statements
from .predictions import load_examples, prediction_statements
from .schema_coverage import Tee, compute_schema_coverage, print_schema_summary
from .sqlite_readonly import connect_read_only


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    """Parse protocol command-line options."""
    parser = argparse.ArgumentParser(description="Evaluate SQL execution accuracy (Serial Mode with Dashboard UI)")
    parser.add_argument("--predictions_file", type=str, required=True, help="Path to the results JSON file")
    parser.add_argument("--dataset_type", type=str, choices=["ambrosia", "ambiqt"], required=True)
    parser.add_argument("--output_dir", type=str, default="outputs/evaluation_results")
    parser.add_argument("--remove_duplicates", action="store_true", help="Remove duplicate SQL predictions")
    parser.add_argument("--verbose", action="store_true", help="Print verbose error messages")
    parser.add_argument("--benchmark_root", type=str, default="data/AmbiQT/benchmark", help="Root directory of AmbiQT benchmark scripts")
    parser.add_argument("--no_schema_check", action="store_true", help="Skip schema coverage evaluation")
    return parser.parse_args(argv)

# ==================================================================================
# Process-level timeout control & persistent dashboard UI (core anti-hang logic)
# ==================================================================================

def _execute_sql_worker(db_path: str, sql: str, queue: multiprocessing.Queue) -> None:
    try:
        with closing(connect_read_only(db_path)) as conn:
            queue.put(("success", tuple(conn.execute(sql).fetchall())))
    except sqlite3.Error as error:
        queue.put(("error", str(error)))


def _eval_worker(db_file, pred_statements, gold_queries, verbose, queue):
    try:
        metrics = evaluate_predicted_statements(
            db_file, pred_statements, gold_queries,
            remove_duplicates_predictions=False, verbose=verbose
        )
        queue.put(("success", metrics))
    except Exception as error:
        queue.put(("error", str(error)))


def _run_worker(target, worker_args, timeout: int, pbar, label: str) -> tuple[str, Any]:
    queue = multiprocessing.Queue()
    worker = multiprocessing.Process(target=target, args=(*worker_args, queue))
    try:
        worker.start()
        for remaining in range(timeout, 0, -1):
            if pbar is not None:
                pbar.set_postfix_str(f"[{label:^9}] Kill countdown: {remaining:^5}s")
            try:
                return queue.get(timeout=1)
            except Empty:
                if not worker.is_alive():
                    return "error", f"{label} worker exited without returning a result"
        if pbar is not None:
            pbar.set_postfix_str(f"[{label:^9}] Timeout Killed!")
        return "timeout", None
    finally:
        if worker.pid is not None:
            worker.join(timeout=0.1)
            if worker.is_alive():
                worker.terminate()
                worker.join(timeout=1)
            if worker.is_alive():
                worker.kill()
                worker.join()
        worker.close()
        queue.close()


def get_sql_execution_result(
    db_path: str, sql: str, timeout: int = 120, pbar=None,
    sql_idx: int = 1, total_sqls: int = 1,
) -> Tuple[str, Any]:
    """Execute one candidate in a separate process with a fixed time limit."""
    status, payload = _run_worker(
        _execute_sql_worker, (db_path, sql), timeout, pbar, f"SQL {sql_idx}/{total_sqls}"
    )
    return status, payload if status == "success" else None


def safe_evaluate(db_file, pred_statements, gold_queries, verbose, timeout=60, pbar=None):
    """Compute per-question metrics in a time-bounded worker."""
    status, payload = _run_worker(
        _eval_worker, (db_file, pred_statements, gold_queries, verbose), timeout, pbar, "Metrics"
    )
    if status == "timeout":
        return {"error": "Evaluation timeout"}
    if status == "error":
        return {"error": payload}
    return payload

def detect_timeout_sqls(db_path: str, sql_list: List[str], pbar=None) -> List[str]:
    timeout_sqls = []
    unique_sqls = list(set(sql_list))
    total_sqls = len(unique_sqls)

    # Pass the current index and the total count
    for idx, sql in enumerate(unique_sqls, start=1):
        status, _ = get_sql_execution_result(db_path, sql, pbar=pbar, sql_idx=idx, total_sqls=total_sqls)
        if status == "timeout": timeout_sqls.append(sql)
    return timeout_sqls

def deduplicate_by_execution(db_path: str, sql_list: List[str], pbar=None) -> Tuple[List[str], List[str]]:
    unique_sqls = []
    timeout_sqls = []
    seen_results = set()
    sql_list_unique_text = list(set(sql_list))
    total_sqls = len(sql_list_unique_text)

    # Pass the current index and the total count
    for idx, sql in enumerate(sql_list_unique_text, start=1):
        status, res = get_sql_execution_result(db_path, sql, timeout=15, pbar=pbar, sql_idx=idx, total_sqls=total_sqls)
        if status == "timeout":
            timeout_sqls.append(sql)
            continue
        if status == "error": continue
        if res not in seen_results:
            seen_results.add(res)
            unique_sqls.append(sql)
    return unique_sqls, timeout_sqls

def calculate_aggregate_stats(metrics_list):
    if not metrics_list:
        return {"count": 0, "recall": 0.0, "precision": 0.0, "f1_score": 0.0, "one_found": 0.0, "all_found": 0.0}
    N = len(metrics_list)
    agg = {}
    keys = ['recall', 'precision', 'f1_score', 'one_found', 'all_found']
    for k in keys:
        values = [m.get(k, 0.0) for m in metrics_list if isinstance(m, dict)]
        agg[k] = sum(values) / len(values) if values else 0.0
        if k in ['one_found', 'all_found']:
            agg[f"{k}_count"] = int(round(sum(values))) if values else 0
    agg['count'] = N
    return agg


# ==================================================================================
# AmbiQT Metadata Restoration
# ==================================================================================
def restore_ambiqt_metadata(examples, benchmark_root):
    print("\n" + "-" * 80)
    print("Restoring AmbiQT metadata from benchmark files...")

    lookup = defaultdict(dict)
    subdirs = ["col-synonyms", "tbl-synonyms", "tbl-split", "tbl-agg"]
    splits = ["train", "validation", "test"]
    loaded_count = 0

    for sub in subdirs:
        for split in splits:
            fpath = os.path.join(benchmark_root, sub, f"{split}.json")
            if os.path.exists(fpath):
                try:
                    with open(fpath, 'r', encoding='utf-8') as f:
                        data = json.load(f)
                    for item in data:
                        q = item.get("question") or item.get("orig_query")
                        if q:
                            lookup[q.strip()][sub] = item
                    loaded_count += len(data)
                except Exception:
                    pass

    print(f"Loaded metadata for {len(lookup)} unique questions (with sub-task variants).")

    restored_count = 0
    for ex in examples:
        q = ex.get("question", "").strip()
        db_file = ex.get("db_file", "")

        if q in lookup:
            candidates = lookup[q]
            chosen_meta = None

            if "_column_" in db_file and "col-synonyms" in candidates:
                chosen_meta = candidates["col-synonyms"]
            elif "_table_" in db_file and "tbl-synonyms" in candidates:
                chosen_meta = candidates["tbl-synonyms"]
            elif "_split_" in db_file and "tbl-split" in candidates:
                chosen_meta = candidates["tbl-split"]
            elif "_agg_" in db_file and "tbl-agg" in candidates:
                chosen_meta = candidates["tbl-agg"]
            else:
                if "extra_map" in ex and "col-synonyms" in candidates:
                     chosen_meta = candidates["col-synonyms"]
                elif "extra_table_map" in ex and "tbl-synonyms" in candidates:
                     chosen_meta = candidates["tbl-synonyms"]
                else:
                    chosen_meta = list(candidates.values())[0]

            if chosen_meta:
                for k, v in chosen_meta.items():
                    if k not in ex:
                        ex[k] = v
                if "orig_query" not in ex and "question" in ex:
                    ex["orig_query"] = ex["question"]
                if "db_id" not in ex and "db_id" in chosen_meta:
                    ex["db_id"] = chosen_meta["db_id"]
                restored_count += 1

    print(f"Successfully restored metadata for {restored_count}/{len(examples)} examples.")
    print("-" * 80)
    return examples

# ==================================================================================
# AmbiQT Official Evaluation Integration
# ==================================================================================
def run_ambiqt_official_logic(examples, benchmark_root="data/AmbiQT/benchmark", output_dir="outputs", poison_sqls=None):
    if poison_sqls is None:
        poison_sqls = set()

    print(f"\n{'='*80}")
    print(f"{'AmbiQT Official Logic Evaluation':^80}")
    print(f"{'='*80}\n")

    truth_lookup = defaultdict(dict)
    subtasks = ["col-synonyms", "tbl-synonyms", "tbl-split", "tbl-agg"]

    print("Building Ground Truth Lookup from Official Benchmark Files...")
    for task in subtasks:
        task_dir = os.path.join(benchmark_root, task)
        if not os.path.exists(task_dir): continue

        for fname in ["train.json", "validation.json", "test.json", "dev.json"]:
            fpath = os.path.join(task_dir, fname)
            if os.path.exists(fpath):
                try:
                    with open(fpath, 'r') as f:
                        data = json.load(f)
                    for entry in data:
                        q_key = entry["question"].strip()
                        db_key = entry["db_id"].strip()
                        truth_lookup[(q_key, db_key)][task] = {
                            "task": task,
                            "metadata": entry
                        }
                except Exception:
                    pass

    print(f"Loaded ground truth entries for {len(truth_lookup)} unique (Q, DB) pairs.")

    spider_pk_map = {}
    possible_spider_paths = [
        os.path.join(os.path.dirname(benchmark_root.rstrip("/")), "spider/tables.json"),
        "data/AmbiQT/spider/tables.json", "data/spider/tables.json",
    ]
    spider_tables_path = next((p for p in possible_spider_paths if os.path.exists(p)), None)
    if spider_tables_path:
        try:
            with open(spider_tables_path, 'r') as f:
                spider_data = json.load(f)
            for db in spider_data: spider_pk_map[db['db_id']] = db
        except: pass

    grouped_data = defaultdict(list)
    matched_count = 0
    missing_count = 0

    for ex in examples:
        flat_sqls = [
            "SELECT 'timeout_skipped_by_eval1'" if sql in poison_sqls else sql
            for sql in prediction_statements(ex)
        ]

        if not flat_sqls: flat_sqls = ["SELECT 'no_prediction'"]

        q_key = ex.get("question", "").strip()
        db_key = ex.get("db_id", "").strip()

        candidates = truth_lookup.get((q_key, db_key))
        if candidates:
            matched_count += 1
            db_file_path = ex.get("db_file", "")
            target_task = None

            if "_column_" in db_file_path: target_task = "col-synonyms"
            elif "_table_" in db_file_path: target_task = "tbl-synonyms"
            elif "_split_" in db_file_path: target_task = "tbl-split"
            elif "_agg_" in db_file_path: target_task = "tbl-agg"

            truth_entry = candidates.get(target_task) or next(iter(candidates.values()))

            task = truth_entry["task"]
            official_meta = truth_entry["metadata"].copy()

            official_meta["t2s_outs"] = flat_sqls
            if "orig_query" not in official_meta:
                official_meta["orig_query"] = official_meta["question"]

            if task == "tbl-split" and "primary_key" not in official_meta:
                base_db_id = db_key.split("_split_")[0]
                if base_db_id in spider_pk_map: official_meta["primary_key"] = []
                else: official_meta["primary_key"] = []

            grouped_data[task].append(official_meta)
        else:
            missing_count += 1

    print(f"Prediction Matching: {matched_count} matched, {missing_count} missing.")

    for sub_key, data in grouped_data.items():
        count = len(data)
        if count == 0: continue

        print(f"\n>>> Running Official Eval for: {sub_key} (Count: {count})")

        script_path = os.path.join(benchmark_root, sub_key, "evaluate.py")
        if not os.path.exists(script_path):
            print(f"[Error] Evaluation script not found at {script_path}")
            continue

        try:
            with TemporaryDirectory(dir=output_dir) as temp_dir:
                temp_path = Path(temp_dir) / f"temp_eval_{sub_key}.json"
                temp_path.write_text(json.dumps(data), encoding="utf-8")

                spec = importlib.util.spec_from_file_location("eval_module", script_path)
                module = importlib.util.module_from_spec(spec)

                script_dir = os.path.dirname(script_path)
                added = script_dir not in sys.path
                if added:
                    sys.path.insert(0, script_dir)
                try:
                    spec.loader.exec_module(module)
                    database_dir = Path(benchmark_root).parent / "db-content" / "database"
                    if database_dir.is_dir():
                        module.DB_DIR = str(database_dir)
                    if spider_tables_path:
                        module.TABLE_PATH = spider_tables_path
                    _run_official_evaluator(module, str(temp_path))
                finally:
                    if added:
                        sys.path.remove(script_dir)
        except Exception as e:
            print(f"[Error] Failed to run official eval for {sub_key}: {e}")

    print(f"\n{'='*80}")


class _ReadOnlySQLite:
    def __init__(self, *, allow_table_info: bool = False):
        self.allow_table_info = allow_table_info

    def connect(self, database: str | Path) -> sqlite3.Connection:
        return connect_read_only(database, allow_table_info=self.allow_table_info)

    def __getattr__(self, name: str) -> Any:
        return getattr(sqlite3, name)


def _run_official_evaluator(module, temp_file_path: str) -> None:
    # The upstream evaluator executes SQL after its own rewrites. Guard its SQLite
    # connections as well as those in the standard metric, without changing its scoring.
    module.sqlite3 = _ReadOnlySQLite()
    get_schema = getattr(module, "get_schema", None)
    schema_globals = getattr(get_schema, "__globals__", {})
    schema_sqlite = schema_globals.get("sqlite3")
    if schema_sqlite is sqlite3:
        schema_globals["sqlite3"] = _ReadOnlySQLite(allow_table_info=True)
    try:
        module.evaluate_all(temp_file_path, pred_key="t2s_outs", k=10)
    finally:
        if schema_sqlite is sqlite3:
            schema_globals["sqlite3"] = schema_sqlite


def main(argv: Sequence[str] | None = None) -> Path:
    """Run the benchmark protocol and return its categorized output path."""
    args = parse_args(argv)
    log_dir = Path(args.output_dir)
    log_dir.mkdir(parents=True, exist_ok=True)
    log_path = log_dir / f"eval_{Path(args.predictions_file).stem}.log"
    with closing(Tee(log_path)) as tee, redirect_stdout(tee):
        return _evaluate(args)


def _evaluate(args: argparse.Namespace) -> Path:
    examples = load_examples(args.predictions_file)
    print(f"Loaded {len(examples)} examples.")

    stats_collector = defaultdict(lambda: defaultdict(list))
    evaluation_results = []
    timeout_log = []

    print("\n" + "-" * 80)
    print("Running Standard Evaluation (Serial Mode with UI)...")
    print("-" * 80)

    # Main loop with a tqdm progress bar
    pbar = tqdm(examples, desc="Evaluating SQLs", dynamic_ncols=True)
    for index, example in enumerate(pbar, start=1):
        db_file = example.get("db_file")
        question = example.get("question")
        label = f"Record {index} ({question!r})"
        if not isinstance(db_file, str) or not db_file or not Path(db_file).is_file():
            raise ValueError(f"{label}: SQLite database file does not exist: {db_file!r}")

        gold = example.get("gold_queries")
        if isinstance(gold, list) and any(not isinstance(query, str) or not query.strip() for query in gold):
            raise ValueError(f"{label}: gold_queries must contain non-empty SQL strings")
        gold_queries = gold if isinstance(gold, list) else normalize_gold(example)
        if not gold_queries:
            raise ValueError(f"{label}: no gold SQL queries")

        q_type = str(example.get("question_type", "ambig")).lower()
        main_key = "Unambig" if "unambig" in q_type else "Ambig"

        sub_key = str(example.get("ambig_type", "Unknown")).capitalize()
        if not sub_key: sub_key = "Unknown"

        if "Scope" in sub_key: sub_key = "Scope"
        elif example.get("extra_table_map"): sub_key = "Table"
        elif example.get("extra_map"): sub_key = "Column"
        elif example.get("split_map"): sub_key = "Split"
        elif example.get("new_table_name"): sub_key = "Agg"

        raw_pred_sqls = prediction_statements(example)
        timeout_sqls = []
        if args.dataset_type == "ambiqt":
            timeout_sqls = detect_timeout_sqls(db_file, raw_pred_sqls, pbar=pbar)
            pred_statements = [s for s in set(raw_pred_sqls) if s not in timeout_sqls]
        else:
            pred_statements, timeout_sqls = deduplicate_by_execution(db_file, raw_pred_sqls, pbar=pbar)

        if timeout_sqls:
            timeout_info = {
                "question": question,
                "db_file": db_file.rsplit('/')[-1] if db_file else "unknown",
                "db_size_mb": round(os.path.getsize(db_file)/1024/1024, 2) if db_file and os.path.exists(db_file) else 0,
                "timeout_sqls": timeout_sqls
            }
            timeout_log.append(timeout_info)

        metrics = {k: 0.0 for k in ['recall', 'precision', 'f1_score', 'one_found', 'all_found']}
        evaluation = {"metrics": metrics, "deduplicated_preds": pred_statements}
        res = safe_evaluate(db_file, pred_statements, gold_queries, args.verbose, timeout=60, pbar=pbar)
        if "error" in res:
            evaluation["error"] = res["error"]
            tqdm.write(f"{label}: evaluation failed: {res['error']}")
        elif pred_statements:
            metrics = evaluation["metrics"] = res

        evaluation_results.append({**example, "evaluation": evaluation})
        stats_collector[main_key][sub_key].append(metrics)
        stats_collector[main_key]["Total"].append(metrics)
        stats_collector["Grand Total"]["All"].append(metrics)

    # Clear the UI after the loop
    pbar.set_postfix_str("Done.")

    # Aggregate statistics
    if args.dataset_type == "ambrosia": sub_categories = ["Scope", "Attachment", "Vague"]
    elif args.dataset_type == "ambiqt": sub_categories = ["Column", "Table", "Split", "Agg"]
    else: sub_categories = ["Scope", "Attachment", "Vague", "Column", "Table", "Split", "Agg"]

    final_summary = {}
    for m_key in ["Unambig", "Ambig"]:
        final_summary[m_key] = {}
        for s_key in sub_categories + ["Total"]:
            mlist = stats_collector[m_key].get(s_key, [])
            final_summary[m_key][s_key] = calculate_aggregate_stats(mlist)
    final_summary["Grand Total"] = calculate_aggregate_stats(stats_collector["Grand Total"]["All"])

    # Print the standard table
    print("\n" + "=" * 100)
    print(f"{'Category':<15} | {'Subtype':<12} | {'Count':<5} | {'Recall':<6} | {'Prec':<6} | {'F1':<8} | {'One_Found':<10} | {'All_Found':<10}")
    print("-" * 100)

    for mk in ["Unambig", "Ambig"]:
        for sk in sub_categories + ["Total"]:
            res = final_summary[mk].get(sk)
            if not res: continue
            if res['count'] > 0 or sk == "Total":
                label = mk if sk == sub_categories[0] else ""
                print(                     f"{label:<15} | {sk:<12} | {res['count']:<5} | {res['recall']:<6.4f} | {res['precision']:<6.4f} | {res['f1_score']:<8.4f} | {res['one_found']:<10.4f} | {res['all_found']:<10.4f}")
        print("-" * 100)

    if timeout_log:
        print("\n" + "!" * 80)
        print(f"[WARNING] Detected {len(timeout_log)} timeout cases during execution:")
        print("!" * 80)
    else:
        print("\n[Perfect] No timeout cases detected.")

    output_dir = Path(args.output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    # Restore the original output filename
    output_path = output_dir / f"eval_categorized_{Path(args.predictions_file).name}"

    timeout_questions_plain = [t['question'] for t in timeout_log]

    final_output = {
        "args": vars(args),
        "timeout_summary": {
            "count": len(timeout_log),
            "questions_list": timeout_questions_plain,
            "details": timeout_log
        },
        "summary_metrics": final_summary,
        "results": evaluation_results
    }

    with open(output_path, 'w', encoding='utf-8') as f:
        json.dump(final_output, f, indent=2, ensure_ascii=False)

    print(f"\nStandard Evaluation saved to: {output_path}")

    # --- Schema Coverage ---
    if not getattr(args, "no_schema_check", False):
        schema_path = output_dir / f"schema_coverage_{Path(args.predictions_file).name}"
        try:
            print("\n" + "=" * 80)
            print("Running Schema Coverage Evaluation...")
            summary, _ = compute_schema_coverage(
                str(output_path), args.dataset_type,
                ambig_only=(args.dataset_type == "ambrosia")
            )
            if summary:
                print_schema_summary(summary, str(output_path))
                with open(schema_path, "w", encoding="utf-8") as f:
                    json.dump(summary, f, indent=2, ensure_ascii=False)
                print(f"\nSchema Coverage saved to: {schema_path}")
        except Exception as e:
            print(f"[Schema Coverage] Error: {e}")

    # Run the official evaluation
    if args.dataset_type == "ambiqt":
        restore_ambiqt_metadata(examples, args.benchmark_root)

        poison_sqls = set()
        for t_info in timeout_log:
            for bad_sql in t_info.get("timeout_sqls", []):
                poison_sqls.add(bad_sql)

        run_ambiqt_official_logic(
            examples,
            benchmark_root=args.benchmark_root,
            output_dir=args.output_dir,
            poison_sqls=poison_sqls
        )

    return output_path


if __name__ == "__main__":
    main()
