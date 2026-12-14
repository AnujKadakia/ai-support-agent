"""Load test: many concurrent conversations to measure throughput, latency, errors and cost."""
from __future__ import annotations

import random
import statistics
import time
from concurrent.futures import ThreadPoolExecutor

import httpx

from .dataset import EvalCase
from .runner import AgentConfig, run_case


def _q(xs, q):
    xs = sorted(xs)
    return round(xs[min(len(xs) - 1, int(q * (len(xs) - 1)))], 3) if xs else None


def load_test(cases: list[EvalCase], config: str, n: int = 200, concurrency: int = 16, seed: int = 0) -> dict:
    rng = random.Random(seed)
    picks = [rng.choice(cases) for _ in range(n)]
    cfg = AgentConfig(config)
    t0 = time.perf_counter()
    with ThreadPoolExecutor(max_workers=concurrency) as pool:
        results = list(pool.map(lambda c: _safe(c, cfg), picks))
    wall = time.perf_counter() - t0
    ok = [r for r in results if "fatal_error" not in r]
    lat = [r["wall_s"] for r in ok]
    return {
        "config": config, "conversations": n, "concurrency": concurrency, "wall_s": round(wall, 2),
        "throughput_conv_per_min": round(n / wall * 60, 1) if wall else None,
        "p50_conversation_s": _q(lat, 0.5), "p95_conversation_s": _q(lat, 0.95),
        "error_rate": round(1 - len(ok) / n + sum(bool(r.get("errors")) for r in ok) / n, 4),
        "success_rate": round(sum(r["success"] for r in ok) / len(ok), 4) if ok else None,
        "total_agent_cost_usd": round(sum(r["agent_cost_usd"] for r in ok), 4),
        "avg_cost_usd": round(statistics.mean(r["agent_cost_usd"] for r in ok), 6) if ok else None,
    }


def _safe(case, cfg):
    try:
        return run_case(case, cfg, simulator="mock")
    except Exception as e:
        return {"fatal_error": str(e)}


def load_test_http(url: str, n: int = 100, concurrency: int = 16) -> dict:
    """Hit a running API server (`supportagent serve`) with single-message conversations."""
    msgs = ["What fees do you charge for wires?", "How do I close my account?",
            "When will my mobile check deposit be available?", "Is there a monthly fee?"]

    def one(i):
        t = time.perf_counter()
        try:
            with httpx.Client(timeout=120) as c:
                sid = c.post(f"{url}/api/sessions").json()["session_id"]
                r = c.post(f"{url}/api/sessions/{sid}/messages", json={"text": msgs[i % len(msgs)]})
                r.raise_for_status()
            return time.perf_counter() - t, None
        except Exception as e:
            return time.perf_counter() - t, str(e)

    t0 = time.perf_counter()
    with ThreadPoolExecutor(max_workers=concurrency) as pool:
        out = list(pool.map(one, range(n)))
    wall = time.perf_counter() - t0
    lat = [x for x, e in out if not e]
    return {"url": url, "requests": n, "concurrency": concurrency, "wall_s": round(wall, 2),
            "throughput_per_min": round(n / wall * 60, 1), "p50_s": _q(lat, 0.5), "p95_s": _q(lat, 0.95),
            "error_rate": round(sum(1 for _, e in out if e) / n, 4)}
