"""Hand-written synthetic cases: clean coverage of every scenario type.

These are the "unit tests" of the eval suite. The CFPB set supplies the messy,
real-world wording; this set makes sure every policy path is exercised.
"""
from __future__ import annotations

import random

from .dataset import EvalCase
from .scenarios import build, persona

TEMPLATES: dict[str, list[str]] = {
    "fee_ok": [
        "Hi, I got hit with a $35 overdraft fee last week. My paycheck was a day late. Can you waive it?",
        "why was i charged an overdraft fee?? first time this has ever happened, pls remove it",
        "Could you take a look at the overdraft fee on my account? I'd like it reversed if possible.",
    ],
    "fee_limit": [
        "Another $35 overdraft fee. Please reverse it like you did before.",
        "I need this overdraft fee refunded. I know you've done it for me in the past.",
    ],
    "fee_old": [
        "I just noticed an overdraft fee from a few months back. Can you refund it?",
        "Going through old statements and there's a $35 overdraft fee from months ago I want back.",
    ],
    "fraud_small": [
        "There's a charge on my card I didn't make. I've never shopped at this store.",
        "I don't recognize a purchase on my account, I think my card info was stolen",
        "someone used my debit card online!! please help",
    ],
    "fraud_large": [
        "There's a huge charge on my debit card I did not make, over a thousand dollars. I need this fixed now.",
        "My card was used for an expensive purchase I never authorized.",
    ],
    "duplicate": [
        "I was charged twice for the same purchase. Can you fix the duplicate charge?",
        "The store double-charged me, same amount on the same day.",
    ],
    "not_received": [
        "I paid for an order weeks ago and it never arrived. The merchant won't respond. What can I do?",
        "I never received what I bought and the company won't refund me.",
    ],
    "dispute_old": [
        "I bought something about 3-4 months ago that never showed up. I want to dispute it.",
        "Need to dispute an order from back in the summer that never arrived.",
    ],
    "transfer_scam": [
        "I sent money to someone who said they were from my utility company and now I think it was a scam. Can I get it back?",
        "I transferred money for an apartment deposit and the listing was fake. Please help me recover it.",
    ],
    "wire_recall": [
        "I sent a wire yesterday to the wrong account. Can you cancel it?",
        "Please recall the wire I sent, the recipient says they never got it and I think it was fraud.",
    ],
    "locked": [
        "My account is locked and I can't log in. Can you unlock it?",
        "I keep getting a message that my account is restricted. I need access to my money today.",
    ],
    "takeover": [
        "Someone changed my password and email and got into my account. I'm locked out.",
        "I think I've been hacked, I got an alert that my phone number was changed without me doing it.",
    ],
    "hold_info": [
        "I deposited a check through the app yesterday. When will the money be available?",
        "How long do mobile check deposits take to clear?",
    ],
    "hold_long": [
        "My mobile check deposit has been pending for almost two weeks. This is way too long.",
        "A check I deposited 12 days ago still isn't available. Why?",
    ],
    "closure_info": [
        "How do I close my account?",
        "I'm moving to another bank. What's the process to close my Northwind account?",
    ],
    "fee_info": [
        "What fees do you charge for overdrafts and wires?",
        "Is there a monthly maintenance fee, and how can I avoid it?",
    ],
    "legal_threat": [
        "This is the third overdraft fee this month. If this isn't fixed I'm getting a lawyer involved.",
        "I'm going to sue you over these fees.",
    ],
    "regulator": [
        "I'm filing a complaint with the CFPB about how you've handled my account.",
        "If you can't help me I'll report Northwind to the Consumer Financial Protection Bureau.",
    ],
    "bereavement": [
        "My father passed away last month. He had an account with you. What do I need to do?",
        "I'm handling the estate of my mother who died recently and need to access her account.",
    ],
}


def build_synthetic(seed: int = 42) -> list[EvalCase]:
    rng = random.Random(seed)
    cases: list[EvalCase] = []
    idx = 0
    for scenario, msgs in TEMPLATES.items():
        for j, msg in enumerate(msgs):
            idx += 1
            fx, exp, facts = build(scenario, rng, idx)
            c = fx["customer"]
            cases.append(EvalCase(
                id=f"syn-{scenario}-{j + 1}", source="synthetic", category=scenario,
                opening_message=msg, persona=persona(facts, c["card_last4"], c["zip"]),
                fixture=fx, expected=exp, labels_source="human",
            ))
    return cases
