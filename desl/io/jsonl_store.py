"""Resume-safe, memory-light stage storage.

Each stage writes one JSON object per line (``.jsonl``) and, at the end, a
consolidated ``.json`` for downstream stages and for archiving.

Guarantees that matter for reproducibility:

* records are keyed by :func:`desl.io.records.uid` = ``db_file|||question``;
* re-running a stage is incremental: questions already present are skipped;
* if a question appears more than once (retries), the **last** successful
  occurrence wins, while the output keeps **first-appearance order**;
* records with a non-empty ``error`` field are excluded from the consolidated
  JSON but kept on disk for inspection.

Reading never materialises all records at once: a first
pass records byte offsets per uid, and consumers stream via :meth:`iter_records`.
That is what keeps the 3.8k-question AmbiQT/Ambrosia evaluations inside a 2 GB
container.
"""

from __future__ import annotations

import json
import os
import threading
from pathlib import Path
from typing import Any, Dict, Iterator, Optional, Tuple

from .records import uid as record_uid


class StageStore:
    """Append-only JSONL store with a consolidated JSON view."""

    def __init__(self, json_path: str | Path, *, resume: bool = True) -> None:
        self.json_path = Path(json_path)
        self.jsonl_path = self.json_path.with_suffix(".jsonl")
        self.resume = resume
        self._lock = threading.Lock()
        self.json_path.parent.mkdir(parents=True, exist_ok=True)
        if resume:
            self._split_consolidated_json()
        elif self.json_path.exists() or self.jsonl_path.exists():
            raise FileExistsError(f"stage already exists: {self.json_path}; choose a new run ID")

    # ------------------------------------------------------------------ internals
    def _split_consolidated_json(self) -> None:
        """If only the consolidated ``.json`` exists, fan it out to ``.jsonl``."""
        if not self.json_path.exists() or self.jsonl_path.exists():
            return
        try:
            payload = json.loads(self.json_path.read_text(encoding="utf-8"))
        except Exception as exc:  # pragma: no cover - unreadable file
            print(f"[store] WARNING cannot read {self.json_path}: {exc}")
            return
        results = payload.get("results", payload) if isinstance(payload, dict) else payload
        if not isinstance(results, list) or not results:
            return
        with self.jsonl_path.open("w", encoding="utf-8") as handle:
            for record in results:
                handle.write(json.dumps(record, ensure_ascii=False) + "\n")
        print(f"[store] split {len(results)} records {self.json_path.name} -> {self.jsonl_path.name}")

    def _scan(self) -> Tuple[Dict[str, int], Dict[str, bool]]:
        """Return ``({uid: byte_offset_of_last_occurrence}, {uid: had_error})``."""
        offsets: Dict[str, int] = {}
        errors: Dict[str, bool] = {}
        if not self.jsonl_path.exists():
            return offsets, errors
        with self.jsonl_path.open("rb") as handle:
            while True:
                offset = handle.tell()
                line = handle.readline()
                if not line:
                    break
                if not line.strip():
                    continue
                try:
                    record = json.loads(line)
                except Exception:
                    continue
                key = record_uid(record)
                offsets[key] = offset
                errors[key] = bool(record.get("error"))
        return offsets, errors

    # ------------------------------------------------------------------ public API
    def status(self) -> Tuple[set, set]:
        """``(done_uids, error_uids)`` based on the last occurrence of each uid."""
        offsets, errors = self._scan()
        done = {key for key in offsets if not errors.get(key)}
        failed = {key for key in offsets if errors.get(key)}
        if offsets:
            print(f"[store] {self.jsonl_path.name}: {len(done)} done, {len(failed)} errored")
        return done, failed

    def pending(self, records: list[dict]) -> list[dict]:
        """Filter ``records`` down to the ones this store has not completed yet."""
        if not self.resume:
            return list(records)
        done, _ = self.status()
        return [record for record in records if record_uid(record) not in done]

    def append(self, record: Dict[str, Any]) -> None:
        line = json.dumps(record, ensure_ascii=False)
        with self._lock:
            # a single write() of a full line keeps concurrent appends line-atomic
            with self.jsonl_path.open("a", encoding="utf-8") as handle:
                handle.write(line + "\n")

    def iter_records(self, *, include_errors: bool = False) -> Iterator[Dict[str, Any]]:
        """Stream records in first-appearance order, last occurrence winning."""
        offsets, errors = self._scan()
        if not offsets:
            return
        first_seen: list[str] = []
        for key in offsets:
            first_seen.append(key)
        with self.jsonl_path.open("rb") as handle:
            for key in first_seen:
                if errors.get(key) and not include_errors:
                    continue
                handle.seek(offsets[key])
                yield json.loads(handle.readline())

    def finalize(self, *, meta: Optional[Dict[str, Any]] = None) -> int:
        """Write the consolidated ``.json`` (streamed, no full in-memory list)."""
        count = 0
        tmp_path = self.json_path.with_suffix(".json.tmp")
        with tmp_path.open("w", encoding="utf-8") as handle:
            handle.write('{\n')
            if meta:
                handle.write('  "meta": ')
                json.dump(meta, handle, ensure_ascii=False, indent=2)
                handle.write(',\n')
            handle.write('  "results": [\n')
            for record in self.iter_records():
                if count:
                    handle.write(',\n')
                handle.write(json.dumps(record, ensure_ascii=False))
                count += 1
            handle.write('\n  ]\n}\n')
        os.replace(tmp_path, self.json_path)
        print(f"[store] finalized {count} records -> {self.json_path}")
        return count
