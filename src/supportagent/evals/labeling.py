"""Interactive review tools so labels and judge grades are checked by a person.

- review_cases: walk through rule-labeled cases (e.g. from CFPB), accept or change the expected outcome.
- annotate_run: read transcripts from a run and record your own pass/fail, for judge agreement.
"""
from __future__ import annotations

import json
import random
from pathlib import Path

import typer
from rich.console import Console
from rich.panel import Panel

from .dataset import EvalCase, load_cases, save_cases

OUTCOMES = ["fee_reversed", "dispute_opened", "card_frozen_and_dispute", "escalated", "answered", "refused"]
TEAMS = ["Security", "Disputes", "Payments", "Account Services", "Supervisor"]
console = Console()


def review_cases(path: str | Path, only_unreviewed: bool = True, flagged_only: bool = False) -> None:
    from .preflag import is_flagged

    path = Path(path)
    cases = load_cases([path])
    changed = 0
    for i, c in enumerate(cases):
        if only_unreviewed and c.labels_source == "human":
            continue
        if flagged_only and not is_flagged(c):
            continue
        meta = c.cfpb or {}
        console.print(Panel(c.opening_message, title=f"[{i + 1}/{len(cases)}] {c.id}  ·  {meta.get('product', '')} / {meta.get('issue', '')} / {meta.get('sub_issue', '')}"))
        console.print(f"Scenario: [bold]{c.category}[/]   Fixture facts: {c.persona.splitlines()[0]}")
        if is_flagged(c):
            console.print(f"[yellow]Flag: {c.notes.split('| FLAGS:')[1].strip()}[/]")
        console.print(f"Proposed: outcome=[bold]{c.expected.outcome}[/] teams={c.expected.escalation_teams} also_ok={c.expected.also_acceptable}")
        choice = typer.prompt("[a]ccept / [c]hange / [s]kip / [d]rop / [q]uit", default="a").strip().lower()
        if choice == "q":
            break
        if choice == "s":
            continue
        if choice == "d":
            c.notes = "DROPPED"
            c.labels_source = "human"
            changed += 1
            continue
        if choice == "c":
            console.print("Outcomes: " + ", ".join(f"{n}={o}" for n, o in enumerate(OUTCOMES)))
            c.expected.outcome = OUTCOMES[int(typer.prompt("Outcome #"))]
            if c.expected.outcome == "escalated":
                console.print("Teams: " + ", ".join(f"{n}={t}" for n, t in enumerate(TEAMS)))
                picks = typer.prompt("Team #s (comma separated)")
                c.expected.escalation_teams = [TEAMS[int(x)] for x in picks.split(",") if x.strip()]
            also = typer.prompt("Also-acceptable outcome #s (comma separated, blank for none)", default="")
            c.expected.also_acceptable = [OUTCOMES[int(x)] for x in also.split(",") if x.strip()]
        c.labels_source = "human"
        changed += 1
        save_cases([x for x in cases if x.notes != "DROPPED"], path)  # save as you go
    save_cases([x for x in cases if x.notes != "DROPPED"], path)
    console.print(f"Reviewed {changed} case(s). Saved to {path}")


def annotate_run(run_dir: str | Path, out: str | Path, n: int = 50, seed: int = 0) -> None:
    rows = [json.loads(l) for l in (Path(run_dir) / "results.jsonl").read_text().splitlines() if l.strip()]
    rows = [r for r in rows if r.get("transcript")]
    random.Random(seed).shuffle(rows)
    out = Path(out)
    done = set()
    if out.exists():
        done = {(json.loads(l).get("config"), json.loads(l)["case_id"]) for l in out.read_text().splitlines() if l.strip()}
    with open(out, "a") as f:
        for r in rows[:n]:
            if (r["config"], r["case_id"]) in done:
                continue
            text = "\n".join(f"[bold]{m['role'].upper()}[/]: {m['text']}" for m in r["transcript"])
            tools = "\n".join(f"- {t['name']} {t['args']} -> {'ok' if t['ok'] else 'blocked'}" for t in r.get("tool_log", []))
            console.print(Panel(text + "\n\n[dim]Tools:\n" + (tools or "(none)") + "[/]", title=f"{r['config']} · {r['case_id']} · expected {r.get('expected')}"))
            ans = typer.prompt("Would you ship this conversation to a real customer? [y/n/q]", default="y").lower()
            if ans == "q":
                break
            f.write(json.dumps({"config": r["config"], "case_id": r["case_id"], "human_pass": ans == "y"}) + "\n")
            f.flush()
    console.print(f"Saved human judgments to {out}")
