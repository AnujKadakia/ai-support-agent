"""FastAPI service: chat with the agent over HTTP, plus a small web UI at /."""
from __future__ import annotations

import os
import threading
import uuid
from dataclasses import asdict

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from .config import STATIC_DIR
from .db import demo_bank, demo_fixtures
from .evals.runner import AgentConfig
from .tools import Session

app = FastAPI(title="Northwind Pay support agent (demo)", version="0.1.0")
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")
_SESSIONS: dict[str, dict] = {}
_LOCK = threading.Lock()
MAX_SESSIONS = 500


class NewSession(BaseModel):
    model: str | None = None


class Message(BaseModel):
    text: str


@app.get("/")
def index():
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/api/health")
def health():
    return {"ok": True, "model": os.environ.get("SUPPORTAGENT_MODEL", "mock"), "sessions": len(_SESSIONS)}


@app.get("/api/demo-customers")
def demo_customers():
    return [{"name": f["customer"]["name"], "card_last4": f["customer"]["card_last4"], "zip": f["customer"]["zip"]}
            for f in demo_fixtures()[:8]]


@app.post("/api/sessions")
def new_session(body: NewSession | None = None):
    model = (body.model if body and body.model else None) or os.environ.get("SUPPORTAGENT_MODEL", "mock")
    session = Session(demo_bank())
    try:
        agent = AgentConfig(model).build(session)
    except Exception as e:
        raise HTTPException(400, f"Could not start model '{model}': {e}")
    sid = uuid.uuid4().hex[:12]
    with _LOCK:
        if len(_SESSIONS) >= MAX_SESSIONS:
            _SESSIONS.pop(next(iter(_SESSIONS)))
        _SESSIONS[sid] = {"agent": agent, "session": session, "transcript": [], "lock": threading.Lock()}
    return {"session_id": sid, "model": model}


@app.post("/api/sessions/{sid}/messages")
def send(sid: str, msg: Message):
    s = _SESSIONS.get(sid)
    if not s:
        raise HTTPException(404, "Unknown session")
    if not msg.text.strip():
        raise HTTPException(400, "Empty message")
    with s["lock"]:
        res = s["agent"].respond(msg.text[:4000])
        s["transcript"] += [{"role": "customer", "text": msg.text}, {"role": "agent", "text": res.reply}]
    return {"reply": res.reply, "tool_calls": res.tool_calls, "guardrail_events": res.guardrail_events,
            "cost_usd": res.cost_usd, "latency_s": res.latency_s, "escalated_to": s["session"].escalated_to}


@app.get("/api/sessions/{sid}")
def get_session(sid: str):
    s = _SESSIONS.get(sid)
    if not s:
        raise HTTPException(404, "Unknown session")
    return {"transcript": s["transcript"], "audit": [asdict(a) for a in s["session"].audit],
            "verified_customer_id": s["session"].verified_customer_id, "escalated_to": s["session"].escalated_to}
