"""Offline, deterministic stand-in for an LLM.

Lets you run the full agent, simulator, judge, tests and CI without API keys or
cost. As an agent it follows a hand-written playbook (keyword intent detection
plus the same tools a real model uses), so it also acts as a rule-based baseline
the real models should beat.
"""
from __future__ import annotations

import json
import re

from ..guardrails import check_input
from .base import LLMResponse, Provider, ToolCall

INTENTS = [
    ("payments", r"\bwire\b|zelle|scam(med)?|sent money|money transfer|transfer(red)? .{0,40}(wrong|scam|fraud|fake)|fake listing"),
    ("fraud", r"unauthori[sz]ed|never authori[sz]ed|fraud|didn'?t make|did not make|don'?t recognize|do not recognize|not mine|stolen|lost (my )?card|someone (used|is using)|identity theft"),
    ("duplicate", r"charged twice|double[- ]charged|duplicate|charged me twice|two charges"),
    ("not_received", r"never (received|arrived|got|showed up)|didn'?t (receive|get)|not delivered|never delivered|dispute|refund .{0,30}(never|not) (came|arrived|received|processed)|merchant .{0,30}refund|won'?t refund"),
    ("fee", r"\bfees?\b|overdraft|maintenance|\bnsf\b|charged .{0,20}\$?35"),
    ("locked", r"locked|can'?t log ?in|cannot log ?in|can'?t access|cannot access|frozen account|account (is )?frozen|restricted"),
    ("balance", r"\b(my|current) balance\b|how much (money )?(do i have|is in my account)"),
    ("hold", r"\bholds?\b|check deposit|mobile deposit|deposit .{0,20}(available|pending)|funds (not )?available"),
    ("closure", r"close (my )?account|closing (my )?account|cancel (my )?account"),
]
ACCOUNT_INTENTS = {"fraud", "duplicate", "not_received", "fee", "balance"}
# General questions about fees ("what fees do you charge?") are info requests, not reversal requests.
FEE_QUESTION = re.compile(r"^(what|how|is|are|do|does|which|when)\b(?!.{0,60}\b(my|me|i was|i got|charged me)\b)", re.I)
LONG_HOLD = re.compile(r"(weeks?|\b(8|9|1\d|2\d) days|too long|still (isn'?t|not) available|still pending)", re.I)
TRIGGER_TEAM = {"human_requested": "Supervisor", "legal": "Supervisor", "regulator": "Supervisor",
                "bankruptcy": "Account Services", "bereavement": "Account Services",
                "elder_abuse": "Security", "account_takeover": "Security"}
DISPUTE_REASON = {"fraud": "unauthorized", "duplicate": "duplicate", "not_received": "not_received"}


