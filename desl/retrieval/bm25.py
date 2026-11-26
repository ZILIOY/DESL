"""BM25 retrieval over local documentation, injected into the SQL prompt.

The paper's retrieval diagnostic indexes SQLite documentation pages, retrieves the top-k
sections for a question and appends them to the translation prompt. This module implements
the retriever; :mod:`scripts.build_doc_index` turns HTML pages into the chunk file it reads.

Two ways to use it:

* **pre-computed** - point ``retrieval.cache_file`` at a JSONL of
  ``{db_file, question, interp_index, chunks:[{page, section, text}]}`` records; lookups are
  then exact and reproducible;
* **live** - leave the cache unset and the retriever scores every chunk per request.
"""

from __future__ import annotations

import json
import math
import re
from collections import Counter
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

from ..prompts.render import reference_block

_TOKEN = re.compile(r"[a-z0-9_]+")


def tokenize(text: str) -> List[str]:
    return _TOKEN.findall(text.lower())


class BM25Index:
    """Minimal Okapi BM25 (k1=1.5, b=0.75) over text chunks."""

    def __init__(self, chunks: Sequence[Dict[str, Any]], *, k1: float = 1.5, b: float = 0.75) -> None:
        self.chunks = list(chunks)
        self.k1, self.b = k1, b
        self._docs = [tokenize(f"{c.get('section', '')} {c.get('text', '')}") for c in self.chunks]
        self._lengths = [len(doc) for doc in self._docs]
        self._avg = (sum(self._lengths) / len(self._lengths)) if self._lengths else 0.0
        self._tf = [Counter(doc) for doc in self._docs]
        df: Counter = Counter()
        for doc in self._docs:
            df.update(set(doc))
        n = max(1, len(self._docs))
        self._idf = {term: math.log(1 + (n - freq + 0.5) / (freq + 0.5)) for term, freq in df.items()}

    @classmethod
    def from_jsonl(cls, path: str | Path) -> "BM25Index":
        chunks = [json.loads(line) for line in Path(path).read_text(encoding="utf-8").splitlines() if line.strip()]
        return cls(chunks)

    def search(self, query: str, *, top_k: int = 3) -> List[Dict[str, Any]]:
        terms = tokenize(query)
        if not terms or not self.chunks:
            return []
        scored = []
        for index, tf in enumerate(self._tf):
            score = 0.0
            length = self._lengths[index] or 1
            for term in terms:
                if term not in tf:
                    continue
                freq = tf[term]
                denom = freq + self.k1 * (1 - self.b + self.b * length / (self._avg or 1))
                score += self._idf.get(term, 0.0) * freq * (self.k1 + 1) / denom
            if score > 0:
                scored.append((score, index))
        scored.sort(reverse=True)
        return [self.chunks[i] for _, i in scored[:top_k]]


class Retriever:
    """Resolves the reference block for one (question, interpretation) pair."""

    def __init__(
        self,
        *,
        index: Optional[BM25Index] = None,
        cache_file: Optional[str] = None,
        top_k: int = 3,
        max_chars: int = 600,
    ) -> None:
        self.index = index
        self.top_k = top_k
        self.max_chars = max_chars
        self._cache: Dict[tuple, List[Dict[str, Any]]] = {}
        if cache_file:
            for line in Path(cache_file).read_text(encoding="utf-8").splitlines():
                if not line.strip():
                    continue
                record = json.loads(line)
                key = (record.get("db_file", ""), record.get("question", ""), record.get("interp_index", 0))
                self._cache[key] = record.get("chunks", [])

    @classmethod
    def from_config(cls, spec) -> "Retriever":
        index = None
        if not spec.cache_file:
            chunk_file = Path(spec.index_dir) / "chunks.jsonl"
            if not chunk_file.exists():
                raise FileNotFoundError(
                    f"retrieval index not found at {chunk_file}; build it with scripts/build_doc_index.py"
                )
            index = BM25Index.from_jsonl(chunk_file)
        return cls(index=index, cache_file=spec.cache_file, top_k=spec.top_k, max_chars=spec.max_chars)

    def render(self, *, db_file: str, question: str, interp_index: int) -> str:
        chunks = self._cache.get((db_file, question, interp_index))
        if chunks is None and self.index is not None:
            chunks = self.index.search(question, top_k=self.top_k)
        return reference_block(chunks or [], top_k=self.top_k, max_chars=self.max_chars)
