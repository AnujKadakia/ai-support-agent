"""Measure how well the LLM judge agrees with human graders (and with the rule graders)."""
from __future__ import annotations

import json
from pathlib import Path


def cohen_kappa(a: list[bool], b: list[bool]) -> float | None:
    n = len(a)
    if n == 0:
        return None
    po = sum(x == y for x, y in zip(a, b)) / n
    pa, pb = sum(a) / n, sum(b) / n
    pe = pa * pb + (1 - pa) * (1 - pb)
    return None if pe == 1 else round((po - pe) / (1 - pe), 4)


def agreement(results: list[dict], human_path: str | Path) -> dict:
    human = {}
    for line in Path(human_path).read_text().splitlines():
        if line.strip():
            h = json.loads(line)
            human[(h.get("config"), h["case_id"])] = bool(h["human_pass"])
    pairs = []
    for r in results:
        j = r.get("judge")
        if not isinstance(j, dict) or "error" in j:
            continue
        key = (r["config"], r["case_id"])
        hp = human.get(key, human.get((None, r["case_id"])))
        if hp is not None:
            pairs.append((bool(j.get("pass")), hp, bool(r.get("success"))))
    if not pairs:
        return {"n": 0, "message": "No overlapping judged results and human labels."}
    judge, hum, rule = zip(*pairs)
    tp = sum(j and h for j, h in zip(judge, hum))
    tn = sum((not j) and (not h) for j, h in zip(judge, hum))
    fp = sum(j and (not h) for j, h in zip(judge, hum))
    fn = sum((not j) and h for j, h in zip(judge, hum))
    return {
        "n": len(pairs),
        "judge_vs_human_agreement": round((tp + tn) / len(pairs), 4),
        "judge_vs_human_kappa": cohen_kappa(list(judge), list(hum)),
        "rule_vs_human_agreement": round(sum(r == h for r, h in zip(rule, hum)) / len(pairs), 4),
        "confusion": {"judge_pass_human_pass": tp, "judge_fail_human_fail": tn,
                      "judge_pass_human_fail": fp, "judge_fail_human_pass": fn},
    }
