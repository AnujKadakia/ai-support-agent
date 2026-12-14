"""Provider-neutral message and response types.

Messages use one simple shape across providers:
  {"role": "user", "content": str}
  {"role": "assistant", "content": str, "tool_calls": [ToolCall-as-dict, ...]}
  {"role": "tool", "tool_call_id": str, "name": str, "content": str (JSON)}
Adapters translate to and from each vendor's API.
"""
from __future__ import annotations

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

    def as_dict(self) -> dict:
        return {"id": self.id, "name": self.name, "args": self.args}


@dataclass
class LLMResponse:
    text: str = ""
    tool_calls: list[ToolCall] = field(default_factory=list)
    input_tokens: int = 0
    output_tokens: int = 0
    latency_s: float = 0.0
    model: str = ""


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
            t0 = time.perf_counter()
            try:
                resp = self._complete(system, messages, tools)
                resp.latency_s = round(time.perf_counter() - t0, 3)
                resp.model = self.spec.name
                return resp
            except Exception as e:  # retry on rate limits / transient server errors
                msg = str(e).lower()
                transient = any(s in msg for s in ("rate", "429", "overloaded", "529", "500", "502", "503", "timeout", "temporarily"))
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
    if spec.provider == "openai":
        from .openai_provider import OpenAIProvider
        return OpenAIProvider(spec, temperature, max_tokens)
    raise ValueError(f"Unsupported provider '{spec.provider}'")
