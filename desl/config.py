"""Configuration objects for the DESL pipeline.

Everything that used to be a hand-written script variant is a field here.
A run is fully described by one YAML file (see ``configs/``); the CLI only
selects a config and may override leaves with ``--set key.path=value``.

Loading is layered:

    configs/base.yaml  <  configs/backbones/<name>.yaml  <  configs/datasets/<name>.yaml  <  task yaml

and unknown keys are a hard error, so typos never silently fall back to a default.
"""

from __future__ import annotations

import copy
import os
from dataclasses import dataclass, field, fields
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, get_args, get_type_hints

import yaml

# --------------------------------------------------------------------------------------
# leaf specs
# --------------------------------------------------------------------------------------


@dataclass
class ModelSpec:
    """One LLM endpoint plus the decoding parameters used when calling it."""

    name: str
    """Model name as served by the endpoint (vLLM ``--served-model-name`` or API model id)."""

    base_url: str = "http://localhost:8000/v1"
    """OpenAI-compatible endpoint. Local vLLM by default."""

    provider: str = "openai"
    """``openai`` (generic / vLLM / TGI), ``deepseek``, ``siliconflow`` or ``dummy``.

    Providers differ only in request quirks: DeepSeek needs thinking disabled, SiliconFlow
    needs the served model repeated in ``extra_body.replace``.
    """

    api_key: Optional[str] = None
    """Literal key, ``env:VAR`` or ``file:/path/to/key``. ``None`` sends ``"-"`` (vLLM)."""

    temperature: float = 0.0
    max_new_tokens: int = 1024
    top_p: Optional[float] = None
    timeout: float = 600.0
    responses: Optional[List[str]] = None
    """Fixed replies for the dummy backend, in call order."""

    def resolved_api_key(self) -> str:
        if not self.api_key:
            return "-"
        if self.api_key.startswith("env:"):
            var = self.api_key[4:]
            value = os.environ.get(var)
            if not value:
                raise RuntimeError(f"API key env var {var!r} is empty but required by model {self.name!r}")
            return value
        if self.api_key.startswith("file:"):
            path = Path(self.api_key[5:]).expanduser()
            if not path.exists():
                raise RuntimeError(f"API key file {path} does not exist")
            return path.read_text(encoding="utf-8").strip()
        return self.api_key


@dataclass
class ThresholdSpec:
    """RapidFuzz cut-offs (percent) for symbolic lexical linking. Paper Table 7 sweeps these."""

    table: int = 85
    column: int = 80
    value: int = 85

    def as_tuple(self) -> tuple[int, int, int]:
        return (self.table, self.column, self.value)


@dataclass
class NsslSpec:
    """Which parts of the neuro-symbolic linker are active (paper Table 5a ablations)."""

    neural: bool = True
    symbolic: bool = True
    content_hints: bool = True
    validation: bool = True
    divergent_terms: bool = True
    """Also let *divergent* terms (not just source entities) trigger symbolic matching."""

    fk_expansion: bool = True
    graph_enrichment: bool = True
    max_symbolic_terms_per_entity: int = 5
    max_value_hints: int = 15

    def ablation_switches(self) -> Dict[str, bool]:
        """The five switches that correspond to paper Table 5a rows."""
        return {
            "neural": self.neural,
            "symbolic": self.symbolic,
            "content_hints": self.content_hints,
            "validation": self.validation,
            "divergent_terms": self.divergent_terms,
        }

    def is_default_configuration(self) -> bool:
        """True when every ablation switch is at its paper default."""
        return all(self.ablation_switches().values())


@dataclass
class RetrievalSpec:
    """Optional BM25 retrieval over local documentation, injected into the SQL prompt."""

    index_dir: str
    top_k: int = 3
    max_chars: int = 600
    cache_file: Optional[str] = None
    """Pre-computed ``generate_search.py`` output (jsonl). When absent the retriever runs live."""


@dataclass
class StageSpec:
    """Model + decoding for one stage, plus the optional prompt profile."""

    model: ModelSpec
    prompt: str = ""
    """Prompt profile for stages that offer a choice (only NSSL uses one today)."""


@dataclass
class SqlRules:
    """Which optional constraints the SQL translator prompt carries.

    The base rules (schema adherence, column ownership, UNION logic, aliases) are always
    on. Optional constraints are controlled independently; see ``docs/configuration.md``.
    """

    requested_columns_only: bool = True
    """Return only the columns the interpretation asks for (historical rule 5)."""

    single_row_extrema: bool = False
    """Answer extrema questions with ``ORDER BY ... LIMIT 1`` (historical rule 6)."""


