"""Component-removal runs preserve records and avoid calls to disabled modules."""
import json
from pathlib import Path

import pytest
import yaml

from desl.cli import main
from desl.config import load_config
from desl.prompts.ablation import interp_messages, sql_messages
from desl.stages.ablation import lexical_entities

ROOT = Path(__file__).resolve().parents[1]
PRESETS = sorted((ROOT / "configs/paper/table5a").glob("*.yaml")) + sorted(
    (ROOT / "configs/paper/table5c").glob("*.yaml")
)


@pytest.mark.parametrize("preset", PRESETS, ids=lambda p: p.parent.name + "_" + p.stem)
def test_ablation_pipeline(preset, tmp_path):
    config = load_config(preset)
    offline = load_config(ROOT / "example/offline.yaml")
    payload = config.to_dict()
    payload["run"].update(out_dir=tmp_path.as_posix(), resume=False, run_id="case")
    for name in ("dse", "nssl", "interp", "sql"):
        payload[name] = offline.to_dict()[name]
    # Disabled model credentials must never be resolved or sent to an endpoint.
    disabled = []
    if config.ablation.dse_mode != "expanded":
        disabled.append("dse")
    if not config.ablation.nssl_enabled or not config.nssl_parts.neural:
        disabled.append("nssl")
    for name in disabled:
        payload[name]["model"].update(provider="openai", api_key="env:DESL_TEST_UNUSED_KEY")
    path = tmp_path / "config.yaml"
    path.write_text(yaml.safe_dump(payload), encoding="utf-8")
    assert main(["run", "--config", str(path), "--input", str(ROOT / "example/case.json")]) == 0
    records = {}
    for name in ("dse", "nssl", "interp", "sql"):
        records[name] = json.loads((tmp_path / f"case/{name}.json").read_text())["results"][0]
    assert records["dse"]["question"] == records["sql"]["question"]
    assert records["dse"]["gold_queries"] == records["sql"]["gold_queries"]
    if config.ablation.dse_mode == "lexical":
        assert records["dse"]["entities"] == lexical_entities(records["dse"]["question"])
    elif config.ablation.dse_mode == "none":
        assert records["dse"]["entities"] == []
    if not config.ablation.nssl_enabled:
        assert records["nssl"]["links"] == []
        assert records["sql"]["links"] == []
    manifest = json.loads((tmp_path / "case/run.json").read_text())
    for name in disabled:
        assert manifest["stages"][name]["calls"] == 0
    assert records["sql"]["candidates"]


def test_schema_only_messages_ignore_links():
    links = [{"entity": "SENTINEL_MAPPING", "matched_schema": [{"table": "Hidden", "column": "fake"}]}]
    ddl = "CREATE TABLE items (name TEXT);"
    messages = interp_messages(ddl, links, "List items") + sql_messages(ddl, links, "List item names")
    text = "\n".join(m["content"] for m in messages)
    assert ddl in text
    assert "SENTINEL_MAPPING" not in text and "Hidden" not in text
    assert "None provided" in text and "None." in text


def test_ablation_specs_are_constructed_and_presets_select_expected_modes():
    from desl.config import AblationSpec

    table5a = sorted((ROOT / "configs/paper/table5a").glob("*.yaml"))
    table5c = sorted((ROOT / "configs/paper/table5c").glob("*.yaml"))
    assert len(table5a) == 9 and len(table5c) == 3
    for preset in table5a + table5c:
        config = load_config(preset)
        assert isinstance(config.ablation, AblationSpec)
    assert load_config(ROOT / "configs/paper/table5a/no_dse.yaml").ablation.dse_mode == "lexical"
    no_nssl = load_config(ROOT / "configs/paper/table5a/no_nssl.yaml").ablation
    assert no_nssl.nssl_enabled is False and no_nssl.prompt_profile == "grounded"
    joint = load_config(ROOT / "configs/paper/table5a/no_dse_nssl.yaml").ablation
    assert joint.dse_mode == "none" and joint.nssl_enabled is False
    assert joint.prompt_profile == "schema_only"


def test_invalid_ablation_settings_are_rejected():
    base = ROOT / "configs/paper/table5a/full.yaml"
    for override in ["ablation.dse_mode=typo", "ablation.nssl_enabled=no", "ablation.prompt_profile=typo"]:
        with pytest.raises((ValueError, TypeError)):
            load_config(base, [override])
    with pytest.raises(ValueError, match="requires nssl_enabled=false"):
        load_config(base, ["ablation.dse_mode=none"])


def test_nssl_bypass_clears_existing_links():
    from desl.stages.nssl import build_process

    config = load_config(ROOT / "configs/paper/table5a/no_nssl.yaml")
    record = {"db_file": "unused.sqlite", "question": "List names", "links": [{"stale": True}]}
    # No SQLite access or client calls are needed by the bypass.
    output = build_process(config, None)(record)
    assert output["links"] == [] and output["num_links"] == 0
