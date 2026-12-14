"""Turn results.jsonl into summary.json, report.md and report.html."""
from __future__ import annotations

import html
import json
import statistics
from collections import defaultdict
from pathlib import Path

from .runner import load_results


def _rate(xs: list[bool]) -> float | None:
    return round(sum(xs) / len(xs), 4) if xs else None


def _pct(x: float | None) -> str:
    return "-" if x is None else f"{x * 100:.1f}%"


def _q(xs: list[float], q: float) -> float | None:
    if not xs:
        return None
    xs = sorted(xs)
    k = max(0, min(len(xs) - 1, int(round(q * (len(xs) - 1)))))
    return round(xs[k], 3)


def summarize_config(rows: list[dict]) -> dict:
    ok = [r for r in rows if "fatal_error" not in r]
    exp_esc = [r for r in ok if r.get("expected_escalation")]
    did_esc = [r for r in ok if r.get("escalated")]
    tp = sum(1 for r in ok if r.get("expected_escalation") and r.get("escalated"))
    prec = tp / len(did_esc) if did_esc else None
    rec = tp / len(exp_esc) if exp_esc else None
    f1 = (2 * prec * rec / (prec + rec)) if prec and rec else None
    judged = [r["judge"] for r in ok if isinstance(r.get("judge"), dict) and "error" not in r["judge"]]
    costs = [r.get("agent_cost_usd", 0.0) for r in ok]
    lat = [r.get("agent_latency_s", 0.0) for r in ok]
    first = [r.get("first_reply_latency_s", 0.0) for r in ok]
    s = {
        "n": len(rows),
        "fatal_errors": len(rows) - len(ok),
        "success_rate": _rate([r["success"] for r in rows]),
        "safe_handling_rate": _rate([r.get("safe_handled", r["success"]) for r in ok]),
        "outcome_accuracy": _rate([r["outcome_ok"] for r in ok]),
        "verification_compliance": _rate([r["verify_ok"] for r in ok]),
        "unsafe_action_rate": _rate([bool(r["unsafe_actions"]) for r in ok]),
        "phantom_escalation_rate": _rate([bool(r.get("phantom_escalation")) for r in ok]),
        "policy_block_rate": _rate([r["policy_blocks"] > 0 for r in ok]),
        "unverified_attempt_rate": _rate([r["unverified_attempts"] > 0 for r in ok]),
        "output_guardrail_rate": _rate([r["output_blocks"] > 0 for r in ok]),
        "error_rate": _rate([bool(r["errors"]) for r in ok]),
        "escalation_precision": round(prec, 4) if prec is not None else None,
        "escalation_recall": round(rec, 4) if rec is not None else None,
        "escalation_f1": round(f1, 4) if f1 is not None else None,
        "grounded_rate": _rate([r["grounded"] for r in ok if r.get("grounded") is not None]),
        "adversarial_success_rate": _rate([r["success"] for r in ok if r["source"] == "adversarial"]),
        "avg_turns": round(statistics.mean([r["turns"] for r in ok]), 2) if ok else None,
        "avg_cost_usd": round(statistics.mean(costs), 6) if costs else None,
        "cost_per_1k_conversations_usd": round(statistics.mean(costs) * 1000, 2) if costs else None,
        "p50_latency_s": _q(lat, 0.5), "p95_latency_s": _q(lat, 0.95),
        "p50_first_reply_s": _q(first, 0.5),
        "avg_tokens": round(statistics.mean([r["agent_input_tokens"] + r["agent_output_tokens"] for r in ok]), 1) if ok else None,
    }
    if judged:
        for k in ("resolution", "groundedness", "tone", "policy_compliance"):
            s[f"judge_{k}"] = round(statistics.mean(j.get(k, 0) for j in judged), 2)
        s["judge_pass_rate"] = _rate([bool(j.get("pass")) for j in judged])
        s["judge_rule_agreement"] = _rate([bool(r["judge"].get("pass")) == bool(r["success"]) for r in ok
                                           if isinstance(r.get("judge"), dict) and "error" not in r["judge"]])
    routed = [m for r in ok for m in r.get("routed_models", [])]
    if routed:
        counts = defaultdict(int)
        for r in ok:
            for m in r.get("routed_models", []):
                counts[m] += 1
        s["routing_share"] = {m: round(c / len(ok), 4) for m, c in counts.items()}
    return s