@dataclass
class DataSpec:
    name: str = "ambrosia"
    """``ambrosia`` or ``ambiqt``."""

    split: str = "test"
    subset: str = "ambig"
    """``ambig`` (ambiguous questions only), ``nonambig`` or ``all``."""

    root: str = "data"
    db_root: Optional[str] = None
    """Defaults to ``<root>/<dataset>/database`` style layout resolved by ``desl.data``."""

    limit: Optional[int] = None
    sample_method: str = "sequential"
    """``sequential`` (first N) or ``random`` (seeded)."""

    split_ids: Optional[str] = None
    """Path to a pinned identity list (``db_file|||question`` per line).

    The Ambrosia test split comes from a seeded shuffle, so regeneration can drift. Pointing
    this at an exported list (see ``scripts/export_split_ids.py``) pins the exact rows of a
    published run."""


@dataclass
class RunSpec:
    out_dir: str = "artifacts"
    run_id: Optional[str] = None
    """Defaults to ``<dataset>_<subset>_<timestamp>``."""

    seed: int = 42
    concurrency: int = 8
    max_seq_length: int = 8192
    max_retry: int = 1
    resume: bool = True

    def resolve_run_id(self) -> str:
        if self.run_id:
            return self.run_id
        from datetime import datetime

        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        return f"{stamp}"


@dataclass
class AblationSpec:
    """Module inputs and downstream prompt selection for component experiments."""

    dse_mode: str = "expanded"
    nssl_enabled: bool = True
    prompt_profile: str = "grounded"


@dataclass
class PipelineConfig:
    """Complete description of one experiment row."""

    data: DataSpec
    dse: StageSpec
    nssl: StageSpec
    interp: StageSpec
    sql: StageSpec
    run: RunSpec = field(default_factory=RunSpec)
    thresholds: ThresholdSpec = field(default_factory=ThresholdSpec)
    nssl_parts: NsslSpec = field(default_factory=NsslSpec)
    ablation: AblationSpec = field(default_factory=AblationSpec)
    sql_rules: SqlRules = field(default_factory=SqlRules)
    retrieval: Optional[RetrievalSpec] = None
    max_interpretations: int = 3
    sql_variants: int = 3
    description: str = ""

    # ---- derived helpers -------------------------------------------------------------
    def stage_spec(self, stage: str) -> StageSpec:
        try:
            return {"dse": self.dse, "nssl": self.nssl, "interp": self.interp, "sql": self.sql}[stage]
        except KeyError as exc:  # pragma: no cover - guarded by CLI choices
            raise ValueError(f"unknown stage {stage!r}") from exc

    def to_dict(self, *, redact_secrets: bool = False) -> Dict[str, Any]:
        result = _dc_to_dict(self)
        if redact_secrets:
            for stage in ("dse", "nssl", "interp", "sql"):
                model = result[stage]["model"]
                key = model["api_key"]
                if key and not key.startswith("env:"):
                    model["api_key"] = "<redacted>"
        return result


# --------------------------------------------------------------------------------------
# (de)serialisation
# --------------------------------------------------------------------------------------


