"""Run manifest: the provenance record written next to every artifact.

``run.json`` answers, for any result directory: which config produced it, with which
code revision, on which host, and what it cost (wall clock and tokens per stage).
It is the machine-readable twin of the paper's experiment table.
"""

from __future__ import annotations

import json
import os
import platform
import socket
import subprocess
import sys
import time
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Optional


@dataclass
class StageStats:
    stage: str
    started_at: str = ""
    finished_at: str = ""
    questions: int = 0
    failed: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    calls: int = 0
    seconds: float = 0.0

    def as_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class RunManifest:
    run_id: str
    created_at: str = ""
    host: str = ""
    python: str = ""
    git_sha: str = ""
    git_dirty: Optional[bool] = None
    config: Dict[str, Any] = field(default_factory=dict)
    stages: Dict[str, Dict[str, Any]] = field(default_factory=dict)
    notes: str = ""
    path: Optional[str] = None

    # ---------------------------------------------------------------- lifecycle
    @classmethod
    def create(cls, run_id: str, artifact_dir: str | Path, config: Dict[str, Any], notes: str = "") -> "RunManifest":
        manifest = cls(
            run_id=run_id,
            created_at=_utc_now(),
            host=socket.gethostname(),
            python=sys.version.split()[0],
            git_sha=_git("rev-parse", "--short", "HEAD"),
            git_dirty=_git_dirty(),
            config=config,
            notes=notes,
        )
        manifest.path = str(Path(artifact_dir) / "run.json")
        manifest.save()
        return manifest

    def start_stage(self, stage: str) -> StageStats:
        stats = StageStats(stage=stage, started_at=_utc_now())
        self.stages[stage] = stats.as_dict()
        self.save()
        return stats

    def finish_stage(self, stats: StageStats) -> None:
        stats.finished_at = _utc_now()
        self.stages[stats.stage] = stats.as_dict()
        self.save()

    def save(self) -> None:
        if not self.path:
            raise RuntimeError("manifest has no path; use RunManifest.create")
        target = Path(self.path)
        target.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            key: value
            for key, value in asdict(self).items()
            if key != "path"
        }
        tmp = target.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, target)


def _utc_now() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def _git(*args: str) -> str:
    try:
        return subprocess.check_output(
            ["git", *args], stderr=subprocess.DEVNULL, text=True
        ).strip()
    except Exception:
        return ""


def _git_dirty() -> Optional[bool]:
    try:
        output = subprocess.check_output(
            ["git", "status", "--porcelain"], stderr=subprocess.DEVNULL, text=True
        )
        return bool(output.strip())
    except Exception:
        return None


class StageTimer:
    """Context manager that records wall clock into a :class:`StageStats`."""

    def __init__(self, stats: StageStats):
        self.stats = stats
        self._t0 = 0.0

    def __enter__(self) -> StageStats:
        self._t0 = time.time()
        return self.stats

    def __exit__(self, *exc_info) -> None:
        self.stats.seconds = round(time.time() - self._t0, 2)