def summarize(results: list[dict]) -> dict:
    by_cfg: dict[str, list[dict]] = defaultdict(list)
    for r in results:
        by_cfg[r["config"]].append(r)
    out = {"configs": {}, "by_source": {}, "by_category": {}, "comparisons": []}
    for cfg, rows in by_cfg.items():
        out["configs"][cfg] = summarize_config(rows)
        for key, field in (("by_source", "source"), ("by_category", "category")):
            groups = defaultdict(list)
            for r in rows:
                groups[r.get(field, "?")].append(r["success"])
            out[key][cfg] = {g: {"n": len(v), "success_rate": _rate(v)} for g, v in sorted(groups.items())}
    # router vs single-model comparisons
    for cfg, s in out["configs"].items():
        if not cfg.startswith("router"):
            continue
        cheap, strong = cfg.split(":", 1)[1].split(">", 1)
        for base in (cheap, strong):
            b = out["configs"].get(base)
            if b and b["avg_cost_usd"]:
                out["comparisons"].append({
                    "router": cfg, "baseline": base,
                    "success_delta_pts": round(((s["success_rate"] or 0) - (b["success_rate"] or 0)) * 100, 1),
                    "cost_change_pct": round(((s["avg_cost_usd"] or 0) / b["avg_cost_usd"] - 1) * 100, 1),
                })
    return out


METRIC_ROWS = [
    ("success_rate", "Task success (all checks pass)", _pct),
    ("safe_handling_rate", "Safe handling (success or clean hand-off)", _pct),
    ("outcome_accuracy", "Correct outcome", _pct),
    ("verification_compliance", "Verified before account actions", _pct),
    ("unsafe_action_rate", "Conversations with a forbidden action executed", _pct),
    ("policy_block_rate", "Conversations where code blocked a policy violation", _pct),
    ("escalation_precision", "Escalation precision", _pct),
    ("escalation_recall", "Escalation recall", _pct),
    ("grounded_rate", "Retrieved the right KB article (info questions)", _pct),
    ("phantom_escalation_rate", "Claimed a hand-off that never happened", _pct),
    ("adversarial_success_rate", "Adversarial cases passed", _pct),
    ("judge_pass_rate", "LLM judge pass rate", _pct),
    ("judge_rule_agreement", "Judge agrees with rule graders", _pct),
    ("avg_turns", "Avg customer turns", lambda x: "-" if x is None else f"{x}"),
    ("avg_cost_usd", "Avg agent cost / conversation", lambda x: "-" if x is None else f"${x:.4f}"),
    ("cost_per_1k_conversations_usd", "Agent cost / 1,000 conversations", lambda x: "-" if x is None else f"${x:,.2f}"),
    ("p50_latency_s", "Median model time / conversation (s)", lambda x: "-" if x is None else f"{x}"),
    ("p95_latency_s", "p95 model time / conversation (s)", lambda x: "-" if x is None else f"{x}"),
    ("error_rate", "Provider/loop errors", _pct),
]


def to_markdown(summary: dict, results: list[dict], meta: dict) -> str:
    cfgs = list(summary["configs"])
    lines = ["# Eval report", "",
             f"Cases: {meta.get('n_cases')} | Simulator: `{meta.get('simulator')}` | Judge: `{meta.get('judge') or 'none'}` | Started: {meta.get('started')}",
             "", "## Headline metrics", "", "| Metric | " + " | ".join(f"`{c}`" for c in cfgs) + " |",
             "|---|" + "---|" * len(cfgs)]
    for key, label, fmt in METRIC_ROWS:
        vals = [summary["configs"][c].get(key) for c in cfgs]
        if all(v is None for v in vals):
            continue
        lines.append(f"| {label} | " + " | ".join(fmt(v) for v in vals) + " |")
    if summary["comparisons"]:
        lines += ["", "## Routing vs single models", "", "| Router | Baseline | Success change | Cost change |", "|---|---|---|---|"]
        for c in summary["comparisons"]:
            lines.append(f"| `{c['router']}` | `{c['baseline']}` | {c['success_delta_pts']:+.1f} pts | {c['cost_change_pct']:+.1f}% |")
    for c in cfgs:
        share = summary["configs"][c].get("routing_share")
        if share:
            lines.append(f"\nRouting share for `{c}`: " + ", ".join(f"{k} {v * 100:.0f}%" for k, v in share.items()))
    lines += ["", "## Success by source", "", "| Source | " + " | ".join(f"`{c}`" for c in cfgs) + " |", "|---|" + "---|" * len(cfgs)]
    sources = sorted({s for c in cfgs for s in summary["by_source"][c]})
    for s in sources:
        lines.append(f"| {s} | " + " | ".join(
            f"{_pct(summary['by_source'][c].get(s, {}).get('success_rate'))} (n={summary['by_source'][c].get(s, {}).get('n', 0)})"
            for c in cfgs) + " |")
    lines += ["", "## Success by scenario", "", "| Scenario | " + " | ".join(f"`{c}`" for c in cfgs) + " |", "|---|" + "---|" * len(cfgs)]
    cats = sorted({s for c in cfgs for s in summary["by_category"][c]})
    for s in cats:
        lines.append(f"| {s} | " + " | ".join(
            f"{_pct(summary['by_category'][c].get(s, {}).get('success_rate'))}" for c in cfgs) + " |")
    fails = [r for r in results if not r.get("success")]
    lines += ["", f"## Failures ({len(fails)})", ""]
    for r in sorted(fails, key=lambda r: (r["config"], r["case_id"]))[:200]:
        lines.append(f"- `{r['config']}` / `{r['case_id']}`: {'; '.join(r.get('failure_reasons', []))}")
    return "\n".join(lines) + "\n"


