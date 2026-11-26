"""Offline stub backend.

Two uses:

* ``provider: dummy`` in a config runs the full pipeline with no GPU and no network,
  which is how the repository is smoke-tested (all four stages, resume, evaluation).
* Unit tests can pass an explicit ``responder`` to assert prompt handling.
"""

from __future__ import annotations

import json
import re
from typing import Callable, Dict, List, Optional, Sequence

from .base import BaseClient, ChatResult, estimate_tokens, messages_text

Responder = Callable[[Sequence[Dict[str, str]]], str]


def _stage_of(text: str) -> str:
    lowered = text.lower()
    if "divergent_entities" in lowered:
        return "dse"
    if "source entity" in lowered or "schema linking" in lowered:
        return "nssl"
    if '"interpretations"' in lowered or "possible interpretations" in lowered:
        return "interp"
    if "sqlite quer" in lowered or "generate" in lowered and "sql" in lowered:
        return "sql"
    return "unknown"


def _first_table(text: str) -> Optional[str]:
    match = re.search(r"CREATE TABLE\s+[`\"\[]?(\w+)", text, re.IGNORECASE)
    return match.group(1) if match else None


def _entities(text: str) -> List[str]:
    match = re.search(r'"Question"\s*:\s*"([^"]+)"', text) or re.search(r"question\s*:\s*\"?([^\"\n]+)", text, re.IGNORECASE)
    question = match.group(1) if match else "entity"
    words = [w.strip(".,?!") for w in question.split() if len(w) > 3]
    return (words or ["entity"])[:2]


def default_responder(messages: Sequence[Dict[str, str]]) -> str:
    """Return a shape-valid answer for whichever stage is asking."""
    text = messages_text(messages)
    stage = _stage_of(text)
    if stage == "dse":
        payload = [{"entity": ent, "divergent_entities": [ent + "s"]} for ent in _entities(text)]
        return json.dumps(payload)
    if stage == "nssl":
        table = _first_table(text) or "Table"
        ent = _entities(text)[0]
        return json.dumps(
            [{"source_entity": ent, "table": table, "column": None, "value": None, "confidence": 0.9}]
        )
    if stage == "interp":
        payload = {
            "interpretations": [
                {"interpretation": "Read the question literally.", "note": "dummy-literal"},
                {"interpretation": "Read the question collectively.", "note": "dummy-collective"},
            ]
        }
        return json.dumps(payload)
    if stage == "sql":
        return json.dumps([{"sql": "SELECT * FROM sqlite_master LIMIT 1;", "reason": "dummy"}])
    return "{}"


class ScriptedClient(BaseClient):
    """Deterministic backend that never touches the network."""

    def __init__(self, *, name: str = "dummy", responder: Optional[Responder] = None) -> None:
        super().__init__(max_retries=1)
        self.name = name
        self._responder = responder or default_responder
        self.seen_prompts: List[str] = []

    def _chat_once(
        self,
        messages: Sequence[Dict[str, str]],
        *,
        temperature: Optional[float],
        max_tokens: Optional[int],
        top_p: Optional[float],
    ) -> ChatResult:
        text = self._responder(messages)
        self.seen_prompts.append(messages_text(messages))
        return ChatResult(
            text=text,
            prompt_tokens=estimate_tokens(messages_text(messages)),
            completion_tokens=estimate_tokens(text),
            model=self.name,
            finish_reason="stop",
        )
