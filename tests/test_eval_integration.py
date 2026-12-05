"""Integration tests for evaluation using only synthetic SQLite data."""

from __future__ import annotations

import json
import multiprocessing
import os
import sqlite3
import sys
import time
from contextlib import closing
from pathlib import Path

import pytest

from desl.eval import evaluate, headline_metrics, schema_coverage
from desl.eval.protocol import evaluate_sql
from desl.eval.protocol.metrics import evaluate_predicted_statements


def _json(path: Path, data: object) -> Path:
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


@pytest.fixture
def database(tmp_path: Path) -> Path:
    db = tmp_path / ("data #%.sqlite" if os.name == "nt" else "data #?%.sqlite")
    with closing(sqlite3.connect(db)) as conn:
        conn.executescript("CREATE TABLE items (id INT, alt INT); INSERT INTO items VALUES (1, 10), (2, 20);")
    return db


def _record(database: Path, **overrides) -> dict:
    return {
        "question": "Which values?",
        "question_type": "ambig",
        "ambig_type": "Scope",
        "db_file": str(database),
        "gold_queries": ["SELECT id FROM items", "SELECT alt FROM items"],
        **overrides,
    }


@pytest.mark.parametrize("normalize", [True, False])
def test_evaluate_direct_and_stage4(database, tmp_path, capsys, normalize):
    direct = _record(database, sql_predictions=["SELECT id FROM items", {"sql": "SELECT alt FROM items"}])
    stage4 = _record(database, candidates=[{"sqls": [
        {"sql": "SELECT id FROM items"}, {"sql": "SELECT items.id FROM items"},
    ]}])
    no_prediction = _record(database, results=[])
    unambig = _record(database, question_type="unambig", results=[{"sqls": ["SELECT alt FROM items"]}])
    predictions = _json(tmp_path / "predictions.json", {"results": [direct, stage4, no_prediction, unambig]})
    output_dir = tmp_path / "output"
    output_dir.mkdir()
    stale = _json(output_dir / "eval_categorized_another_run.json", {})
    os.utime(stale, (time.time() + 3600,) * 2)
    stdout, argv = sys.stdout, sys.argv

    output = evaluate(predictions, "ambrosia", output_dir, no_schema_check=True, normalize=normalize)

    stem = "predictions__normalized" if normalize else "predictions"
    assert output == output_dir / f"eval_categorized_{stem}.json"
    assert sys.stdout is stdout and sys.argv is argv
    print("outside the evaluation log")
    log = (output_dir / f"eval_{stem}.log").read_text(encoding="utf-8")
    assert "Loaded 4 examples." in log
    assert "outside the evaluation log" not in log
    assert "outside the evaluation log" in capsys.readouterr().out

    payload = json.loads(output.read_text(encoding="utf-8"))
    assert payload["summary_metrics"]["Grand Total"]["count"] == 4
    assert payload["summary_metrics"]["Unambig"]["Total"]["count"] == 1
    assert headline_metrics(output) == {
        "one_found": 66.67, "all_found": 33.33, "recall": 0.5,
        "precision": 0.6667, "f1": 0.5556, "count": 3,
    }
    assert payload["results"][0]["evaluation"]["metrics"]["all_found"] is True
    stage4_eval = payload["results"][1]["evaluation"]
    assert len(stage4_eval["deduplicated_preds"]) == 1
    assert not payload["results"][2]["evaluation"]["metrics"]["one_found"]

    assert not list(output_dir.glob("schema_coverage_*.json"))
    summary = schema_coverage(output, "ambrosia", output_dir, ambig_only=True)
    assert summary["__total__"]["count"] == 3
    summary_path = output_dir / f"schema_coverage_{output.name}"
    assert json.loads(summary_path.read_text(encoding="utf-8")) == summary


@pytest.mark.parametrize("problem", ["malformed", "no_gold", "no_database"])
def test_bad_input_cannot_return_a_stale_result(database, tmp_path, problem):
    row = _record(database)
    if problem == "malformed":
        payload, expected = {"wrong_key": []}, "expected a list of prediction records"
    elif problem == "no_gold":
        payload, expected = [row | {"gold_queries": []}], "no gold SQL queries"
    else:
        payload, expected = [row | {"db_file": str(tmp_path / "not_created.sqlite")}], "does not exist"
    predictions = _json(tmp_path / "predictions.json", payload)
    stale = _json(tmp_path / "eval_categorized_predictions.json", {"stale": True})
    stdout = sys.stdout
    with pytest.raises(ValueError, match=expected):
        evaluate(predictions, "ambrosia", tmp_path, normalize=False)
    assert sys.stdout is stdout
    assert json.loads(stale.read_text(encoding="utf-8")) == {"stale": True}
    assert not (tmp_path / "not_created.sqlite").exists()


