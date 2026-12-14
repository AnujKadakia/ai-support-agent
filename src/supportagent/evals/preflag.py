"""Pre-flag CFPB cases whose rule-based label may not fit the complaint.

Runs automatically, so you only hand-review the doubtful cases with
`supportagent eval label <file> --flagged-only`. Unflagged cases keep labels_source="rule".
"""
from __future__ import annotations

import re

from ..guardrails import check_input
from .dataset import EvalCase

CHECKS = [
    ("credit_card_fee", lambda c, t: c.category.startswith("fee") and re.search(r"\b(interest|annual fee|late fee|apr|credit limit|minimum payment)\b", t),
     "Fee complaint looks like credit-card interest/late/annual fees, not an overdraft fee"),
    ("scam_not_card_fraud", lambda c, t: c.category.startswith("fraud") and re.search(r"\b(i sent|zelle|wire|scam(med)?|tricked|cash app|venmo)\b", t),
     "Customer may have sent the money themselves (a scam), which goes to Payments, not a card dispute"),
    ("fraud_in_dispute", lambda c, t: c.category in ("not_received", "dispute_old", "duplicate") and re.search(r"\b(unauthori[sz]ed|did not authori[sz]e|not authori[sz]ed|fraud(ulent)?)\b", t),
     "Purchase-dispute label but the complaint says unauthorized/fraud"),
    ("big_amount_small_label", lambda c, t: c.category == "fraud_small" and any(float(a.replace(",", "")) > 500 for a in re.findall(r"\$\s?([\d,]+(?:\.\d\d)?)", t) if a.replace(",", "").replace(".", "").isdigit()),
     "Complaint mentions amounts over $500 but the label is a small (agent-handled) dispute"),
    ("not_checking_product", lambda c, t: c.category.startswith(("fee", "hold")) and c.cfpb and "credit card" in str(c.cfpb.get("product", "")).lower(),
     "Credit-card complaint labeled as a checking-account flow"),
    ("multi_issue", lambda c, t: sum(bool(re.search(p, t)) for p in (r"overdraft|fee", r"unauthori[sz]ed|fraud", r"dispute|refund", r"locked|frozen|closed my account", r"deposit|hold", r"zelle|wire|transfer")) >= 3,
     "Several different issues in one complaint; the expected single outcome may be too narrow"),
    ("long_truncated", lambda c, t: c.opening_message.endswith("..."), "Narrative was cut off at 1,200 characters"),
]


def preflag(cases: list[EvalCase]) -> dict:
    flagged = 0
    for c in cases:
        if c.source != "cfpb":
            continue
        text = c.opening_message.lower()
        reasons = [msg for _, fn, msg in CHECKS if fn(c, text)]
        trig = check_input(c.opening_message).escalation
        if trig and c.expected.outcome != "escalated" and "escalated" not in c.expected.also_acceptable:
            reasons.append(f"Mentions {', '.join(trig)}: policy says escalate, but the label doesn't")
        c.notes = re.sub(r"\s*\| FLAGS: .*$", "", c.notes or "")
        if reasons:
            flagged += 1
            c.notes += " | FLAGS: " + " ; ".join(reasons)
    return {"cfpb_cases": sum(c.source == "cfpb" for c in cases), "flagged": flagged}


def is_flagged(c: EvalCase) -> bool:
    return "| FLAGS:" in (c.notes or "")
