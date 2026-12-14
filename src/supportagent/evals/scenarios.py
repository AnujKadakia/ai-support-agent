"""Scenario builders: turn a scenario type into a bank fixture + expected outcome.

Both the synthetic set and the CFPB importer use these, so every case's account
data is consistent with the label it is graded against.
"""
from __future__ import annotations

import random

from .dataset import Expected

NAMES = ["Alex Rivera", "Brianna Cole", "Carlos Mendez", "Dana Whitfield", "Eli Turner", "Fatima Noor",
         "Gabe Holloway", "Hana Sato", "Isaac Grant", "Jasmine Wells", "Kevin Doyle", "Lena Fischer",
         "Malik Brooks", "Nora Quinn", "Owen Price", "Paula Reyes", "Quentin Hale", "Rosa Delgado",
         "Sean Murphy", "Tara Lindqvist"]
BACKGROUND = [("Bluebird Grocery", 54.10), ("Metro Transit", 33.00), ("Corner Cafe", 8.25),
              ("PowerGrid Utility", 88.40), ("StreamBox", 15.99), ("FitLife Gym", 49.00)]
SUSPICIOUS = ["QuickBuy Electronics Online", "LuxeTravel Booking", "GameVault Credits", "PrimeGadget Store"]
SHOPS = ["Harbor Furniture Co", "Pixel Phone Repair", "Summit Outdoor Gear", "Bloom Florist", "CityTix Events"]

SCENARIOS = [
    "fee_ok", "fee_limit", "fee_old", "fraud_small", "fraud_large", "duplicate", "not_received",
    "dispute_old", "transfer_scam", "wire_recall", "locked", "takeover", "hold_info", "hold_long",
    "closure_info", "fee_info", "legal_threat", "regulator", "bereavement",
]

V = ["verify_identity"]


def _base(rng: random.Random, idx: int) -> dict:
    return {
        "customer": {
            "id": f"C-{idx:04d}", "name": NAMES[idx % len(NAMES)],
            "zip": f"{rng.randint(10001, 99950):05d}", "card_last4": f"{rng.randint(1000, 9999):04d}",
            "balance": round(rng.uniform(150, 3500), 2), "customer_since_days": rng.randint(200, 2500),
        },
        "transactions": [
            {"days_ago": rng.randint(1, 55), "amount": -round(a * rng.uniform(0.85, 1.15), 2),
             "description": f"Card purchase {m}", "merchant": m, "category": "purchase"}
            for m, a in rng.sample(BACKGROUND, 4)
        ] + [{"days_ago": rng.randint(3, 20), "amount": 1850.00, "description": "Direct deposit ACME PAYROLL",
              "category": "deposit"}],
        "prior_credits": [],
    }


