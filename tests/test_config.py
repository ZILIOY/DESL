"""Configuration loading: strict keys, overrides, inheritance."""
from pathlib import Path

import pytest

from desl.config import RetrievalSpec, load_config

CONFIGS = Path(__file__).resolve().parents[1] / "configs"
SMOKE = CONFIGS / "paper/smoke_dummy.yaml"


def test_load_smoke_config():
    config = load_config(SMOKE)
    assert config.data.name == "ambrosia"
    assert config.data.limit == 3
    assert config.dse.model.provider == "dummy"
    assert config.sql_variants == 2


def test_unknown_key_is_rejected(tmp_path):
    bad = tmp_path / "bad.yaml"
    bad.write_text("nonsense: 1\n", encoding="utf-8")
    with pytest.raises(KeyError, match="nonsense"):
        load_config(bad)


def test_override_applies_and_coerces():
    config = load_config(SMOKE, ["data.limit=7", "sql_rules.requested_columns_only=false", "nssl_parts.neural=false"])
    assert config.data.limit == 7
    assert config.sql_rules.requested_columns_only is False
    assert config.nssl_parts.neural is False


def test_override_rejects_unknown_leaf():
    with pytest.raises(KeyError):
        load_config(SMOKE, ["data.nope=1"])


def test_backbone_preset_inherits_base():
    config = load_config(CONFIGS / "paper/table1/llama8b_qwen7b_ambrosia.yaml")
    assert config.sql_rules.single_row_extrema is False
    assert config.nssl.model.name == "Qwen/Qwen2.5-Coder-7B-Instruct"
    assert config.run.max_seq_length == 8192  # from base.yaml


def test_optional_retrieval_is_constructed():
    config = load_config(CONFIGS / "paper/table11/retrieval_llama8b.yaml")
    assert isinstance(config.retrieval, RetrievalSpec)
    assert config.retrieval.top_k == 3


@pytest.mark.parametrize("stage", ["dse", "interp", "sql"])
def test_unused_prompt_selectors_are_rejected(tmp_path, stage):
    task = tmp_path / "obsolete.yaml"
    task.write_text(f"base: {CONFIGS / 'base.yaml'}\n{stage}: {{prompt: v4}}\n")
    with pytest.raises(ValueError, match=f"{stage}.prompt is not supported"):
        load_config(task)


def test_sql_rule_switch_must_be_boolean():
    with pytest.raises(TypeError, match="must be a boolean"):
        load_config(SMOKE, ["sql_rules.single_row_extrema=yes"])


def test_all_paper_presets_load_with_dataset_rule_settings():
    for path in CONFIGS.joinpath("paper").rglob("*.yaml"):
        config = load_config(path)
        assert config.sql_rules.requested_columns_only is True
        assert config.sql_rules.single_row_extrema == (config.data.name == "ambiqt")
        if path.name != "smoke_dummy.yaml":
            assert config.nssl.prompt == "chatml"
