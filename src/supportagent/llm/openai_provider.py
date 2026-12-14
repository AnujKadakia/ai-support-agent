"""OpenAI adapter using Chat Completions with function calling."""
from __future__ import annotations

import json
import os

from .base import LLMResponse, Provider, ToolCall


class OpenAIProvider(Provider):
    """Also serves any OpenAI-compatible API (e.g. Google Gemini) via base_url + api_key_env in models.yaml."""

    def __init__(self, *a, base_url: str | None = None, api_key_env: str = "OPENAI_API_KEY", **kw):
        super().__init__(*a, **kw)
        try:
            import openai
        except ImportError as e:  # pragma: no cover
            raise RuntimeError("pip install 'supportagent[openai]' to use OpenAI models") from e
        key = os.environ.get(api_key_env)
        if not key:
            raise RuntimeError(f"Set {api_key_env} (see .env.example)")
        self.client = openai.OpenAI(api_key=key, base_url=base_url) if base_url else openai.OpenAI(api_key=key)

    @staticmethod
    def _messages(system: str, messages: list[dict]) -> list[dict]:
        out: list[dict] = [{"role": "system", "content": system}]
        for m in messages:
            if m["role"] == "user":
                out.append({"role": "user", "content": m["content"]})
            elif m["role"] == "assistant":
                msg: dict = {"role": "assistant", "content": m.get("content") or None}
                if m.get("tool_calls"):
                    msg["tool_calls"] = [{"id": tc["id"], "type": "function",
                                          "function": {"name": tc["name"], "arguments": json.dumps(tc["args"])}}
                                         for tc in m["tool_calls"]]
                out.append(msg)
            elif m["role"] == "tool":
                out.append({"role": "tool", "tool_call_id": m["tool_call_id"], "content": m["content"]})
        return out

    def _complete(self, system, messages, tools):
        kwargs = dict(model=self.spec.model, max_completion_tokens=self.max_tokens,
                      messages=self._messages(system, messages))
        # reasoning models (o-series, gpt-5 family) only accept the default temperature
        if not self.spec.model.startswith(("o1", "o3", "o4", "gpt-5")):
            kwargs["temperature"] = self.temperature
        if tools:
            kwargs["tools"] = [{"type": "function", "function": {
                "name": t["name"], "description": t["description"], "parameters": t["parameters"]}} for t in tools]
        r = self.client.chat.completions.create(**kwargs)
        msg = r.choices[0].message
        calls = []
        for tc in msg.tool_calls or []:
            try:
                args = json.loads(tc.function.arguments or "{}")
            except json.JSONDecodeError:
                args = {"_raw": tc.function.arguments}
            calls.append(ToolCall(id=tc.id, name=tc.function.name, args=args))
        u = r.usage
        return LLMResponse(text=(msg.content or "").strip(), tool_calls=calls,
                           input_tokens=getattr(u, "prompt_tokens", 0), output_tokens=getattr(u, "completion_tokens", 0))
