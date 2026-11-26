"""Exercise local SQLite input and all four stages without benchmark packages or an API key."""

import json
from pathlib import Path

import pytest
from openai import OpenAI, _base_client

from desl.cli import main
from desl.config import load_config
from desl.llm import openai_compat

ROOT = Path(__file__).resolve().parents[1]
CASE = ROOT / "example/case.json"
OFFLINE = ROOT / "example/offline.yaml"
TEMPLATE = ROOT / "example/config.template.yaml"
STAGES = ("dse", "nssl", "interp", "sql")


def _run(tmp_path, config, *overrides):
    return main([
        "run", "--config", str(config), "--input", str(CASE), "--run-id", "test",
        "--set", f"run.out_dir={tmp_path}", *overrides,
    ])


def _check_predictions(tmp_path):
    results = json.loads((tmp_path / "test/sql.json").read_text())["results"]
    (prediction,) = results
    assert len(prediction["candidates"]) == 2
    assert [row["sqls"][0]["sql"] for row in prediction["candidates"]] == prediction["gold_queries"]


def test_offline_example_runs_all_stages_and_refuses_stale_run_id(tmp_path, capsys):
    assert _run(tmp_path, OFFLINE) == 0
    _check_predictions(tmp_path)
    for stage in STAGES:
        assert (tmp_path / f"test/{stage}.json").exists()
    assert "Interpretation 2:" in capsys.readouterr().out
    artifact = tmp_path / "test/sql.json"
    assert main(["eval", "--predictions", str(artifact), "--dataset", "ambrosia", "--schema"]) == 0
    assert "one_found=100.0  all_found=100.0" in capsys.readouterr().out
    assert (tmp_path / "test/schema_coverage_eval_categorized_sql__normalized.json").is_file()
    with pytest.raises(FileExistsError):
        _run(tmp_path, OFFLINE)
    _check_predictions(tmp_path)


def test_incomplete_run_cannot_be_scored_as_a_smaller_cohort(tmp_path):
    from desl.eval.protocol.predictions import load_examples

    path = tmp_path / "incomplete.json"
    path.write_text(json.dumps({"meta": {"expected_questions": 2}, "results": [{"question": "Only one"}]}))
    with pytest.raises(ValueError, match="expected 2 predictions, got 1"):
        load_examples(path)


def test_real_adapter_accepts_independent_stage_endpoints(tmp_path, monkeypatch, capsys):
    config = load_config(OFFLINE)
    replies = {stage: iter(config.stage_spec(stage).model.responses) for stage in STAGES}
    # Match the SDK transport on both OpenAI 1/2 (httpx) and 3 (httpx2).
    http = getattr(_base_client, "httpx", None) or _base_client.httpx2
    calls = []
    token = "not-a-real-secret"

    def respond(request):
        payload = json.loads(request.content)
        stage = payload["model"]
        assert request.url.host == f"{stage}.example.invalid"
        assert request.url.path == "/v1/chat/completions"
        assert request.headers["Authorization"] == f"Bearer {token}"
        calls.append(stage)
        return http.Response(200, json={
            "id": "test", "object": "chat.completion", "created": 0, "model": stage,
            "choices": [{"index": 0, "message": {"role": "assistant", "content": next(replies[stage])},
                         "finish_reason": "stop"}],
            "usage": {"prompt_tokens": 2, "completion_tokens": 3, "total_tokens": 5},
        })

    clients = []

    def sdk_client(**kwargs):
        client = OpenAI(http_client=http.Client(transport=http.MockTransport(respond)), **kwargs)
        clients.append(client)
        return client

    monkeypatch.setattr(openai_compat, "OpenAI", sdk_client)
    overrides = []
    for stage in STAGES:
        overrides.extend([
            "--set", f"{stage}.model.name={stage}",
            "--set", f"{stage}.model.base_url=https://{stage}.example.invalid/v1",
            "--set", f"{stage}.model.api_key={token}",
        ])
    try:
        assert _run(tmp_path, TEMPLATE, *overrides) == 0
    finally:
        for client in clients:
            client.close()
    assert calls == ["dse", "nssl", "interp", "sql", "sql"]
    _check_predictions(tmp_path)
    manifest = (tmp_path / "test/run.json").read_text()
    assert token not in manifest
    assert json.loads(manifest)["stages"]["sql"]["calls"] == 2
    assert main(["show", "--config", str(TEMPLATE), *overrides]) == 0
    assert token not in capsys.readouterr().out


def test_retrieval_reaches_actual_sql_request(tmp_path, monkeypatch):
    import yaml
    from desl.llm.dummy import ScriptedClient

    marker = "RETRIEVAL-CHECK: members and workshops use attendance."
    index = tmp_path / "index"
    index.mkdir()
    (index / "chunks.jsonl").write_text(json.dumps({
        "page": "SQLite", "section": "members workshops", "text": marker,
    }) + "\n")
    config = load_config(OFFLINE).to_dict()
    config["retrieval"] = {"index_dir": str(index), "top_k": 1, "max_chars": 600}
    task = tmp_path / "retrieval.yaml"
    task.write_text(yaml.safe_dump(config))
    seen = []
    original = ScriptedClient._chat_once

    def capture(self, messages, **kwargs):
        if self.name == config["sql"]["model"]["name"]:
            seen.append(messages)
        return original(self, messages, **kwargs)

    monkeypatch.setattr(ScriptedClient, "_chat_once", capture)
    assert _run(tmp_path, task) == 0
    assert len(seen) == 2
    assert all(marker in messages[-1]["content"] for messages in seen)
    _check_predictions(tmp_path)


def test_missing_retrieval_index_does_not_silently_disable_retrieval(tmp_path):
    import yaml

    config = load_config(OFFLINE).to_dict()
    config["retrieval"] = {"index_dir": str(tmp_path / "absent")}
    task = tmp_path / "retrieval.yaml"
    task.write_text(yaml.safe_dump(config))
    with pytest.raises(FileNotFoundError, match="retrieval index not found"):
        _run(tmp_path, task)


def test_stages_cannot_skip_dependencies(tmp_path, monkeypatch):
    from desl.data import registry

    monkeypatch.setattr(registry, "load_records", lambda *a, **kw: [{"question": "test"}])
    with pytest.raises(SystemExit, match="stages cannot be skipped"):
        main(["run", "--config", str(OFFLINE), "--stages", "sql",
              "--set", f"run.out_dir={tmp_path}"])
    assert not (tmp_path / "sql.json").exists()