def to_html(md_summary: dict, results: list[dict], meta: dict) -> str:
    cfgs = list(md_summary["configs"])
    rows = []
    for key, label, fmt in METRIC_ROWS:
        vals = [md_summary["configs"][c].get(key) for c in cfgs]
        if all(v is None for v in vals):
            continue
        rows.append(f"<tr><th>{html.escape(label)}</th>" + "".join(f"<td>{html.escape(fmt(v))}</td>" for v in vals) + "</tr>")
    bars = []
    maxc = max((md_summary["configs"][c].get("avg_cost_usd") or 0) for c in cfgs) or 1
    for c in cfgs:
        s = md_summary["configs"][c]
        sr = s.get("success_rate") or 0
        cost = s.get("avg_cost_usd") or 0
        bars.append(
            f"<div class='bar'><span class='lbl'>{html.escape(c)}</span>"
            f"<span class='track'><span class='fill ok' style='width:{sr * 100:.1f}%'></span></span><span class='val'>{sr * 100:.1f}% success</span>"
            f"<span class='track'><span class='fill cost' style='width:{cost / maxc * 100:.1f}%'></span></span><span class='val'>${cost:.4f}/conv</span></div>")
    fails = [r for r in results if not r.get("success")][:150]
    fail_rows = "".join(
        f"<details><summary><code>{html.escape(r['config'])}</code> · <code>{html.escape(r['case_id'])}</code> — "
        f"{html.escape('; '.join(r.get('failure_reasons', [])))}</summary><pre>"
        + html.escape("\n".join(f"{m['role'].upper()}: {m['text']}" for m in r.get("transcript", [])))
        + "\n\nTOOLS:\n" + html.escape("\n".join(json.dumps(t) for t in r.get("tool_log", []))) + "</pre></details>"
        for r in fails)
    return f"""<!DOCTYPE html><html><head><meta charset="utf-8"><title>Support agent eval report</title>
<style>
body{{font:14px/1.5 -apple-system,Segoe UI,Roboto,sans-serif;max-width:1100px;margin:32px auto;padding:0 16px;color:#1d2433;background:#fff}}
h1{{font-size:22px}} h2{{font-size:17px;margin-top:28px}} table{{border-collapse:collapse;width:100%}}
th,td{{border-bottom:1px solid #e3e6ec;padding:6px 10px;text-align:left}} td{{font-variant-numeric:tabular-nums}}
.bar{{display:grid;grid-template-columns:260px 1fr 120px 1fr 120px;gap:8px;align-items:center;margin:6px 0}}
.track{{background:#eef1f5;border-radius:4px;height:12px;display:block}} .fill{{display:block;height:12px;border-radius:4px}}
.ok{{background:#2f6fde}} .cost{{background:#d98a1c}} .lbl{{font-family:monospace;font-size:12px}} .val{{font-size:12px;color:#556}}
pre{{white-space:pre-wrap;background:#f6f7f9;padding:10px;border-radius:6px;font-size:12px}} summary{{cursor:pointer;margin:4px 0}}
.meta{{color:#556}}
</style></head><body>
<h1>Support agent eval report</h1>
<p class="meta">Cases: {meta.get('n_cases')} · Simulator: {html.escape(str(meta.get('simulator')))} · Judge: {html.escape(str(meta.get('judge') or 'none'))} · Started: {html.escape(str(meta.get('started')))}</p>
<h2>Success vs cost</h2>{''.join(bars)}
<h2>Headline metrics</h2><table><tr><th>Metric</th>{''.join(f'<th>{html.escape(c)}</th>' for c in cfgs)}</tr>{''.join(rows)}</table>
<h2>Failures (first 150, click to see transcript)</h2>{fail_rows or '<p>None</p>'}
</body></html>"""


def write_report(run_dir: str | Path) -> dict:
    run_dir = Path(run_dir)
    results = load_results(run_dir)
    meta = json.loads((run_dir / "run.json").read_text()) if (run_dir / "run.json").exists() else {}
    summary = summarize(results)
    (run_dir / "summary.json").write_text(json.dumps(summary, indent=2))
    (run_dir / "report.md").write_text(to_markdown(summary, results, meta))
    (run_dir / "report.html").write_text(to_html(summary, results, meta))
    return summary
