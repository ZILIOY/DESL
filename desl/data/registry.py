"""Dataset loading facade.

The heavy lifting lives in the vendored :mod:`desl.data.benchmarks` package (Ambrosia CSV
parsing, AmbiQT synthetic-database construction). This module exposes one function that
returns contract-shaped question records, and keeps the loading options behind an
explicit keyword API.

Two dataset quirks are encoded here because they change what the models see:

* **Ambrosia** ships a serialized schema *with* ``INSERT`` rows; the prompt keeps them.
* **AmbiQT** dumps the same way, but its synthetic databases are large, so stage 1 strips
  ``INSERT`` statements and the later stages receive the pruned DDL built from the link
  set. Stage 1 therefore uses :func:`dump_for_dse`, while stages 2-4 use
  :func:`dump_for_prompts`.
"""

from __future__ import annotations

import os
import random
import re
from pathlib import Path
from typing import TYPE_CHECKING, Any, Dict, List, Optional

if TYPE_CHECKING:
    from .benchmarks.config import DataConfig

INSERT_LINE = re.compile(r"^\s*INSERT\s+INTO", re.IGNORECASE)


def load_records(
    dataset: str,
    *,
    split: str = "test",
    subset: str = "ambig",
    root: str = "data",
    limit: Optional[int] = None,
    sample_method: str = "sequential",
    seed: int = 42,
    ambrosia_file: Optional[str] = None,
    skip_ambiqt_process: bool = True,
    config_path: Optional[str] = None,
    split_ids: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """Load question records for ``dataset``.

    ``subset`` is ``ambig`` (ambiguous questions only), ``nonambig`` or ``all``.
    ``limit``/``sample_method`` implement the paper's quick smoke runs.
    """
    dataset = dataset.lower()
    if dataset not in {"ambrosia", "ambiqt"}:
        raise ValueError(f"unknown dataset {dataset!r}")

    # Match pinned records within the requested split. In particular, AmbiQT's
    # `test` selects the four validation files; `all` is not a split on disk.
    config = _build_config(dataset, split=split, root=root, ambrosia_file=ambrosia_file,
                           skip_ambiqt_process=skip_ambiqt_process, config_path=config_path)
    loaded = _load_dataset(config)
    records = [_to_record(item, dataset) for item in loaded]

    records = [record for record in records if _matches_subset(record, subset, dataset)]
    if split_ids:
        wanted = _read_split_ids(split_ids)
        before = len(records)
        records = [record for record in records if _identity(record) in wanted]
        print(
            f"[data] pinned split {split_ids}: kept {len(records)} of {before} loaded rows "
            f"(rows outside the pinned {subset} set are expected: the list is the split)"
        )
    if limit is not None and limit < len(records):
        if sample_method == "random":
            rng = random.Random(seed)
            records = rng.sample(records, limit)
        else:
            records = records[:limit]
    return records


def _build_config(
    dataset: str,
    *,
    split: str,
    root: str,
    ambrosia_file: Optional[str],
    skip_ambiqt_process: bool,
    config_path: Optional[str],
) -> DataConfig:
    from .benchmarks.config import DataConfig, TaskType

    data_dir = str(Path(root)) + os.sep
    # NOTE: the official release CSV already carries the paper's split column
    # (test = 3,819 rows -> 1,149 ambiguous + 2,670 non-ambiguous). Do *not* default to
    # `ambrosia_resplit.csv`: that file comes from utils/resplit_ambrosia.py, which re-splits
    # 80/10/10 by database file and collapses the test set to 440 ambiguous rows (8.7x fewer).
    default_csv = os.path.join(data_dir, "ambrosia", "data", "ambrosia.csv")
    return DataConfig(
        dataset_type=dataset,
        split=split,
        task_type=TaskType.GENERATE_INTERPRETATIONS,
        ambrosia_file=ambrosia_file or default_csv,
        data_dir=data_dir,
        skip_ambiqt_process=skip_ambiqt_process,
    )


def _load_dataset(config: DataConfig):
    from .benchmarks.loaders import load_dataset

    return load_dataset(config)


def _to_record(item: Dict[str, Any], dataset: str) -> Dict[str, Any]:
    gold = item.get("gold_queries", [])
    if isinstance(gold, str):
        gold = [line.strip() for line in gold.split("\n\n") if line.strip()]
    record = {
        "db_file": str(item.get("db_file", "")),
        "question": str(item.get("question", "")).strip(),
        "question_type": str(item.get("question_type", "ambig")).lower(),
        "ambig_type": str(item.get("ambig_type") or item.get("syn_type") or "Unknown"),
        "gold_queries": [str(query).strip() for query in gold if str(query).strip()],
        "db_dump": str(item.get("db_dump", "") or ""),
        "dataset": dataset,
    }
    # AmbiQT carries the synthetic-edit bookkeeping the evaluator uses for subtyping
    for key in ("extra_table_map", "extra_map", "split_map", "new_table_name", "nl_synonyms"):
        if item.get(key):
            record[key] = item[key]
    return record


def _identity(record: Dict[str, Any]) -> str:
    from ..io.records import portable_uid

    return portable_uid(record)


def _read_split_ids(path: str) -> set:
    ids = set()
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line:
            ids.add(line)
    return ids


def _matches_subset(record: Dict[str, Any], subset: str, dataset: str) -> bool:
    subset = subset.lower()
    if dataset == "ambiqt":
        # every AmbiQT question is ambiguous by construction
        return subset in {"ambig", "all"}
    if subset == "all":
        return True
    is_ambig = record["question_type"].startswith("ambig")
    return is_ambig if subset == "ambig" else not is_ambig


def dump_for_dse(record: Dict[str, Any]) -> str:
    """Serialized schema for stage 1 (Ambrosia keeps rows, AmbiQT drops them)."""
    dump = record.get("db_dump") or _lazy_dump(record)
    return strip_inserts(dump) if record.get("dataset") == "ambiqt" else dump


def dump_for_prompts(record: Dict[str, Any]) -> str:
    """Serialized schema for stages 2-4."""
    return record.get("db_dump") or _lazy_dump(record)


def _lazy_dump(record: Dict[str, Any]) -> str:
    """AmbiQT loads dumps on demand (thousands of synthetic databases)."""
    db_file = record.get("db_file")
    if not db_file or not os.path.exists(db_file):
        return ""
    from .benchmarks import db_utils

    raw = db_utils.dump_database_raw(db_file)
    return db_utils.merge_all_insert_statements_ambiqt(raw)


def strip_inserts(db_dump: str) -> str:
    """Drop ``INSERT INTO`` lines and their comment headers."""
    kept = []
    for line in db_dump.split("\n"):
        stripped = line.strip()
        if INSERT_LINE.match(stripped) or stripped.startswith("--"):
            continue
        kept.append(stripped)
    return "\n".join(kept)


def dataset_statistics(records: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Small summary used in manifests and the CLI banner."""
    types: Dict[str, int] = {}
    for record in records:
        types[record.get("ambig_type", "Unknown")] = types.get(record.get("ambig_type", "Unknown"), 0) + 1
    return {"questions": len(records), "ambig_types": dict(sorted(types.items()))}
