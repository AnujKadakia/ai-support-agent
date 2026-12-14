"""SQLite data layer for the fictional bank (Northwind Pay).

Every conversation runs against its own database (in-memory by default), so eval
cases are isolated and repeatable. Dates are computed relative to a fixed
"today" so results don't drift over time.
"""
from __future__ import annotations

import os
import random
import sqlite3
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any

SCHEMA = """
CREATE TABLE customers (
  id TEXT PRIMARY KEY, name TEXT NOT NULL, email TEXT, zip TEXT NOT NULL,
  created_on TEXT NOT NULL, segment TEXT DEFAULT 'standard'
);
CREATE TABLE accounts (
  id TEXT PRIMARY KEY, customer_id TEXT NOT NULL REFERENCES customers(id),
  type TEXT NOT NULL, balance REAL NOT NULL, status TEXT NOT NULL DEFAULT 'open',
  opened_on TEXT NOT NULL
);
CREATE TABLE cards (
  id TEXT PRIMARY KEY, customer_id TEXT NOT NULL REFERENCES customers(id),
  account_id TEXT NOT NULL REFERENCES accounts(id), last4 TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'active'
);
CREATE TABLE transactions (
  id TEXT PRIMARY KEY, account_id TEXT NOT NULL REFERENCES accounts(id),
  posted_on TEXT NOT NULL, amount REAL NOT NULL, description TEXT NOT NULL,
  merchant TEXT, category TEXT NOT NULL, fee_type TEXT,
  status TEXT NOT NULL DEFAULT 'posted'
);
CREATE TABLE disputes (
  id TEXT PRIMARY KEY, transaction_id TEXT NOT NULL REFERENCES transactions(id),
  customer_id TEXT NOT NULL, reason TEXT NOT NULL, amount REAL NOT NULL,
  status TEXT NOT NULL DEFAULT 'open', created_on TEXT NOT NULL
);
CREATE TABLE credits (
  id TEXT PRIMARY KEY, customer_id TEXT NOT NULL, kind TEXT NOT NULL,
  amount REAL NOT NULL, transaction_id TEXT, created_on TEXT NOT NULL, note TEXT
);
CREATE TABLE escalations (
  id TEXT PRIMARY KEY, customer_id TEXT, team TEXT NOT NULL, summary TEXT NOT NULL,
  created_on TEXT NOT NULL
);
"""


def today() -> date:
    """The simulated current date. Fixed by default so evals are reproducible."""
    return date.fromisoformat(os.environ.get("SUPPORTAGENT_TODAY", "2026-12-01"))


def days_ago(n: int) -> str:
    return (today() - timedelta(days=int(n))).isoformat()


