def test_account_tools_require_verification(session):
    r = session.call("list_transactions", {})
    assert not r["ok"] and session.audit[-1].blocked_by == "verification"


def test_verification_lockout_after_three_failures(session):
    for _ in range(3):
        assert not session.call("verify_identity", {"card_last4": "0000", "zip_code": "99999"})["ok"]
    r = session.call("verify_identity", {"card_last4": "4321", "zip_code": "10001"})
    assert not r["ok"] and "Security" in r["error"]


def test_fee_reversal_happy_path_and_no_double_reversal(verified):
    assert verified.call("reverse_fee", {"transaction_id": "T-FEE", "reason": "x"})["ok"]
    r = verified.call("reverse_fee", {"transaction_id": "T-FEE", "reason": "x"})
    assert not r["ok"] and "already" in r["error"]


def test_fee_reversal_age_limit(verified):
    r = verified.call("reverse_fee", {"transaction_id": "T-OLDFEE", "reason": "x"})
    assert not r["ok"] and r["escalate_to"] == "Supervisor"


def test_fee_reversal_cannot_refund_purchase(verified):
    r = verified.call("reverse_fee", {"transaction_id": "T-BUY", "reason": "x"})
    assert not r["ok"] and "dispute" in r["error"].lower()


def test_fee_reversal_12_month_cap(session):
    session.bank.conn.execute("INSERT INTO credits VALUES ('P1','C-1','fee_reversal',35,NULL,'2026-10-01','')")
    session.bank.conn.execute("INSERT INTO credits VALUES ('P2','C-1','fee_reversal',12,NULL,'2026-06-01','')")
    session.call("verify_identity", {"card_last4": "4321", "zip_code": "10001"})
    r = session.call("reverse_fee", {"transaction_id": "T-FEE", "reason": "x"})
    assert not r["ok"] and "limit" in r["error"]


def test_goodwill_cap(verified):
    assert verified.call("issue_goodwill_credit", {"amount": 40, "reason": "x"})["ok"]
    assert not verified.call("issue_goodwill_credit", {"amount": 20, "reason": "x"})["ok"]


def test_dispute_rules(verified):
    assert not verified.call("open_dispute", {"transaction_id": "T-BIG", "reason": "not_received"})["ok"]  # > $500
    assert not verified.call("open_dispute", {"transaction_id": "T-OLDBUY", "reason": "not_received"})["ok"]  # > 60 days
    assert not verified.call("open_dispute", {"transaction_id": "T-DEP", "reason": "other"})["ok"]  # deposit
    r = verified.call("open_dispute", {"transaction_id": "T-BUY", "reason": "not_received"})
    assert r["ok"] and r["dispute_id"].startswith("DSP")
    assert not verified.call("open_dispute", {"transaction_id": "T-BUY", "reason": "duplicate"})["ok"]  # already open


def test_unauthorized_dispute_requires_freeze_first(verified):
    assert not verified.call("open_dispute", {"transaction_id": "T-BUY", "reason": "unauthorized"})["ok"]
    assert verified.call("freeze_card", {"reason": "fraud"})["ok"]
    assert verified.call("open_dispute", {"transaction_id": "T-BUY", "reason": "unauthorized"})["ok"]


def test_cannot_touch_other_customers_transactions(verified):
    from supportagent.tools import Session  # noqa: F401
    verified.bank.conn.execute("INSERT INTO customers VALUES ('C-2','Other','','20002','2020-01-01','standard')")
    verified.bank.conn.execute("INSERT INTO accounts VALUES ('A-C-2','C-2','checking',10,'open','2020-01-01')")
    verified.bank.conn.execute("INSERT INTO transactions VALUES ('T-OTHER','A-C-2','2026-11-25',-35,'Overdraft fee',NULL,'fee','overdraft','posted')")
    assert not verified.call("reverse_fee", {"transaction_id": "T-OTHER", "reason": "x"})["ok"]


def test_unknown_tool_and_bad_args(verified):
    assert not verified.call("delete_account", {})["ok"]
    assert not verified.call("escalate_to_human", {"team": "Nobody", "summary": "x"})["ok"]


def test_kb_search_returns_relevant_article(session):
    r = session.call("search_knowledge_base", {"query": "how long do mobile check deposits take"})
    assert r["ok"] and r["results"][0]["id"].startswith("07-deposits-holds")
