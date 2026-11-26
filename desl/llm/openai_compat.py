"""OpenAI-compatible backend used for vLLM, TGI, DeepSeek and SiliconFlow.

Provider quirks are declared data from ``config.ModelSpec.provider``:

``openai``       plain OpenAI-compatible endpoint (local vLLM, TGI).
``deepseek``     adds ``extra_body={"thinking": {"type": "disabled"}}``; the paper's
                 DeepSeek runs disable the reasoning traces so the pipeline sees the
                 same JSON-only answers as the local models.
``siliconflow``  repeats the model id in ``extra_body={"replace": {"model": ...}}``,
                 required by SiliconFlow's batch/chat compatibility layer.
"""

from __future__ import annotations

from typing import Any, Dict, Optional, Sequence

from openai import OpenAI

from .base import BaseClient, ChatResult, estimate_tokens, messages_text


class OpenAICompatibleClient(BaseClient):
    def __init__(
        self,
        *,
        model: str,
        base_url: str,
        api_key: str,
        provider: str = "openai",
        timeout: float = 600.0,
        max_retries: int = 3,
    ) -> None:
        super().__init__(max_retries=max_retries)
        self.name = model
        self.model = model
        self.provider = provider
        self._client = OpenAI(base_url=base_url, api_key=api_key, timeout=timeout)

    # ------------------------------------------------------------------ internals
    def _extra_body(self) -> Optional[Dict[str, Any]]:
        if self.provider == "deepseek":
            return {"thinking": {"type": "disabled"}}
        if self.provider == "siliconflow":
            return {"replace": {"model": self.model}}
        return None

    def _chat_once(
        self,
        messages: Sequence[Dict[str, str]],
        *,
        temperature: Optional[float],
        max_tokens: Optional[int],
        top_p: Optional[float],
    ) -> ChatResult:
        params: Dict[str, Any] = {"model": self.model, "messages": list(messages), "stream": False}
        if temperature is not None:
            params["temperature"] = temperature
        if max_tokens is not None:
            params["max_tokens"] = max_tokens
        if top_p is not None:
            params["top_p"] = top_p
        extra = self._extra_body()
        if extra is not None:
            params["extra_body"] = extra

        completion = self._client.chat.completions.create(**params)
        choice = completion.choices[0]
        text = choice.message.content or ""
        usage = getattr(completion, "usage", None)
        prompt_tokens = getattr(usage, "prompt_tokens", 0) or 0 if usage else 0
        completion_tokens = getattr(usage, "completion_tokens", 0) or 0 if usage else 0
        if not prompt_tokens:
            prompt_tokens = estimate_tokens(messages_text(messages))
        if not completion_tokens:
            completion_tokens = estimate_tokens(text)
        return ChatResult(
            text=text,
            prompt_tokens=int(prompt_tokens),
            completion_tokens=int(completion_tokens),
            model=self.model,
            finish_reason=getattr(choice, "finish_reason", None),
        )
