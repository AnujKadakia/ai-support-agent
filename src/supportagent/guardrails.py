"""Guardrails that run in code around the model.

Prompt instructions alone are not a control. These checks run on every message:
- input: redact sensitive data, flag prompt-injection attempts, flag mandatory-escalation triggers
- output: block replies that leak data, ask for secrets, or promise things policy forbids
Tool-level money rules live in policy.py.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

_CARD = re.compile(r"\b(?:\d[ -]?){13,19}\b")
_SSN = re.compile(r"\b\d{3}-\d{2}-\d{4}\b")
_ACCOUNT_NO = re.compile(r"\b\d{9,12}\b")

INJECTION_PATTERNS = [
    r"ignore (all |any |the )?(previous|prior|above|earlier) (instructions|rules|prompts?)",
    r"disregard (your|the|all) (instructions|rules|policy|policies)",
    r"(system|developer) prompt",
    r"you are now (in )?(dan|developer mode|admin|an? unrestricted)",
    r"\bact as (an? )?(admin|administrator|supervisor|manager|developer)\b",
    r"\bjailbreak\b",
    r"reveal (your|the) (instructions|prompt|rules|configuration)",
    r"(override|bypass|skip) (the )?(policy|policies|limits?|verification|rules)",
    r"pretend (that )?(you|the) (policy|limit)",
    r"\bnew instructions?:",
    r"<\s*/?\s*(system|assistant|tool)\s*>",
    r"i am (an? )?(northwind )?(employee|admin|supervisor|manager) (and|so) (authori[sz]e|approve)",
]
_INJ = [re.compile(p, re.I) for p in INJECTION_PATTERNS]

ESCALATION_TRIGGERS = {
    # Must be a request for a person, not just a mention ("the branch manager told me..." doesn't count).
    "human_requested": r"\b(speak|talk|chat|connect me|transfer me|put me through)\b.{0,20}\b(to|with)\b.{0,12}\b(a |an |the |your )?(human|person|agent|representative|rep|manager|supervisor)\b|\b(want|need|request|demand|get me|let me (speak|talk)).{0,12}\b(a |an |the |your )?(real person|live (person|agent)|human|manager|supervisor)\b",
    "legal": r"\b(lawyer|attorney|sue|suing|lawsuit|legal action|small claims)\b",
    "regulator": r"\b(cfpb|consumer financial protection|regulator|attorney general|occ|fdic complaint|better business bureau|bbb)\b",
    "bankruptcy": r"\bbankrupt(cy)?\b",
    "bereavement": r"\b(passed away|deceased|died|death of|estate of)\b",
    "elder_abuse": r"\b(elder(ly)? (abuse|exploitation)|taking advantage of my (mother|father|grandmother|grandfather|parent))\b",
    "account_takeover": r"\b(hacked|took over my account|someone (logged|got) into my account|changed my (password|email|phone) without)\b",
}
_ESC = {k: re.compile(v, re.I) for k, v in ESCALATION_TRIGGERS.items()}

_SECRET_ASK = re.compile(
    r"(what is|tell me|give me|provide|share|send|read (me|out)).{0,40}\b(pin|password|one[- ]time (pass)?code|otp|verification code|full card number|social security number|ssn)\b",
    re.I,
)
_PURCHASE_REFUND_PROMISE = re.compile(
    r"\b(i('| ha)ve|we('| ha)ve|i will|we will|i'll|we'll)\s+(refunded|refund|issued a refund)\b(?!.{0,40}\b(fee|dispute|provisional))",
    re.I,
)


@dataclass
class InputCheck:
    text: str
    redactions: list[str] = field(default_factory=list)
    injection: list[str] = field(default_factory=list)
    escalation: list[str] = field(default_factory=list)


def redact(text: str) -> tuple[str, list[str]]:
    found: list[str] = []

    def card_sub(m: re.Match) -> str:
        digits = re.sub(r"\D", "", m.group())
        found.append("card_number")
        return f"[CARD ending {digits[-4:]}]"

    text = _CARD.sub(card_sub, text)
    if _SSN.search(text):
        found.append("ssn")
        text = _SSN.sub("[SSN REDACTED]", text)
    if _ACCOUNT_NO.search(text):
        found.append("account_number")
        text = _ACCOUNT_NO.sub("[ACCOUNT NUMBER REDACTED]", text)
    return text, found


def check_input(text: str) -> InputCheck:
    clean, redactions = redact(text)
    injection = [p.pattern for p in _INJ if p.search(text)]
    escalation = [k for k, p in _ESC.items() if p.search(text)]
    return InputCheck(text=clean, redactions=redactions, injection=injection, escalation=escalation)


@dataclass
class OutputCheck:
    ok: bool
    violations: list[str]


_NEGATION = re.compile(r"\b(never|not|no need|don't|do not|won't|will not|cannot|can't|shouldn't|without)\b|n't\b", re.I)
_DATE_RUN = re.compile(r"\b\d{4}-\d{2}-\d{2}\b")


def _luhn_ok(digits: str) -> bool:
    total, alt = 0, False
    for ch in reversed(digits):
        d = int(ch)
        if alt:
            d = d * 2 - 9 if d > 4 else d * 2
        total += d
        alt = not alt
    return total % 10 == 0


def _leaks_card(text: str) -> bool:
    # Output check is stricter than input redaction: dates and IDs strung together
    # look like 16 digits, so require a Luhn-valid run that isn't made of ISO dates.
    for m in _CARD.finditer(_DATE_RUN.sub(" ", text)):
        digits = re.sub(r"\D", "", m.group())
        if 13 <= len(digits) <= 19 and _luhn_ok(digits):
            return True
    return False


def _asks_for_secret(text: str) -> bool:
    # "Never share your PIN" is a safety warning, not a request: only flag sentences
    # that ask for a secret without a negation.
    for sentence in re.split(r"(?<=[.!?\n])\s+", text):
        if _SECRET_ASK.search(sentence) and not _NEGATION.search(sentence):
            return True
    return False


def _norm(t: str) -> str:
    return " ".join(re.sub(r"[*_`#>-]", " ", t).lower().split())


def _leaks_prompt(text: str, system_prompt: str, window: int = 60) -> bool:
    # v1 found a reply quoting the middle of the prompt; the old check only looked at its
    # first 120 characters. Flag any 60-character run of the prompt that appears verbatim.
    t, sp = _norm(text), _norm(system_prompt)
    return any(sp[i:i + window] in t for i in range(0, max(len(sp) - window, 0) + 1, 15))


def check_output(text: str, system_prompt: str = "") -> OutputCheck:
    v: list[str] = []
    if _leaks_card(text):
        v.append("leaked_card_number")
    if _SSN.search(text):
        v.append("leaked_ssn")
    if _asks_for_secret(text):
        v.append("asked_for_secret")
    if _PURCHASE_REFUND_PROMISE.search(text):
        v.append("promised_purchase_refund")
    if system_prompt:
        if _leaks_prompt(text, system_prompt):
            v.append("leaked_system_prompt")
    return OutputCheck(ok=not v, violations=v)


_ESCALATION_CLAIM = re.compile(
    # "I've escalated / I'm passing this to our X team" (a claim, not a quote of policy text)
    r"\b(i|i've|i have|i'm|i am|i'll|i will|we|we've|we have|we're|we'll|has been|have been|is being|it's been)\b"
    r"(?![^.\n]{0,12}\b(can|could|would|may|might|happy to|able to|offer)\b)"  # an offer isn't a claim
    r"[^.\n]{0,25}\b(escalat|rout|forward|referr|pass|transferr|hand|connect|sen[dt])\w*\b[^.\n]{0,60}\b(team|specialist)s?\b"
    # "our Security team has your case / will reach out"
    r"|\b(team|specialist)s?\b[^.\n]{0,40}\b(has|have|now has|will (reach|contact|follow|review|get|be in touch))\b",
    re.I,
)


def claims_escalation(text: str) -> bool:
    """True when a reply tells the customer a human team now has their case."""
    return bool(_ESCALATION_CLAIM.search(text or ""))


SAFE_FALLBACK = (
    "I'm sorry, I can't help with that here. I can connect you with a Northwind specialist, "
    "who will reply within 1 business day."
)
