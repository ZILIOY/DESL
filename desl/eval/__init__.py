"""Evaluation: the execution-based protocol behind a small wrapper."""

from .runner import (
    evaluate,
    headline_metrics,
    normalize_predictions,
    schema_coverage,
)

__all__ = ["evaluate", "headline_metrics", "normalize_predictions", "schema_coverage"]
