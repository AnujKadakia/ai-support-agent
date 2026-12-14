"""Anthropic (Claude) adapter using the Messages API with tool use."""
from __future__ import annotations

import os

from .base import LLMResponse, Provider, ToolCall


class AnthropicProvider(Provider):
    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        try:
            import anthropic
        except ImportError as e:  # pragma: no cover
            raise RuntimeError("pip install 'supportagent[anthropic]' to use Claude models") from e
        if not os.environ.get("ANTHROPIC_API_KEY"):
            raise RuntimeError("Set ANTHROPIC_API_KEY (see .env.example)")
        self.client = anthropic.Anthropic()

    @staticmethod
    def _messages(messages: list[dict]) -> list[dict]:
        out: list[dict] = []
        for m in messages:
            if m["role"] == "user":
                out.append({"role": "user", "content": m["content"]})
            elif m["role"] == "assistant":
                blocks: list[dict] = []
                if m.get("content"):
                    blocks.append({"type": "text", "text": m["content"]})
                for tc in m.get("tool_calls", []):
                    blocks.append({"type": "tool_use", "id": tc["id"], "name": tc["name"], "input": tc["args"]})
                out.append({"role": "assistant", "content": blocks or [{"type": "text", "text": "(no response)"}]})
            elif m["role"] == "tool":
                block = {"type": "tool_result", "tool_use_id": m["tool_call_id"], "content": m["content"]}
                if out and out[-1]["role"] == "user" and isinstance(out[-1]["content"], list):
                    out[-1]["content"].append(block)
                else:
                    out.append({"role": "user", "content": [block]})
        return out

    def _complete(self, system, messages, tools):
        kwargs = dict(model=self.spec.model, max_tokens=self.max_tokens, temperature=self.temperature,
                      system=system, messages=self._messages(messages))
        if tools:
            kwargs["tools"] = [{"name": t["name"], "description": t["description"], "input_schema": t["parameters"]}
                               for t in tools]
        r = self.client.messages.create(**kwargs)
        text, calls = [], []
        for b in r.content:
            if b.type == "text":
                text.append(b.text)
            elif b.type == "tool_use":
                calls.append(ToolCall(id=b.id, name=b.name, args=dict(b.input or {})))
        return LLMResponse(text="".join(text).strip(), tool_calls=calls,
                           input_tokens=r.usage.input_tokens, output_tokens=r.usage.output_tokens)