def _dc_to_dict(obj: Any) -> Any:
    if hasattr(obj, "__dataclass_fields__"):
        return {f.name: _dc_to_dict(getattr(obj, f.name)) for f in fields(obj)}
    if isinstance(obj, dict):
        return {k: _dc_to_dict(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_dc_to_dict(v) for v in obj]
    return obj


def _build(cls, payload: Any):
    """Instantiate dataclass ``cls`` from ``payload``, rejecting unknown keys."""
    if payload is None:
        return cls()
    if not hasattr(cls, "__dataclass_fields__"):
        return payload
    if not isinstance(payload, dict):
        raise TypeError(f"{cls.__name__} expects a mapping, got {type(payload).__name__}")
    known = {f.name: f for f in fields(cls)}
    hints = get_type_hints(cls)
    unknown = sorted(set(payload) - set(known))
    if unknown:
        raise KeyError(
            f"unknown key(s) {unknown} for {cls.__name__}; valid keys: {sorted(known)}"
        )
    kwargs = {}
    for name, value in payload.items():
        nested = _nested_dataclass(hints[name])
        if nested is not None and value is not None:
            kwargs[name] = _build(nested, value)
        else:
            kwargs[name] = value
    return cls(**kwargs)


def _nested_dataclass(hint: Any):
    """Resolve a dataclass, including an optional dataclass annotation."""
    if isinstance(hint, type) and hasattr(hint, "__dataclass_fields__"):
        return hint
    for candidate in (AblationSpec, ModelSpec, ThresholdSpec, NsslSpec, SqlRules, RetrievalSpec,
                      StageSpec, DataSpec, RunSpec):
        if hint is candidate:
            return candidate
    for argument in get_args(hint):
        nested = _nested_dataclass(argument)
        if nested is not None:
            return nested
    return None


def _deep_merge(base: Dict[str, Any], override: Dict[str, Any]) -> Dict[str, Any]:
    out = copy.deepcopy(base)
    for key, value in override.items():
        if key in out and isinstance(out[key], dict) and isinstance(value, dict):
            out[key] = _deep_merge(out[key], value)
        else:
            out[key] = copy.deepcopy(value)
    return out


def _apply_override(payload: Dict[str, Any], dotted: str, raw_value: str) -> None:
    """Apply ``a.b.c=value`` turning the value into bool/int/float when it parses."""
    parts = dotted.split(".")
    cursor = payload
    for part in parts[:-1]:
        if part not in cursor or not isinstance(cursor[part], dict):
            raise KeyError(f"override path {dotted!r}: {part!r} is not a mapping")
        cursor = cursor[part]
    leaf = parts[-1]
    if leaf not in cursor:
        raise KeyError(f"override path {dotted!r}: unknown leaf {leaf!r}")
    cursor[leaf] = raw_value if dotted == "ablation.dse_mode" else _coerce(raw_value)


def _coerce(raw: str) -> Any:
    lowered = raw.strip().lower()
    if lowered in {"true", "false"}:
        return lowered == "true"
    if lowered in {"none", "null", "~"}:
        return None
    for caster in (int, float):
        try:
            return caster(raw)
        except ValueError:
            pass
    return raw


def load_config(
    path: str | Path,
    overrides: Sequence[str] = (),
    base_path: str | Path | None = None,
) -> PipelineConfig:
    """Load a task config, merging any ``base`` chain it declares."""
    payload = _read_yaml(Path(path))
    chain: List[Dict[str, Any]] = []
    if base_path is not None:
        chain.append(_read_yaml(Path(base_path)))
    else:
        default_base = Path(path).parent / "base.yaml"
        if default_base.exists():
            chain.append(_read_yaml(default_base))
    if "base" in payload:
        inherited = payload.pop("base")
        for rel in inherited if isinstance(inherited, list) else [inherited]:
            chain.append(_read_yaml((Path(path).parent / rel).resolve()))

    merged: Dict[str, Any] = {}
    for layer in chain:
        merged = _deep_merge(merged, layer)
    for key, value in payload.items():
        merged[key] = _deep_merge(merged[key], value) if isinstance(merged.get(key), dict) and isinstance(value, dict) else value

    for override in overrides:
        if "=" not in override:
            raise ValueError(f"override {override!r} must look like key.path=value")
        dotted, raw = override.split("=", 1)
        _apply_override(merged, dotted, raw)

    config = _build(PipelineConfig, merged)
    if config.ablation.dse_mode not in {"expanded", "lexical", "none"}:
        raise ValueError("ablation.dse_mode must be expanded, lexical or none")
    if not isinstance(config.ablation.nssl_enabled, bool):
        raise TypeError("ablation.nssl_enabled must be a boolean")
    if config.ablation.prompt_profile not in {"grounded", "schema_only"}:
        raise ValueError("ablation.prompt_profile must be grounded or schema_only")
    if config.ablation.dse_mode == "none" and config.ablation.nssl_enabled:
        raise ValueError("dse_mode=none requires nssl_enabled=false; use lexical for NSSL inputs")
    if config.ablation.prompt_profile == "schema_only" and config.ablation.nssl_enabled:
        raise ValueError("schema_only prompts require nssl_enabled=false")
    for name in ("dse", "interp", "sql"):
        if config.stage_spec(name).prompt:
            raise ValueError(f"{name}.prompt is not supported; use sql_rules for SQL constraints")
    for name in ("requested_columns_only", "single_row_extrema"):
        if not isinstance(getattr(config.sql_rules, name), bool):
            raise TypeError(f"sql_rules.{name} must be a boolean")
    return config


def _read_yaml(path: Path) -> Dict[str, Any]:
    if not path.exists():
        raise FileNotFoundError(f"config file not found: {path}")
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    if not isinstance(data, dict):
        raise TypeError(f"{path} must contain a YAML mapping at top level")
    return data
