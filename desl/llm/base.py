"""LLM client abstraction.

The pipeline only ever calls :meth:`LLMClient.chat` with OpenAI-style messages, so a
local vLLM server, the DeepSeek API, SiliconFlow, or an offline scripted stub are
interchangeable. Every call reports token usage so stage costs are measured rather than
guessed (paper Table 12).
"""

from __future__ import annotations

import threading
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Protocol, Sequence


class LLMError(RuntimeError):
    """Raised when a backend cannot produce a completion after all retries."""


@dataclass
class ChatResult:
    text: str
    prompt_tokens: int = 0
    completion_tokens: int = 0
    model: str = ""
    finish_reason: Optional[str] = None

    @property
    def total_tokens(self) -> int:
        return self.prompt_tokens + self.completion_tokens


class LLMClient(Protocol):
    """Minimal chat interface shared by every backend."""

    name: str

    def chat(
        self,
        messages: Sequence[Dict[str, str]],
        *,
        temperature: Optional[float] = None,
        max_tokens: Optional[int] = None,
        top_p: Optional[float] = None,
    ) -> ChatResult:
        ...


@dataclass
class TokenMeter:
    """Thread-safe running totals for one stage."""

    calls: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    def add(self, result: ChatResult) -> None:
        with self._lock:
            self.calls += 1
            self.prompt_tokens += result.prompt_tokens
            self.completion_tokens += result.completion_tokens

    def as_dict(self) -> Dict[str, int]:
        with self._lock:
            return {
                "calls": self.calls,
                "prompt_tokens": self.prompt_tokens,
                "completion_tokens": self.completion_tokens,
            }


def estimate_tokens(text: str) -> int:
    """Rough fallback when a backend omits usage (≈4 chars per token for English+SQL)."""
    return max(1, len(text) // 4)


class BaseClient:
    """Shared retry/accounting plumbing for HTTP-backed clients."""

    name: str = "base"

    def __init__(self, *, max_retries: int = 3, backoff_seconds: float = 2.0) -> None:
        if max_retries < 1:
            raise ValueError("max_retries is the total number of attempts and must be at least 1")
        self.max_retries = max_retries
        self.backoff_seconds = backoff_seconds
        self.meter = TokenMeter()

    # subclasses implement the single-shot call
    def _chat_once(
        self,
        messages: Sequence[Dict[str, str]],
        *,
        temperature: Optional[float],
        max_tokens: Optional[int],
        top_p: Optional[float],
    ) -> ChatResult:
        raise NotImplementedError

    def chat(
        self,
        messages: Sequence[Dict[str, str]],
        *,
        temperature: Optional[float] = None,
        max_tokens: Optional[int] = None,
        top_p: Optional[float] = None,
    ) -> ChatResult:
        last_error: Optional[Exception] = None
        for attempt in range(1, self.max_retries + 1):
            try:
                result = self._chat_once(
                    messages, temperature=temperature, max_tokens=max_tokens, top_p=top_p
                )
            except Exception as exc:  # network / rate limit / server hiccup
                last_error = exc
                if attempt == self.max_retries:
                    break
                import time

                time.sleep(self.backoff_seconds * attempt)
                continue
            if not result.text or not result.text.strip():
                last_error = LLMError(f"{self.name}: empty completion (attempt {attempt})")
                if attempt == self.max_retries:
                    break
                import time

                time.sleep(self.backoff_seconds * attempt)
                continue
            self.meter.add(result)
            return result
        raise LLMError(f"{self.name}: giving up after {self.max_retries} attempts: {last_error}")


def messages_text(messages: Sequence[Dict[str, str]]) -> str:
    return "\n".join(message.get("content", "") for message in messages)
