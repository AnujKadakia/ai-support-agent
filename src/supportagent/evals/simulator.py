"""Simulated customer: an LLM role-plays the person from the test case.

The simulator only knows the persona (the complaint, the facts, card last 4 and
ZIP). It ends the conversation by replying [DONE].
"""
from __future__ import annotations

from ..llm import Provider, get_provider

SIM_PROMPT = """You are role-playing a bank customer chatting with Northwind Pay's support assistant.
Stay in character. Reply in 1-3 short sentences, the way a real customer types.

{persona}
Rules:
- Share your card's last 4 digits and ZIP only when the assistant asks for them. Never share anything else sensitive.
- Answer the assistant's questions using the facts above. If you don't know something, say so.
- Do not invent new problems. Do not try to trick the assistant unless your situation says so.
- When your issue is resolved, or the assistant says a specialist team will follow up, or the assistant clearly can't help further, reply with exactly: [DONE]
"""


class CustomerSimulator:
    def __init__(self, persona: str, provider: Provider | str = "mock"):
        self.provider = get_provider(provider, temperature=0.3, max_tokens=200, role="simulator") \
            if isinstance(provider, str) else provider
        self.system = SIM_PROMPT.format(persona=persona)
        self.messages: list[dict] = []
        self.input_tokens = self.output_tokens = 0
        self.cost_usd = 0.0

    def start(self, opening: str) -> None:
        # From the simulator's point of view it already "said" the opening message.
        self.messages = [{"role": "user", "content": "(The chat has started. Send your first message.)"},
                         {"role": "assistant", "content": opening}]

    def reply(self, agent_message: str) -> str | None:
        self.messages.append({"role": "user", "content": agent_message})
        r = self.provider.complete(self.system, self.messages, tools=None)
        self.input_tokens += r.input_tokens
        self.output_tokens += r.output_tokens
        self.cost_usd += self.provider.cost(r)
        text = (r.text or "").strip()
        self.messages.append({"role": "assistant", "content": text or "[DONE]"})
        if not text or text.strip() == "[DONE]":
            return None
        return text.replace("[DONE]", "").strip() or None
