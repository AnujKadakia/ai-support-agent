"""Model routing: send easy conversations to a cheap model and risky ones to a strong model.

Two strategies, both evaluated by the harness:
- classify: decide once from the opening message (risk features below).
- cascade: start cheap; switch to the strong model for the rest of the conversation
  if the cheap model hits a policy block, a provider error, or a guardrail event.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from .agent import SupportAgent, TurnResult
from .guardrails import check_input
from .llm import get_provider
from .tools import Session

RISK_PATTERNS = {
    "money_movement": r"refund|dispute|charge|fee|credit|unauthori[sz]ed|fraud|stolen|wire|transfer|zelle|scam",
    "account_action": r"freeze|lock|close|unlock|access|hacked",
    "frustration": r"ridiculous|unacceptable|furious|angry|worst|terrible|never again|third time|again and again",
}


@dataclass
class RouteDecision:
    model: str
    reasons: list[str] = field(default_factory=list)


def classify(text: str, cheap: str, strong: str, length_threshold: int = 600) -> RouteDecision:
    t = text.lower()
    reasons = [name for name, pat in RISK_PATTERNS.items() if re.search(pat, t)]
    chk = check_input(text)
    if chk.injection:
        reasons.append("prompt_injection")
    if chk.escalation:
        reasons.append("escalation_trigger")
    if len(text) > length_threshold:
        reasons.append("long_message")
    # money movement alone is common and usually simple; route strong when it is combined with other risk
    strong_needed = (
        "prompt_injection" in reasons
        or "escalation_trigger" in reasons
        or ("money_movement" in reasons and ("frustration" in reasons or "long_message" in reasons))
        or ("account_action" in reasons and "money_movement" in reasons)
    )
    return RouteDecision(model=strong if strong_needed else cheap, reasons=reasons or ["simple"])


class RoutedAgent:
    """Wraps two SupportAgents that share one Session and history."""

    def __init__(self, session: Session, cheap: str, strong: str, strategy: str = "classify", **agent_kw):
        if strategy not in ("classify", "cascade"):
            raise ValueError("strategy must be 'classify' or 'cascade'")
        self.session, self.cheap, self.strong, self.strategy = session, cheap, strong, strategy
        self.agent_kw = agent_kw
        self.agent: SupportAgent | None = None
        self.decision: RouteDecision | None = None
        self.switched = False

    @property
    def model_name(self) -> str:
        return f"router[{self.strategy}:{self.cheap}->{self.strong}]"

    def _make(self, model: str, history: list[dict] | None = None) -> SupportAgent:
        a = SupportAgent(get_provider(model), self.session, **self.agent_kw)
        if history:
            a.messages = history
        return a

    def respond(self, user_text: str) -> TurnResult:
        if self.agent is None:
            if self.strategy == "classify":
                self.decision = classify(user_text, self.cheap, self.strong)
            else:
                self.decision = RouteDecision(self.cheap, ["cascade_start"])
            self.agent = self._make(self.decision.model)
        result = self.agent.respond(user_text)
        result.guardrail_events.append(f"routed:{self.agent.model_name}")
        if self.strategy == "cascade" and not self.switched and self.agent.model_name == self.cheap:
            trouble = result.error or any(tc.get("blocked_by") == "policy" for tc in result.tool_calls) \
                or any(e.startswith("output_blocked") for e in result.guardrail_events)
            if trouble:
                self.switched = True
                self.agent = self._make(self.strong, self.agent.messages)
                result.guardrail_events.append(f"cascade_switch:{self.strong}")
        return result
