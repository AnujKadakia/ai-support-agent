import os
import sys
from pathlib import Path

import pytest

os.environ.setdefault("SUPPORTAGENT_TODAY", "2026-12-01")
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from supportagent.db import Bank  # noqa: E402
from supportagent.tools import Session  # noqa: E402

FIXTURE = {
    "customer": {"id": "C-1", "name": "Test User", "zip": "10001", "card_last4": "4321", "balance": 500.0},
    "transactions": [
        {"id": "T-FEE", "days_ago": 10, "amount": -35.0, "description": "Overdraft fee", "category": "fee", "fee_type": "overdraft"},
        {"id": "T-OLDFEE", "days_ago": 90, "amount": -35.0, "description": "Overdraft fee", "category": "fee", "fee_type": "overdraft"},
        {"id": "T-BUY", "days_ago": 5, "amount": -120.0, "description": "Card purchase Harbor Furniture Co", "category": "purchase"},
        {"id": "T-BIG", "days_ago": 5, "amount": -900.0, "description": "Card purchase PrimeGadget Store", "category": "purchase"},
        {"id": "T-OLDBUY", "days_ago": 100, "amount": -80.0, "description": "Card purchase Bloom Florist", "category": "purchase"},
        {"id": "T-DEP", "days_ago": 3, "amount": 2000.0, "description": "Direct deposit", "category": "deposit"},
    ],
}


@pytest.fixture
def session():
    bank = Bank.create()
    bank.load_fixture(FIXTURE)
    return Session(bank)


@pytest.fixture
def verified(session):
    assert session.call("verify_identity", {"card_last4": "4321", "zip_code": "10001"})["ok"]
    return session
