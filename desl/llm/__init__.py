"""Backend construction from configuration."""

from __future__ import annotations

from typing import Dict, Optional

from ..config import ModelSpec
from .base import BaseClient, ChatResult, LLMClient, LLMError, TokenMeter
from .dummy import ScriptedClient
from .openai_compat import OpenAICompatibleClient

__all__ = [
    "BaseClient",
    "ChatResult",
    "LLMClient",
    "LLMError",
    "TokenMeter",
    "ScriptedClient",
    "OpenAICompatibleClient",
    "build_client",
    "build_clients",
]

_CACHE: Dict[str, BaseClient] = {}


def build_client(spec: ModelSpec, *, max_retries: int = 3, cache: bool = True) -> BaseClient:
    """Create (or reuse) the backend described by ``spec``."""
    if spec.provider == "dummy":
        if spec.responses is None:
            return ScriptedClient(name=spec.name)
        if not isinstance(spec.responses, list) or not spec.responses or not all(
            isinstance(reply, str) and reply.strip() for reply in spec.responses
        ):
            raise ValueError("dummy model responses must be a non-empty list of strings")
        replies = iter(spec.responses)

        def next_reply(_messages):
            try:
                return next(replies)
            except StopIteration as exc:
                raise LLMError(f"{spec.name}: exhausted the configured dummy replies") from exc

        return ScriptedClient(name=spec.name, responder=next_reply)
    if spec.responses is not None:
        raise ValueError("model.responses is only supported by the dummy provider")
    key = f"{spec.provider}|{spec.base_url}|{spec.name}"
    if cache and key in _CACHE:
        return _CACHE[key]
    if spec.provider in {"openai", "deepseek", "siliconflow", "vllm", "tgi"}:
        client = OpenAICompatibleClient(
            model=spec.name,
            base_url=spec.base_url,
            api_key=spec.resolved_api_key(),
            provider="openai" if spec.provider in {"vllm", "tgi"} else spec.provider,
            timeout=spec.timeout,
            max_retries=max_retries,
        )
    else:
        raise LLMError(f"unknown provider {spec.provider!r}")
    if cache:
        _CACHE[key] = client
    return client


def build_clients(config, *, max_retries: int = 3) -> Dict[str, BaseClient]:
    """One client per stage (clients are shared when two stages use the same endpoint)."""
    return {
        stage: build_client(config.stage_spec(stage).model, max_retries=max_retries)
        for stage in ("dse", "nssl", "interp", "sql")
    }
