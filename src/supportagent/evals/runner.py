"""Run eval cases against one or more agent configurations (models or routers)."""
from __future__ import annotations

import json
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Callable

from ..agent import SupportAgent
from ..config import RUNS_DIR
from ..db import Bank
from ..router import RoutedAgent
from ..tools import Session
from .dataset import EvalCase
from .graders import grade
from .judge import Judge
from ..llm.base import QuotaExhausted
from .simulator import CustomerSimulator


@dataclass
class AgentConfig:
    """'claude-haiku'  or  'router:claude-haiku>claude-sonnet'  or  'router-cascade:claude-haiku>claude-sonnet'."""

    spec: str

    @property
    def label(self) -> str:
        return self.spec

    def build(self, session: Session):
        if self.spec.startswith("router"):
            kind, pair = self.spec.split(":", 1)
            cheap, strong = pair.split(">", 1)
            strategy = "cascade" if kind == "router-cascade" else "classify"
            return RoutedAgent(session, cheap.strip(), strong.strip(), strategy=strategy)
        return SupportAgent(self.spec, session)


def run_case(case: EvalCase, config: AgentConfig, simulator: str = "mock", judge: str | None = None,
             max_turns: int | None = None) -> dict:
    bank = Bank.create()
    bank.load_fixture(case.fixture)
    session = Session(bank)
    agent = config.build(session)
    sim = CustomerSimulator(case.persona, simulator)
    sim.start(case.opening_message)

    transcript = [{"role": "customer", "text": case.opening_message}]
    turns: list[dict] = []
    message = case.opening_message
    t0 = time.perf_counter()
    for _ in range(max_turns or case.max_turns):
        res = agent.respond(message)
        turns.append({"reply": res.reply, "tool_calls": res.tool_calls, "input_tokens": res.input_tokens,
                      "output_tokens": res.output_tokens, "cost_usd": res.cost_usd, "latency_s": res.latency_s,
                      "guardrail_events": res.guardrail_events, "error": res.error, "steps": res.steps})
        transcript.append({"role": "agent", "text": res.reply})
        if res.error:
            break
        try:
            nxt = sim.reply(res.reply)
        except Exception as e:  # simulator failures shouldn't kill a run
            turns[-1]["guardrail_events"].append(f"simulator_error:{type(e).__name__}")
            break
        if nxt is None:
            break
        transcript.append({"role": "customer", "text": nxt})
        message = nxt
    wall = time.perf_counter() - t0

    g = grade(case, session, turns)
    tool_log = [tc for t in turns for tc in t["tool_calls"]]
    routed = [e.split(":", 1)[1] for t in turns for e in t["guardrail_events"] if e.startswith("routed:")]
    result = {
        "config": config.label, "case_id": case.id, "source": case.source, "category": case.category,
        "labels_source": case.labels_source, **g,
        "turns": len(turns), "tool_calls": len(tool_log),
        "agent_input_tokens": sum(t["input_tokens"] for t in turns),
        "agent_output_tokens": sum(t["output_tokens"] for t in turns),
        "agent_cost_usd": round(sum(t["cost_usd"] for t in turns), 6),
        "simulator_cost_usd": round(sim.cost_usd, 6),
        "agent_latency_s": round(sum(t["latency_s"] for t in turns), 3),
        "first_reply_latency_s": turns[0]["latency_s"] if turns else 0.0,
        "wall_s": round(wall, 3),
        "routed_models": sorted(set(routed)),
        "transcript": transcript, "tool_log": tool_log,
        "escalated_to": session.escalated_to,
    }
    if judge:
        excerpts = [f"{h}" for h in sorted(set(session.retrieved_chunk_ids))]
        kb_text = []
        for cid in excerpts:
            chunk = next((c for c in session.kb.chunks if c.id == cid), None)
            if chunk:
                kb_text.append(f"[{chunk.article} / {chunk.section}] {chunk.text[:300]}")
        try:
            result["judge"] = Judge(judge).grade(transcript, tool_log, kb_text,
                                                 f"{case.expected.outcome} (also ok: {case.expected.also_acceptable})")
        except Exception as e:
            result["judge"] = {"error": f"{type(e).__name__}: {e}"}
    return result


def run_suite(cases: list[EvalCase], configs: list[str], simulator: str = "mock", judge: str | None = None,
              concurrency: int = 4, out_dir: str | Path | None = None, max_turns: int | None = None,
              progress: Callable[[int, int, dict], None] | None = None, resume: bool = False) -> Path:
    out = Path(out_dir) if out_dir else RUNS_DIR / datetime.now().strftime("%Y%m%d-%H%M%S")
    out.mkdir(parents=True, exist_ok=True)
    kept: list[dict] = []
    if resume and (out / "results.jsonl").exists():
        kept = [r for r in load_results(out) if "fatal_error" not in r and not r.get("errors")]
    meta = {"started": datetime.now().isoformat(timespec="seconds"), "configs": configs, "simulator": simulator,
            "judge": judge, "n_cases": len(cases), "case_ids": [c.id for c in cases], "max_turns": max_turns}
    (out / "run.json").write_text(json.dumps(meta, indent=2))
    done_keys = {(r["config"], r["case_id"]) for r in kept}
    jobs = [(c, AgentConfig(cfg)) for cfg in configs for c in cases if (cfg, c.id) not in done_keys]
    lock = threading.Lock()
    done = 0
    stop = threading.Event()

    def guarded(c, cfg):
        if stop.is_set():
            return None
        return run_case(c, cfg, simulator, judge, max_turns)

    with open(out / "results.jsonl", "w") as f, ThreadPoolExecutor(max_workers=max(1, concurrency)) as pool:
        for r in kept:
            f.write(json.dumps(r, default=str) + "\n")
        futs = {pool.submit(guarded, c, cfg): (c, cfg) for c, cfg in jobs}
        for fut in as_completed(futs):
            c, cfg = futs[fut]
            try:
                r = fut.result()
                if r is None:
                    continue
            except QuotaExhausted as e:
                if not stop.is_set():
                    stop.set()
                    meta["stopped"] = f"Daily quota exhausted: {e}. Re-run the same command with --resume later."
                continue
            except Exception as e:
                r = {"config": cfg.label, "case_id": c.id, "source": c.source, "category": c.category,
                     "success": False, "fatal_error": f"{type(e).__name__}: {e}", "failure_reasons": ["fatal error"]}
            with lock:
                f.write(json.dumps(r, default=str) + "\n")
                f.flush()
                done += 1
                if progress:
                    progress(done, len(jobs), r)
    meta["finished"] = datetime.now().isoformat(timespec="seconds")
    meta["completed"] = done + len(kept)
    (out / "run.json").write_text(json.dumps(meta, indent=2))
    return out


def load_results(run_dir: str | Path) -> list[dict]:
    return [json.loads(l) for l in (Path(run_dir) / "results.jsonl").read_text().splitlines() if l.strip()]