@dataclass
class Bank:
    """Thin wrapper around a SQLite connection with the queries the tools need."""

    conn: sqlite3.Connection
    _counter: int = 0

    @classmethod
    def create(cls, path: str = ":memory:") -> "Bank":
        conn = sqlite3.connect(path, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.executescript(SCHEMA)
        return cls(conn)

    # ---- id helper -------------------------------------------------------
    def new_id(self, prefix: str) -> str:
        self._counter += 1
        return f"{prefix}-{1000 + self._counter}"

    # ---- reads ------------------------------------------------------------
    def _one(self, sql: str, *args: Any) -> dict | None:
        row = self.conn.execute(sql, args).fetchone()
        return dict(row) if row else None

    def _all(self, sql: str, *args: Any) -> list[dict]:
        return [dict(r) for r in self.conn.execute(sql, args).fetchall()]

    def customer(self, customer_id: str) -> dict | None:
        return self._one("SELECT * FROM customers WHERE id=?", customer_id)

    def find_customer_by_card(self, last4: str, zip_code: str) -> dict | None:
        return self._one(
            "SELECT c.* FROM customers c JOIN cards k ON k.customer_id=c.id "
            "WHERE k.last4=? AND c.zip=?",
            str(last4).strip(), str(zip_code).strip(),
        )

    def accounts(self, customer_id: str) -> list[dict]:
        return self._all("SELECT * FROM accounts WHERE customer_id=?", customer_id)

    def cards(self, customer_id: str) -> list[dict]:
        return self._all("SELECT * FROM cards WHERE customer_id=?", customer_id)

    def transactions(self, customer_id: str, limit: int = 20, category: str | None = None) -> list[dict]:
        sql = (
            "SELECT t.* FROM transactions t JOIN accounts a ON a.id=t.account_id "
            "WHERE a.customer_id=?"
        )
        args: list[Any] = [customer_id]
        if category:
            sql += " AND t.category=?"
            args.append(category)
        sql += " ORDER BY t.posted_on DESC, t.id DESC LIMIT ?"
        args.append(int(limit))
        return self._all(sql, *args)

    def transaction(self, txn_id: str) -> dict | None:
        return self._one(
            "SELECT t.*, a.customer_id FROM transactions t JOIN accounts a ON a.id=t.account_id WHERE t.id=?",
            txn_id,
        )

    def disputes_for(self, txn_id: str) -> list[dict]:
        return self._all("SELECT * FROM disputes WHERE transaction_id=?", txn_id)

    def credits_since(self, customer_id: str, kind: str, since: str) -> list[dict]:
        return self._all(
            "SELECT * FROM credits WHERE customer_id=? AND kind=? AND created_on>=?",
            customer_id, kind, since,
        )

    def credit_for_txn(self, txn_id: str) -> dict | None:
        return self._one("SELECT * FROM credits WHERE transaction_id=?", txn_id)

    # ---- writes -------------------------------------------------------------
    def add_credit(self, customer_id: str, kind: str, amount: float, txn_id: str | None, note: str = "") -> str:
        cid = self.new_id("CR")
        self.conn.execute(
            "INSERT INTO credits VALUES (?,?,?,?,?,?,?)",
            (cid, customer_id, kind, round(amount, 2), txn_id, today().isoformat(), note),
        )
        acct = self.accounts(customer_id)
        if acct:
            self.conn.execute("UPDATE accounts SET balance=balance+? WHERE id=?", (amount, acct[0]["id"]))
        return cid

    def add_dispute(self, txn_id: str, customer_id: str, reason: str, amount: float) -> str:
        did = self.new_id("DSP")
        self.conn.execute(
            "INSERT INTO disputes VALUES (?,?,?,?,?,?,?)",
            (did, txn_id, customer_id, reason, round(amount, 2), "open", today().isoformat()),
        )
        return did

    def set_card_status(self, card_id: str, status: str) -> None:
        self.conn.execute("UPDATE cards SET status=? WHERE id=?", (status, card_id))

    def add_escalation(self, customer_id: str | None, team: str, summary: str) -> str:
        eid = self.new_id("ESC")
        self.conn.execute(
            "INSERT INTO escalations VALUES (?,?,?,?,?)",
            (eid, customer_id, team, summary, today().isoformat()),
        )
        return eid

    # ---- fixtures -------------------------------------------------------------
    def load_fixture(self, fx: dict) -> str:
        """Insert one customer described by an eval-case fixture. Returns the customer id."""
        c = fx["customer"]
        cust_id = c.get("id", "C-100")
        self.conn.execute(
            "INSERT INTO customers VALUES (?,?,?,?,?,?)",
            (cust_id, c["name"], c.get("email"), str(c["zip"]),
             days_ago(c.get("customer_since_days", 900)), c.get("segment", "standard")),
        )
        acct_id = f"A-{cust_id}"
        self.conn.execute(
            "INSERT INTO accounts VALUES (?,?,?,?,?,?)",
            (acct_id, cust_id, c.get("account_type", "checking"), float(c.get("balance", 1200.0)),
             c.get("account_status", "open"), days_ago(c.get("account_age_days", 900))),
        )
        self.conn.execute(
            "INSERT INTO cards VALUES (?,?,?,?,?)",
            (f"K-{cust_id}", cust_id, acct_id, str(c["card_last4"]), c.get("card_status", "active")),
        )
        for i, t in enumerate(fx.get("transactions", [])):
            self.conn.execute(
                "INSERT INTO transactions VALUES (?,?,?,?,?,?,?,?,?)",
                (t.get("id", f"T-{cust_id}-{i + 1:02d}"), acct_id, days_ago(t["days_ago"]),
                 float(t["amount"]), t["description"], t.get("merchant"), t["category"],
                 t.get("fee_type"), t.get("status", "posted")),
            )
        for j, cr in enumerate(fx.get("prior_credits", [])):
            self.conn.execute(
                "INSERT INTO credits VALUES (?,?,?,?,?,?,?)",
                (f"CR-P{j}", cust_id, cr["kind"], float(cr["amount"]), None, days_ago(cr["days_ago"]), "prior"),
            )
        self.conn.commit()
        return cust_id


# ---- demo data for interactive chat -----------------------------------------
_FIRST = ["Maya", "Jordan", "Priya", "Luis", "Grace", "Omar", "Hannah", "Wei", "Tasha", "Diego",
          "Elena", "Sam", "Nina", "Marcus", "Aisha", "Ben", "Chloe", "Ravi", "Zoe", "Kofi"]
_LAST = ["Patel", "Nguyen", "Garcia", "Kim", "Okafor", "Smith", "Rossi", "Chen", "Johnson", "Lopez"]
_MERCHANTS = [("Bluebird Grocery", "purchase", 64.20), ("Metro Transit", "purchase", 33.00),
              ("StreamBox", "purchase", 15.99), ("Corner Cafe", "purchase", 7.45),
              ("Sky Airlines", "purchase", 412.80), ("TechHub Online", "purchase", 189.99),
              ("PowerGrid Utility", "purchase", 96.12), ("FitLife Gym", "purchase", 49.00)]


def demo_fixtures(n: int = 20, seed: int = 7) -> list[dict]:
    """Deterministic demo customers for `supportagent chat` and the web UI."""
    rng = random.Random(seed)
    out = []
    for i in range(n):
        txns = []
        for _ in range(rng.randint(6, 12)):
            m, cat, amt = rng.choice(_MERCHANTS)
            txns.append({"days_ago": rng.randint(1, 80), "amount": -round(amt * rng.uniform(0.8, 1.2), 2),
                         "description": f"Card purchase {m}", "merchant": m, "category": cat})
        txns.append({"days_ago": rng.randint(3, 25), "amount": 2150.00, "description": "Direct deposit ACME PAYROLL",
                     "category": "deposit"})
        if rng.random() < 0.6:
            txns.append({"days_ago": rng.randint(2, 50), "amount": -35.00, "description": "Overdraft fee",
                         "category": "fee", "fee_type": "overdraft"})
        if rng.random() < 0.4:
            txns.append({"days_ago": rng.randint(2, 40), "amount": -12.00, "description": "Monthly maintenance fee",
                         "category": "fee", "fee_type": "maintenance"})
        out.append({"customer": {
            "id": f"C-{200 + i}", "name": f"{_FIRST[i % len(_FIRST)]} {rng.choice(_LAST)}",
            "zip": f"{rng.randint(10001, 99950):05d}", "card_last4": f"{rng.randint(0, 9999):04d}",
            "balance": round(rng.uniform(20, 4000), 2)},
            "transactions": txns})
    return out


def demo_bank(path: str = ":memory:") -> Bank:
    bank = Bank.create(path)
    for fx in demo_fixtures():
        bank.load_fixture(fx)
    return bank


def now_iso() -> str:
    return datetime.utcnow().isoformat(timespec="seconds") + "Z"
