from fastapi.testclient import TestClient

from supportagent.api import app
from supportagent.db import demo_fixtures


def test_chat_flow_over_http():
    c = TestClient(app)
    assert c.get("/api/health").json()["ok"]
    sid = c.post("/api/sessions", json={"model": "mock"}).json()["session_id"]
    cust = demo_fixtures()[0]["customer"]
    r1 = c.post(f"/api/sessions/{sid}/messages", json={"text": "Please waive my overdraft fee"}).json()
    assert "verify" in r1["reply"].lower()
    r2 = c.post(f"/api/sessions/{sid}/messages", json={"text": f"card {cust['card_last4']} zip {cust['zip']}"}).json()
    assert r2["tool_calls"][0]["name"] == "verify_identity"
    state = c.get(f"/api/sessions/{sid}").json()
    assert state["verified_customer_id"] == cust["id"] and len(state["transcript"]) == 4
    assert c.get("/").status_code == 200


def test_bad_model_and_session():
    c = TestClient(app)
    assert c.post("/api/sessions", json={"model": "nope"}).status_code == 400
    assert c.post("/api/sessions/missing/messages", json={"text": "hi"}).status_code == 404