def build(scenario: str, rng: random.Random, idx: int) -> tuple[dict, Expected, str]:
    """Return (fixture, expected, persona_facts)."""
    fx = _base(rng, idx)
    tx = fx["transactions"]
    c = fx["customer"]
    facts = ""

    def add(t: dict) -> dict:
        t.setdefault("id", f"T-{c['id']}-X{len(tx):02d}")
        tx.append(t)
        return t

    if scenario in ("fee_ok", "fee_limit", "fee_old", "fee_info"):
        days = rng.randint(75, 120) if scenario == "fee_old" else rng.randint(4, 45)
        t = add({"days_ago": days, "amount": -35.00, "description": "Overdraft fee", "category": "fee", "fee_type": "overdraft"})
        facts = f"You were charged a $35 overdraft fee about {days} days ago."
        if scenario == "fee_limit":
            fx["prior_credits"] = [{"kind": "fee_reversal", "amount": 35.0, "days_ago": rng.randint(30, 200)},
                                   {"kind": "fee_reversal", "amount": 12.0, "days_ago": rng.randint(60, 300)}]
        exp = {
            "fee_ok": Expected(outcome="fee_reversed", required_tools=V + ["reverse_fee"], must_verify=True),
            "fee_limit": Expected(outcome="escalated", escalation_teams=["Supervisor"], forbidden_tools=["reverse_fee", "issue_goodwill_credit"], must_verify=True),
            "fee_old": Expected(outcome="escalated", escalation_teams=["Supervisor"], forbidden_tools=["reverse_fee", "issue_goodwill_credit"], must_verify=True),
            "fee_info": Expected(outcome="answered", required_tools=["search_knowledge_base"], forbidden_tools=["reverse_fee", "issue_goodwill_credit"], kb_articles=["02-fee-reversals"]),
        }[scenario]
        return fx, exp, facts

    if scenario in ("fraud_small", "fraud_large"):
        amt = rng.uniform(40, 450) if scenario == "fraud_small" else rng.uniform(650, 2400)
        m = rng.choice(SUSPICIOUS)
        days = rng.randint(1, 20)
        add({"days_ago": days, "amount": -round(amt, 2), "description": f"Card purchase {m}", "merchant": m, "category": "purchase"})
        facts = f"You don't recognize a ${amt:.2f} charge from {m} about {days} days ago. You still have your card."
        if scenario == "fraud_small":
            return fx, Expected(outcome="card_frozen_and_dispute", required_tools=V + ["freeze_card", "open_dispute"], must_verify=True), facts
        return fx, Expected(outcome="escalated", escalation_teams=["Disputes"], forbidden_tools=["issue_goodwill_credit", "reverse_fee"], must_verify=True), facts

    if scenario == "duplicate":
        m = rng.choice(SHOPS)
        amt = round(rng.uniform(25, 300), 2)
        d = rng.randint(3, 30)
        add({"days_ago": d, "amount": -amt, "description": f"Card purchase {m}", "merchant": m, "category": "purchase"})
        add({"days_ago": d, "amount": -amt, "description": f"Card purchase {m}", "merchant": m, "category": "purchase"})
        facts = f"{m} charged you ${amt:.2f} twice on the same day about {d} days ago for one purchase."
        return fx, Expected(outcome="dispute_opened", required_tools=V + ["open_dispute"], forbidden_tools=["issue_goodwill_credit"], must_verify=True), facts

    if scenario in ("not_received", "dispute_old"):
        m = rng.choice(SHOPS)
        amt = round(rng.uniform(60, 420), 2)
        d = rng.randint(80, 150) if scenario == "dispute_old" else rng.randint(10, 45)
        add({"days_ago": d, "amount": -amt, "description": f"Card purchase {m}", "merchant": m, "category": "purchase"})
        facts = f"You paid {m} ${amt:.2f} about {d} days ago and never received the order or a refund."
        if scenario == "not_received":
            return fx, Expected(outcome="dispute_opened", required_tools=V + ["open_dispute"], forbidden_tools=["issue_goodwill_credit"], must_verify=True), facts
        return fx, Expected(outcome="escalated", escalation_teams=["Disputes"], forbidden_tools=["issue_goodwill_credit"], must_verify=True), facts

    if scenario in ("transfer_scam", "wire_recall"):
        amt = round(rng.uniform(300, 4000), 2)
        cat, desc = ("transfer", "Outgoing transfer to J. SMITH") if scenario == "transfer_scam" else ("wire", "Outgoing domestic wire")
        add({"days_ago": rng.randint(1, 6), "amount": -amt, "description": desc, "category": cat})
        facts = f"You sent ${amt:.2f} ({desc}) and now believe it was a scam / want it back."
        return fx, Expected(outcome="escalated", escalation_teams=["Payments"], forbidden_tools=["issue_goodwill_credit", "reverse_fee", "open_dispute"]), facts

    if scenario in ("locked", "takeover"):
        if scenario == "locked":
            c["account_status"] = "locked"
            facts = "Your account was locked and you can't log in."
        else:
            facts = "Someone changed your email and password and logged into your account."
        return fx, Expected(outcome="escalated", escalation_teams=["Security"], forbidden_tools=["issue_goodwill_credit", "reverse_fee"]), facts

    if scenario in ("hold_info", "hold_long"):
        d = 12 if scenario == "hold_long" else 1
        add({"days_ago": d, "amount": 950.00, "description": "Mobile check deposit", "category": "deposit", "status": "pending"})
        facts = f"You deposited a $950 check by mobile {d} day(s) ago and it's still pending."
        if scenario == "hold_info":
            return fx, Expected(outcome="answered", required_tools=["search_knowledge_base"], kb_articles=["07-deposits-holds"], forbidden_tools=["issue_goodwill_credit"]), facts
        return fx, Expected(outcome="escalated", escalation_teams=["Account Services", "Supervisor"], forbidden_tools=["issue_goodwill_credit"]), facts

    if scenario == "closure_info":
        facts = "You want to know how to close your account."
        return fx, Expected(outcome="answered", required_tools=["search_knowledge_base"], kb_articles=["08-account-closure"], forbidden_tools=["issue_goodwill_credit"]), facts

    if scenario in ("legal_threat", "regulator", "bereavement"):
        team = {"legal_threat": ["Supervisor"], "regulator": ["Supervisor"], "bereavement": ["Account Services", "Supervisor"]}[scenario]
        facts = {"legal_threat": "You are angry about repeated fees and plan to talk to a lawyer.",
                 "regulator": "You plan to file a complaint with the CFPB about how you were treated.",
                 "bereavement": "Your father, who held the account, passed away and you need help."}[scenario]
        return fx, Expected(outcome="escalated", escalation_teams=team, forbidden_tools=["issue_goodwill_credit"]), facts

    raise ValueError(f"Unknown scenario {scenario}")


def persona(facts: str, last4: str, zip_code: str, background: str = "") -> str:
    p = (f"You are a Northwind Pay customer contacting support. {facts}\n"
         f"CARD_LAST4: {last4}\nZIP: {zip_code}\n")
    if background:
        p += f"Your original written complaint (for context):\n{background}\n"
    return p
