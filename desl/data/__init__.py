"""Dataset loading facade."""

from .registry import (
    dataset_statistics,
    dump_for_dse,
    dump_for_prompts,
    load_records,
    strip_inserts,
)

__all__ = [
    "dataset_statistics",
    "dump_for_dse",
    "dump_for_prompts",
    "load_records",
    "strip_inserts",
]