def test_read_only_sql_in_probe_and_metrics(database, tmp_path):
    other = tmp_path / "not_created.sqlite"
    write_queries = [
        "WITH new_data AS (SELECT 99) INSERT INTO items SELECT *, 99 FROM new_data RETURNING id",
        "CREATE TEMP TABLE scratch (value)",
        f"ATTACH DATABASE '{other}' AS external",
        f"VACUUM INTO '{other}'",
        "PRAGMA query_only=OFF",
    ]
    gold = "SELECT id FROM items ORDER BY id"
    recursive_read = "WITH RECURSIVE n(x) AS (VALUES(1) UNION ALL SELECT x + 1 FROM n WHERE x < 2) SELECT x FROM n"
    assert evaluate_sql.get_sql_execution_result(str(database), recursive_read) == ("success", ((1,), (2,)))
    assert evaluate_sql.get_sql_execution_result(str(database), write_queries[2]) == ("error", None)
    metrics = evaluate_predicted_statements(database, [recursive_read, *write_queries], [gold])
    assert metrics["all_found"] is True
    assert metrics["precision"] == pytest.approx(1 / (1 + len(write_queries)))
    assert {failure["query"] for failure in metrics["execution_errors"]} == set(write_queries)
    assert not other.exists()
    with closing(sqlite3.connect(database)) as conn:
        assert conn.execute(gold).fetchall() == [(1,), (2,)]


def test_ordered_gold_and_empty_results_keep_historical_semantics(database):
    metrics = evaluate_predicted_statements(database, ["SELECT id FROM items ORDER BY id DESC"],
                                           ["SELECT id FROM items ORDER BY id ASC"])
    assert metrics["one_found"] is False
    no_rows = "SELECT id FROM items WHERE id < 0"
    assert evaluate_predicted_statements(database, [no_rows], [no_rows])["one_found"] is False


def test_probe_timeout_does_not_leave_worker_running(database):
    long_read = """
        WITH RECURSIVE n(x) AS (VALUES(1) UNION ALL SELECT x + 1 FROM n WHERE x < 1000000000)
        SELECT max(x) FROM n
    """
    existing = {worker.pid for worker in multiprocessing.active_children()}
    assert evaluate_sql.get_sql_execution_result(str(database), long_read, timeout=1) == ("timeout", None)
    assert {worker.pid for worker in multiprocessing.active_children()} <= existing


def test_all_timed_out_predictions_cannot_match_a_placeholder(database, tmp_path, monkeypatch):
    sql = "SELECT id FROM items"
    row = _record(database, gold_queries=["SELECT 'all_timed_out'"], sql_predictions=[sql])
    predictions = _json(tmp_path / "direct.json", [row])
    monkeypatch.setattr(evaluate_sql, "detect_timeout_sqls", lambda *_args, **_kwargs: [sql])

    output = evaluate(predictions, "ambiqt", tmp_path, benchmark_root=str(tmp_path), no_schema_check=True)

    payload = json.loads(output.read_text(encoding="utf-8"))
    assert payload["timeout_summary"]["count"] == 1
    assert payload["results"][0]["evaluation"]["deduplicated_preds"] == []
    assert headline_metrics(output)["count"] == 1
    assert headline_metrics(output)["one_found"] == 0


def test_ambiqt_uses_distinct_official_top_k_path(database, tmp_path):
    root = tmp_path / "AmbiQT" / "benchmark"
    task = root / "col-synonyms"
    task.mkdir(parents=True)
    official_db = root.parent / "db-content" / "database" / "tiny" / "tiny.sqlite"
    official_db.parent.mkdir(parents=True)
    official_db.write_bytes(database.read_bytes())
    row = _record(database, ambig_type="Column", sql_predictions=[
        "SELECT id FROM items", "SELECT items.id FROM items", "DELETE FROM items",
    ])
    _json(task / "test.json", [{"question": row["question"], "db_id": "tiny"}])
    (task / "evaluate.py").write_text('''
import json
import sqlite3
from pathlib import Path

DB_DIR = "unused-relative-path"

def evaluate_all(path, *, pred_key, k):
    row = json.loads(Path(path).read_text())[0]
    assert pred_key == "t2s_outs" and k == 10
    assert row[pred_key] == ["SELECT id FROM items", "SELECT items.id FROM items", "DELETE FROM items"]
    db = Path(DB_DIR) / row["db_id"] / "tiny.sqlite"
    with sqlite3.connect(db) as conn:
        assert conn.execute(row[pred_key][0]).fetchall() == [(1,), (2,)]
        try:
            conn.execute(row[pred_key][-1])
        except Exception:
            print("Synthetic official top-k evaluator executed read-only")
        else:
            raise AssertionError("Predicted SQL unexpectedly wrote to the official database")
''', encoding="utf-8")
    predictions = _json(tmp_path / "direct.json", [row])

    output = evaluate(predictions, "ambiqt", tmp_path, benchmark_root=str(root), no_schema_check=True)

    # Standard AmbiQT removes duplicates by SQL text, not by execution result; retains errors.
    assert headline_metrics(output)["precision"] == 0.6667
    log = (tmp_path / "eval_direct__normalized.log").read_text(encoding="utf-8")
    assert "Synthetic official top-k evaluator executed read-only" in log
    assert not list(tmp_path.glob("temp_eval_*.json"))
