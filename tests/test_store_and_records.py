"""Stage store semantics and record adapters."""
import json

from desl.io.jsonl_store import StageStore
from desl.io.records import flatten_sqls, interpretation_entries, sql_entries, uid


def _record(question, **extra):
    return {"db_file": "/tmp/a.sqlite", "question": question, "gold_queries": ["SELECT 1;"], **extra}


def test_uid_is_db_plus_question():
    assert uid(_record("q1")) == "/tmp/a.sqlite|||q1"


def test_store_resume_and_last_wins(tmp_path):
    path = tmp_path / "stage.json"
    store = StageStore(path)
    store.append(_record("q1", payload=1))
    store.append(_record("q2", payload=2))
    store.append(_record("q1", payload=3))          # retry: last occurrence wins
    store.append({"db_file": "", "question": "bad", "error": "boom"})
    done, errored = store.status()
    assert done == {uid(_record("q1")), uid(_record("q2"))}
    assert len(errored) == 1
    count = store.finalize(meta={"stage": "x"})
    payload = json.loads(path.read_text())
    assert count == 2
    assert [r["payload"] for r in payload["results"]] == [3, 2]   # first-appearance order, latest content
    assert payload["meta"]["stage"] == "x"


def test_store_splits_consolidated_json(tmp_path):
    consolidated = tmp_path / "stage.json"
    consolidated.write_text(json.dumps({"args": {}, "results": [_record("q1"), _record("q2")]}))
    store = StageStore(consolidated)
    assert store.jsonl_path.exists()
    assert len(list(store.iter_records())) == 2


def test_pending_skips_done(tmp_path):
    store = StageStore(tmp_path / "s.json")
    store.append(_record("q1"))
    records = [_record("q1"), _record("q2")]
    assert [r["question"] for r in store.pending(records)] == ["q2"]


def test_compatibility_stage4_shape_is_understood():
    compatibility = {
        "db_file": "/tmp/a.sqlite",
        "question": "q",
        "results": [{"interpretation": "i", "note": "n", "sqls": [{"sql": "SELECT 1;"}, {"sql": "SELECT 2;"}]}],
    }
    assert flatten_sqls(compatibility) == ["SELECT 1;", "SELECT 2;"]
    assert sql_entries(compatibility)[0]["note"] == "n"
    new = {"db_file": "/tmp/a.sqlite", "question": "q", "candidates": [{"interpretation": "i", "sqls": [{"sql": "SELECT 3;"}]}]}
    assert flatten_sqls(new) == ["SELECT 3;"]


def test_interpretation_entries_tolerate_strings():
    assert interpretation_entries({"interpretations": ["a", {"interpretation": "b", "note": "x"}]}) == [
        {"interpretation": "a", "note": ""},
        {"interpretation": "b", "note": "x"},
    ]
