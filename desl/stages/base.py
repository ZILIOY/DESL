"""Shared stage harness: resume, concurrency, error capture, accounting.

Every stage is a pure ``process(record) -> record`` function wrapped by :func:`run_stage`,
so the boring parts (skip finished questions, retry, count tokens, time the run, keep
going when one question explodes) exist once.

Failure policy, chosen to make silent gaps impossible:

* a question that raises is stored with a short ``error`` field and counted;
* the stage returns the failure count, the CLI prints it and exits non-zero;
* the consolidated JSON keeps successful records only, but ``run.json`` records the count.
"""

from __future__ import annotations

import time
import traceback
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Optional

from tqdm import tqdm

from ..io.jsonl_store import StageStore
from ..io.records import base_record, uid
from ..llm.base import TokenMeter

ProcessFn = Callable[[Dict[str, Any]], Dict[str, Any]]


@dataclass
class StageResult:
    stage: str
    questions: int
    processed: int
    failed: int
    skipped: int
    seconds: float
    tokens: Dict[str, int]

    def summary(self) -> str:
        return (
            f"{self.stage}: {self.processed} processed, {self.failed} failed, "
            f"{self.skipped} already done, {self.seconds:.1f}s, "
            f"{self.tokens['prompt_tokens']}+{self.tokens['completion_tokens']} tokens"
        )


def run_stage(
    stage: str,
    records: List[Dict[str, Any]],
    process: ProcessFn,
    *,
    store: StageStore,
    concurrency: int = 1,
    desc: Optional[str] = None,
    meter: Optional[TokenMeter] = None,
) -> StageResult:
    """Run ``process`` over the not-yet-finished ``records`` and persist them."""
    started = time.time()
    pending = store.pending(records)
    skipped = len(records) - len(pending)
    meter = meter or TokenMeter()
    failed = 0
    processed = 0

    def _guarded(record: Dict[str, Any]) -> Dict[str, Any]:
        try:
            result = process(record)
            result.setdefault("error", None)
            return result
        except Exception as exc:  # one bad question must not stop the run
            snippet = f"{type(exc).__name__}: {exc}"[:300]
            if len(pending) <= 5:  # tiny runs: keep the traceback for debugging
                traceback.print_exc()
            return {**base_record(record), "error": snippet, "traceback": traceback.format_exc()[-1500:]}

    if concurrency <= 1:
        with tqdm(total=len(records), initial=skipped, desc=desc or stage, dynamic_ncols=True) as bar:
            for record in pending:
                result = _guarded(record)
                store.append(result)
                processed += 1
                failed += bool(result.get("error"))
                bar.update(1)
    else:
        with ThreadPoolExecutor(max_workers=concurrency) as pool:
            futures = {pool.submit(_guarded, record): record for record in pending}
            with tqdm(total=len(records), initial=skipped, desc=desc or stage, dynamic_ncols=True) as bar:
                for future in as_completed(futures):
                    result = future.result()
                    store.append(result)
                    processed += 1
                    failed += bool(result.get("error"))
                    bar.update(1)

    tokens = meter.as_dict()
    return StageResult(
        stage=stage,
        questions=len(records),
        processed=processed,
        failed=failed,
        skipped=skipped,
        seconds=round(time.time() - started, 2),
        tokens=tokens,
    )


def make_record(record: Dict[str, Any], **updates: Any) -> Dict[str, Any]:
    """Copy a record, apply updates and make sure the identity fields survive."""
    merged = {**record, **updates}
    if not merged.get("question") or not merged.get("db_file"):
        raise ValueError(f"record lost its identity fields: {uid(record)!r}")
    return merged
