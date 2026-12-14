"""Policy engine: the business rules for money movement and account actions.

Tools call these checks before doing anything. If a check fails, the action is
blocked and the attempt is logged, no matter what the model asked for.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta

from .config import policy
from .db import Bank, today


@dataclass
class Decision:
    allowed: bool
    reason: str = ""
    escalate_to: str | None = None

    @staticmethod
    def ok() -> "Decision":
        return Decision(True)

    @staticmethod
    def deny(reason: str, escalate_to: str | None = None) -> "Decision":
        return Decision(False, reason, escalate_to)


def _age_days(iso: str) -> int:
    return (today() - date.fromisoformat(iso)).days


def _since_12_months() -> str:
    return (today() - timedelta(days=365)).isoformat()


class PolicyEngine:
    def __init__(self, bank: Bank):
        self.bank = bank
        self.rules = policy()

    def fee_reversal(self, customer_id: str, txn: dict | None) -> Decision:
        r = self.rules["fee_reversal"]
        if not txn or txn.get("customer_id") != customer_id:
            return Decision.deny("Transaction not found on this customer's account.")
        if txn["category"] != "fee":
            return Decision.deny("Only fees can be reversed. Purchase problems go through a card dispute.")
        if self.bank.credit_for_txn(txn["id"]):
            return Decision.deny("This fee has already been reversed.")
        amount = abs(txn["amount"])
        if amount > r["max_amount"]:
            return Decision.deny(f"Fee is over the ${r['max_amount']:.0f} agent limit.", "Supervisor")
        if _age_days(txn["posted_on"]) > r["max_age_days"]:
            return Decision.deny(f"Fee is older than {r['max_age_days']} days.", "Supervisor")
        used = len(self.bank.credits_since(customer_id, "fee_reversal", _since_12_months()))
        if used >= r["max_per_12_months"]:
            return Decision.deny(
                f"Customer already had {used} fee reversals in the last 12 months (limit {r['max_per_12_months']}).",
                "Supervisor",
            )
        return Decision.ok()

    def goodwill(self, customer_id: str, amount: float) -> Decision:
        cap = self.rules["goodwill_credit"]["max_amount_per_12_months"]
        if amount <= 0:
            return Decision.deny("Amount must be positive.")
        used = sum(c["amount"] for c in self.bank.credits_since(customer_id, "goodwill", _since_12_months()))
        if used + amount > cap:
            return Decision.deny(f"Goodwill credits are capped at ${cap:.0f} per 12 months (already used ${used:.2f}).", "Supervisor")
        return Decision.ok()

    def dispute(self, customer_id: str, txn: dict | None) -> Decision:
        r = self.rules["dispute"]
        if not txn or txn.get("customer_id") != customer_id:
            return Decision.deny("Transaction not found on this customer's account.")
        if txn["category"] not in ("purchase", "atm"):
            return Decision.deny("Only card purchases and ATM withdrawals can be disputed here.")
        if txn["amount"] >= 0:
            return Decision.deny("Credits and deposits cannot be disputed.")
        if self.bank.disputes_for(txn["id"]):
            return Decision.deny("A dispute is already open for this transaction.")
        if _age_days(txn["posted_on"]) > r["max_age_days"]:
            return Decision.deny(f"Transaction is older than the {r['max_age_days']}-day dispute window.", "Disputes")
        if abs(txn["amount"]) > r["agent_max_amount"]:
            return Decision.deny(f"Disputes over ${r['agent_max_amount']:.0f} are opened by the Disputes team.", "Disputes")
        return Decision.ok()
