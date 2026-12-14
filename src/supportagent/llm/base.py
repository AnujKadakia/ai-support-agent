"""Provider-neutral message and response types.

Messages use one simple shape across providers:
  {"role": "user", "content": str}
  {"role": "assistant", "content": str, "tool_calls": [ToolCall-as-dict, ...]}
  {"role": "tool", "tool_call_id": str, "name": str, "content": str (JSON)}
Adapters translate to and from each vendor's API.
"""
from __future__ import annotations

import os
import threading
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any

from ..config import ModelSpec, model_spec


@dataclass
class ToolCall:
    id: str
    name: str
    args: dict[str, Any]
    extra: dict | None = None  # provider data that must be sent back unchanged (e.g. Gemini thought signatures)

    def as_dict(self) -> dict:
        d = {"id": self.id, "name": self.name, "args": self.args}
        if self.extra:
            d["extra"] = self.extra
        return d


@dataclass
class LLMResponse:
    text: str = ""
    tool_calls: list[ToolCall] = field(default_factory=list)
    input_tokens: int = 0
    output_tokens: int = 0
    latency_s: float = 0.0
    model: str = ""


_RL_LOCK = threading.Lock()
_RL_NEXT: dict[str, float] = {}


def _throttle(key: str) -> None:
    """Global requests-per-minute cap per provider (env SUPPORTAGENT_RPM), for free-tier APIs."""
    rpm = float(os.environ.get("SUPPORTAGENT_RPM", "0") or 0)
    if rpm <= 0:
        return
    with _RL_LOCK:
        now = time.monotonic()
        start = max(now, _RL_NEXT.get(key, 0.0))
        _RL_NEXT[key] = start + 60.0 / rpm
    if start > now:
        time.sleep(start - now)


class QuotaExhausted(RuntimeError):
    """Daily quota is used up: stop the run instead of recording fake failures."""


class Provider(ABC):
    def __init__(self, spec: ModelSpec, temperature: float = 0.0, max_tokens: int = 1024):
        self.spec = spec
        self.temperature = temperature
        self.max_tokens = max_tokens

    @abstractmethod
    def _complete(self, system: str, messages: list[dict], tools: list[dict] | None) -> LLMResponse: ...

    def complete(self, system: str, messages: list[dict], tools: list[dict] | None = None,
                 retries: int = 4) -> LLMResponse:
        delay = 2.0
        for attempt in range(retries + 1):
            if self.spec.provider != "mock":
                _throttle(self.spec.provider)
            t0 = time.perf_counter()
            try:
                resp = self._complete(system, messages, tools)
                resp.latency_s = round(time.perf_counter() - t0, 3)
                resp.model = self.spec.name
                return resp
            except Exception as e:  # retry on rate limits / transient server errors
                msg = str(e).lower()
                if ("per day" in msg or "perday" in msg or "spending cap" in msg or "spend cap" in msg
                        or ("quota" in msg and "exceeded" in msg and "minute" not in msg)):
                    raise QuotaExhausted(str(e)[:300]) from e
                transient = any(s in msg for s in ("rate", "429", "overloaded", "529", "500", "502", "503", "timeout", "timed out", "temporarily", "unavailable"))
                if attempt >= retries or not transient:
                    raise
                time.sleep(delay)
                delay *= 2
        raise RuntimeError("unreachable")

    def cost(self, r: LLMResponse) -> float:
        return self.spec.cost(r.input_tokens, r.output_tokens)


def get_provider(name: str, temperature: float = 0.0, max_tokens: int = 1024, role: str = "agent") -> Provider:
    """Build a provider from a model name in data/models.yaml.

    `role` lets the offline mock behave as an agent, a simulated customer, or a judge.
    """
    spec = model_spec(name)
    if spec.provider == "mock":
        from .mock import MockProvider
        return MockProvider(spec, role=role)
    if spec.provider == "anthropic":
        from .anthropic_provider import AnthropicProvider
        return AnthropicProvider(spec, temperature, max_tokens)
    if spec.provider in ("openai", "gemini"):
        from .openai_provider import OpenAIProvider
        return OpenAIProvider(spec, temperature, max_tokens, base_url=spec.base_url,
                              api_key_env=spec.api_key_env or "OPENAI_API_KEY")
    raise ValueError(f"Unsupported provider '{spec.provider}'")
