"""Benchmark preparation and evaluation utilities.

These modules implement the dataset construction (Ambrosia CSV parsing, AmbiQT synthetic
databases and schema dumps) and the execution-based evaluation protocol used in the paper.
They are kept close to the reference implementations so that reported numbers stay
comparable; everything above them in the package is a thin, typed facade.
"""
from .config import DataConfig, TaskType, load_dataset_config
from .loaders import load_dataset
from .task_specific_loaders import (
    load_baseline_dataset,
    load_finetuning_datasets,
    load_interpretations_dataset
)
from .utils import (
    filter_gold,
    filter_interpr,
    add_nl_interpretations,
    add_interpretation_rows,
    remove_spaces,
    append_string_to_file
)
from .db_utils import (
    merge_all_insert_statements,
    filter_db_dump,
    get_column_names
)

__all__ = [
    'DataConfig',
    'TaskType',
    'load_dataset_config',
    'load_baseline_dataset',
    'load_finetuning_datasets',
    'load_interpretations_dataset',
    'filter_gold',
    'filter_interpr',
    'filter_db_dump',
    'get_column_names',
    'merge_all_insert_statements',
    'add_nl_interpretations',
    'add_interpretation_rows',
    'remove_spaces',
    'append_string_to_file'
]