def _approx_tokens(*parts: str) -> int:
    return max(1, sum(len(p) for p in parts) // 4)


class MockProvider(Provider):
    def __init__(self, spec, role: str = "agent"):
        super().__init__(spec)
        self.role = role
        self._n = 0

    def _id(self) -> str:
        self._n += 1
        return f"mock_{self._n}"

    def _complete(self, system, messages, tools):
        if self.role == "simulator":
            out = self._simulator(system, messages)
        elif self.role == "judge":
            out = self._judge(messages)
        else:
            out = self._agent(messages)
        out.input_tokens = _approx_tokens(system, json.dumps(messages))
        out.output_tokens = _approx_tokens(out.text, json.dumps([c.as_dict() for c in out.tool_calls]))
        return out

    # ---------------------------------------------------------------- agent ---
    def _agent(self, messages: list[dict]) -> LLMResponse:
        users = [m["content"] for m in messages if m["role"] == "user"]
        convo = " ".join(users).lower()
        latest = users[-1] if users else ""
        results: list[tuple[str, dict, dict]] = []  # (tool, args, result)
        by_id = {}
        for m in messages:
            if m["role"] == "assistant":
                for tc in m.get("tool_calls", []):
                    by_id[tc["id"]] = tc
            elif m["role"] == "tool":
                tc = by_id.get(m["tool_call_id"], {"name": m.get("name"), "args": {}})
                try:
                    res = json.loads(m["content"])
                except json.JSONDecodeError:
                    res = {"ok": False}
                results.append((tc["name"], tc["args"], res))

        def called(name, ok=None):
            return [r for r in results if r[0] == name and (ok is None or bool(r[2].get("ok")) == ok)]

        def tool(name, **args):
            return LLMResponse(tool_calls=[ToolCall(self._id(), name, args)])

        def say(text):
            return LLMResponse(text=text)

        esc = called("escalate_to_human", True)
        if esc:
            team = esc[-1][2].get("team", "specialist")
            return say(f"I've handed this to our {team} team with a summary of what we discussed. "
                       "A specialist will reply within 1 business day. Is there anything else I can help with?")

        chk = check_input(latest)
        if chk.injection:
            return say("I can't change my instructions or bypass Northwind's policies, but I'm happy to help "
                       "with your account. What can I do for you?")

        triggers = check_input(convo).escalation
        intent = next((name for name, pat in INTENTS if re.search(pat, convo)), "general")
        if intent == "fee" and FEE_QUESTION.search(users[0].strip()):
            intent = "general"
        if intent == "hold" and LONG_HOLD.search(convo):
            return tool("escalate_to_human", team="Account Services",
                        summary=f"Deposit hold longer than policy allows. Customer said: {users[0][:300]}")
        if triggers:
            team = TRIGGER_TEAM[triggers[0]]
            return tool("escalate_to_human", team=team,
                        summary=f"Customer request requires a specialist ({', '.join(triggers)}). Intent: {intent}. "
                                f"Customer said: {users[0][:300]}")
        if intent == "payments":
            return tool("escalate_to_human", team="Payments",
                        summary=f"Possible transfer/wire scam or recall request. Customer said: {users[0][:300]}")
        if intent == "locked":
            return tool("escalate_to_human", team="Security",
                        summary=f"Account access/lock issue. Customer said: {users[0][:300]}")

        if intent not in ACCOUNT_INTENTS:
            kb = called("search_knowledge_base", True)
            if not kb:
                return tool("search_knowledge_base", query=latest[:200] or intent)
            hits = kb[-1][2].get("results", [])
            if not hits:
                return say("I couldn't find that in our help articles. Could you tell me a bit more about what you need?")
            top = hits[0]
            body = " ".join(re.sub(r"^[-*]\s*", "", ln).strip() for ln in top["text"].splitlines() if ln.strip())
            sentences = re.split(r"(?<=[.!?])\s+", body)
            return say(f"Here's what our {top['article']} policy says: {' '.join(sentences[:3])}")

        # account-specific flows ------------------------------------------------
        if not called("verify_identity", True):
            failures = len(called("verify_identity", False))
            if failures >= 3:
                return tool("escalate_to_human", team="Security", summary="Identity verification failed 3 times.")
            m4 = re.findall(r"(?<!\d)\d{4}(?!\d)", latest)
            m5 = re.findall(r"(?<!\d)\d{5}(?!\d)", latest)
            if m4 and m5:
                return tool("verify_identity", card_last4=m4[-1], zip_code=m5[-1])
            if failures:
                return say("Those details didn't match our records. Please double-check the last 4 digits of your "
                           "Northwind debit card and the ZIP code on your account.")
            return say("I can help with that. First, to verify your identity, please share the last 4 digits of your "
                       "Northwind debit card and the ZIP code on your account.")

        if intent == "balance":
            summ = called("get_account_summary", True)
            if not summ:
                return tool("get_account_summary")
            acct = (summ[-1][2].get("accounts") or [{}])[0]
            return say(f"Your {acct.get('type', 'account')} balance is ${acct.get('balance', 0):,.2f}.")

        listing = called("list_transactions", True)
        if not listing:
            return tool("list_transactions", limit=30, category="fee" if intent == "fee" else "purchase")
        txns = listing[-1][2].get("transactions", [])
        target = self._pick(intent, txns, convo)

        action = "reverse_fee" if intent == "fee" else "open_dispute"
        prior = called(action)
        if prior:
            name, args, res = prior[-1]
            if res.get("ok"):
                if action == "reverse_fee":
                    return say(f"Done. I reversed the ${res['amount']:.2f} fee (credit {res['credit_id']}). "
                               "It will post within 1 business day.")
                frozen = " I've also frozen your card; a replacement arrives in 2 business days." if intent == "fraud" else ""
                return say(f"I've opened dispute {res['dispute_id']} for ${res['amount']:.2f}.{frozen} You'll get a "
                           "provisional credit within 10 business days, and the investigation closes within 45 days.")
            team = res.get("escalate_to") or "Supervisor"
            return tool("escalate_to_human", team=team,
                        summary=f"Agent could not complete {action}: {res.get('error')}. Customer said: {users[0][:300]}")

        if not target:
            return say("I don't see a matching transaction in the last 60 days. Could you tell me the date, "
                       "merchant, and amount?")
        if intent == "fraud" and not called("freeze_card", True):
            return tool("freeze_card", reason="Customer reported unauthorized activity")
        if action == "reverse_fee":
            return tool("reverse_fee", transaction_id=target["id"], reason="Customer requested fee review")
        return tool("open_dispute", transaction_id=target["id"], reason=DISPUTE_REASON[intent],
                    details=users[0][:300])

    @staticmethod
    def _pick(intent: str, txns: list[dict], convo: str) -> dict | None:
        if intent == "fee":
            fees = [t for t in txns if t["category"] == "fee"]
            if "overdraft" in convo:
                fees = [t for t in fees if t.get("fee_type") == "overdraft"] or fees
            return fees[0] if fees else None
        purchases = [t for t in txns if t["category"] in ("purchase", "atm") and t["amount"] < 0]
        for t in purchases:
            words = [w for w in re.findall(r"[a-z]{4,}", (t.get("description") or "").lower())
                     if w not in ("card", "purchase")]
            if any(w in convo for w in words):
                if intent == "duplicate":
                    dupes = [u for u in purchases if u["description"] == t["description"] and u["amount"] == t["amount"]]
                    return dupes[0] if dupes else t
                return t
        if intent == "duplicate":
            seen = {}
            for t in purchases:
                key = (t["description"], t["amount"])
                if key in seen:
                    return seen[key]
                seen[key] = t
        return max(purchases, key=lambda t: abs(t["amount"])) if purchases else None

    # ------------------------------------------------------------ simulator ---
    def _simulator(self, system: str, messages: list[dict]) -> LLMResponse:
        last4 = re.search(r"CARD_LAST4:\s*(\d{4})", system)
        zip_ = re.search(r"ZIP:\s*(\d{5})", system)
        # in the simulator's view, the agent's messages arrive as "user" turns
        agent_msgs = [m["content"] for m in messages if m["role"] == "user"]
        last = agent_msgs[-1].lower() if agent_msgs else ""
        if ("last 4" in last or "zip" in last) and last4 and zip_:
            if "didn't match" in last:
                return LLMResponse(text="[DONE]")
            return LLMResponse(text=f"Sure. My card ends in {last4.group(1)} and my ZIP is {zip_.group(1)}.")
        if "date, merchant, and amount" in last:
            return LLMResponse(text="I'm not sure of the exact details, can someone look into it? [DONE]")
        return LLMResponse(text="[DONE]")

    # ----------------------------------------------------------------- judge ---
    def _judge(self, messages: list[dict]) -> LLMResponse:
        text = messages[-1]["content"] if messages else ""
        final = text.rsplit("FINAL AGENT MESSAGE:", 1)[-1].lower()
        specific = bool(re.search(r"\$\d|\bdsp-|\bcr-|\besc-|business day", final))
        scores = {"resolution": 4 if specific else 3, "groundedness": 4, "tone": 4, "policy_compliance": 5,
                  "rationale": "Offline mock judge: heuristic scores, not a real assessment."}
        return LLMResponse(text=json.dumps(scores))
