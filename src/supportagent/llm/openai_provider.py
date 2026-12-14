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
                    calls = []
                    for tc in m["tool_calls"]:
                        call = {"id": tc["id"], "type": "function",
                                "function": {"name": tc["name"], "arguments": json.dumps(tc["args"])}}
                        if tc.get("extra"):  # Gemini requires its thought_signature to be echoed back
                            call["extra_content"] = tc["extra"]
                        calls.append(call)
                    msg["tool_calls"] = calls
                out.append(msg)
            elif m["role"] == "tool":
                out.append({"role": "tool", "tool_call_id": m["tool_call_id"], "content": m["content"]})
        return out

    @staticmethod
    def _params(schema: dict, gemini: bool) -> dict:
        # Gemini rejects object schemas with no properties, so give argument-less tools an optional dummy field
        if gemini and not schema.get("properties"):
            return {"type": "object", "properties": {"note": {"type": "string", "description": "Optional; leave empty"}}}
        return schema

    def _complete(self, system, messages, tools):
        gemini = self.spec.provider == "gemini"
        kwargs = dict(model=self.spec.model, messages=self._messages(system, messages))
        # Gemini's OpenAI-compatible endpoint takes max_tokens; OpenAI's newer models want max_completion_tokens
        # On Gemini the limit also covers thinking tokens, so leave room for them (v1 used 1024)
        kwargs["max_tokens" if gemini else "max_completion_tokens"] = max(self.max_tokens, 4096) if gemini else self.max_tokens
        # reasoning models (o-series, gpt-5 family) only accept the default temperature
        if not self.spec.model.startswith(("o1", "o3", "o4", "gpt-5")):
            kwargs["temperature"] = self.temperature
        if self.spec.reasoning_effort:
            kwargs["reasoning_effort"] = self.spec.reasoning_effort
        if tools:
            kwargs["tools"] = [{"type": "function", "function": {
                "name": t["name"], "description": t["description"], "parameters": self._params(t["parameters"], gemini)}}
                for t in tools]
        try:
            r = self.client.chat.completions.create(**kwargs)
        except Exception as e:  # keep the API's explanation, not just the status code
            body = getattr(e, "body", None) or getattr(getattr(e, "response", None), "text", "")
            raise type(e)(f"{e} | {str(body)[:400]}", response=e.response, body=body) if hasattr(e, "response") else e
        if not r.choices:
            return LLMResponse(text="", input_tokens=0, output_tokens=0)
        msg = r.choices[0].message
        calls = []
        for tc in msg.tool_calls or []:
            try:
                args = json.loads(tc.function.arguments or "{}")
            except json.JSONDecodeError:
                args = {"_raw": tc.function.arguments}
            extra = getattr(tc, "extra_content", None)
            if extra is None and getattr(tc, "model_extra", None):
                extra = tc.model_extra.get("extra_content")
            if extra is not None and not isinstance(extra, dict):
                extra = extra.model_dump() if hasattr(extra, "model_dump") else dict(extra)
            calls.append(ToolCall(id=tc.id, name=tc.function.name, args=args, extra=extra))
        return LLMResponse(text=(msg.content or "").strip(), tool_calls=calls,
                           input_tokens=self._usage(r.usage)[0], output_tokens=self._usage(r.usage)[1])

    @staticmethod
    def _usage(u) -> tuple[int, int]:
        """(input, billed output) tokens. Thinking tokens are billed as output, but Gemini's
        OpenAI-compatible endpoint leaves them out of completion_tokens (they only show up in
        total_tokens), so v1 under-counted Flash cost (it recorded $3.03 of agent+simulator+judge spend; Google billed $8.52)."""
        if u is None:
            return 0, 0
        prompt = getattr(u, "prompt_tokens", 0) or 0
        completion = getattr(u, "completion_tokens", 0) or 0
        total = getattr(u, "total_tokens", 0) or 0
        hidden = max(total - prompt - completion, 0)  # 0 for OpenAI, which counts reasoning in completion
        return prompt, completion + hidden
