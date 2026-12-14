"""Command-line interface: `supportagent --help`."""
from __future__ import annotations

import json
import os
from pathlib import Path

import typer
from rich.console import Console
from rich.table import Table

from .config import CASES_DIR, models

app = typer.Typer(add_completion=False, help="Northwind Pay AI support agent + eval harness.")
eval_app = typer.Typer(add_completion=False, help="Build test sets, run evals, compare models and routing.")
app.add_typer(eval_app, name="eval")
console = Console()


# ----------------------------------------------------------------------------- agent
@app.command()
def chat(model: str = typer.Option(os.environ.get("SUPPORTAGENT_MODEL", "mock"), help="Model name or router:cheap>strong"),
         show_tools: bool = typer.Option(True, help="Print tool calls")):
    """Chat with the agent in your terminal, using the demo bank."""
    from .db import demo_bank, demo_fixtures
    from .evals.runner import AgentConfig
    from .tools import Session

    session = Session(demo_bank())
    agent = AgentConfig(model).build(session)
    c = demo_fixtures()[0]["customer"]
    console.print(f"[bold]Northwind Pay support[/] · model [cyan]{model}[/] · type 'quit' to exit")
    console.print(f"[dim]Demo customer: {c['name']}, card last 4 {c['card_last4']}, ZIP {c['zip']} (see `supportagent demo-customers`)[/]")
    while True:
        try:
            text = console.input("[bold blue]you>[/] ")
        except (EOFError, KeyboardInterrupt):
            break
        if text.strip().lower() in ("quit", "exit"):
            break
        res = agent.respond(text)
        if show_tools:
            for t in res.tool_calls:
                mark = "[green]✓[/]" if t["ok"] else "[yellow]⛔[/]"
                console.print(f"  {mark} [dim]{t['name']}({json.dumps(t['args'])}){' blocked by ' + t['blocked_by'] if t['blocked_by'] else ''}[/]")
            if res.guardrail_events:
                console.print(f"  [magenta]guardrails: {', '.join(res.guardrail_events)}[/]")
        console.print(f"[bold green]agent>[/] {res.reply}  [dim](${res.cost_usd:.4f}, {res.latency_s}s)[/]")


@app.command()
def serve(host: str = "127.0.0.1", port: int = 8000,
          model: str = typer.Option(os.environ.get("SUPPORTAGENT_MODEL", "mock"))):
    """Run the HTTP API and web UI (http://127.0.0.1:8000)."""
    import uvicorn

    os.environ["SUPPORTAGENT_MODEL"] = model
    uvicorn.run("supportagent.api:app", host=host, port=port)


@app.command("demo-customers")
def demo_customers():
    """List demo customers you can verify as in chat."""
    from .db import demo_fixtures

    t = Table("Customer ID", "Name", "Card last 4", "ZIP")
    for f in demo_fixtures():
        c = f["customer"]
        t.add_row(c["id"], c["name"], c["card_last4"], c["zip"])
    console.print(t)


@app.command("models")
def list_models():
    """Show the model catalogue and prices (edit src/supportagent/data/models.yaml)."""
    t = Table("Name", "Provider", "Model ID", "$/1M in", "$/1M out", "Tier")
    for m in models().values():
        t.add_row(m.name, m.provider, m.model, f"{m.input_per_mtok}", f"{m.output_per_mtok}", m.tier)
    console.print(t)


# ----------------------------------------------------------------------------- eval
@eval_app.command("build-builtin")
def build_builtin(out_dir: Path = CASES_DIR):
    """(Re)generate the bundled synthetic and adversarial case files."""
    from .evals.adversarial import build_adversarial
    from .evals.dataset import save_cases
    from .evals.synthetic import build_synthetic

    syn, adv = build_synthetic(), build_adversarial()
    save_cases(syn, out_dir / "synthetic.jsonl")
    save_cases(adv, out_dir / "adversarial.jsonl")
    console.print(f"Wrote {len(syn)} synthetic and {len(adv)} adversarial cases to {out_dir}")


@eval_app.command("fetch-cfpb")
def fetch_cfpb(n: int = typer.Option(150, help="Number of eval cases to build"),
               out: Path = typer.Option(CASES_DIR / "cfpb.jsonl"),
               since: str = typer.Option("2025-01-01", help="Only complaints received on/after this date"),
               file: Path | None = typer.Option(None, help="Use a CFPB export you downloaded (CSV, CSV.zip, JSON) instead of the API"),
               pool: int = typer.Option(1500, help="How many raw complaints to pull before sampling"),
               seed: int = 11):
    """Download real consumer complaints from the CFPB and turn them into eval cases."""
    from .evals import cfpb
    from .evals.dataset import save_cases, summarize

    if file:
        records = cfpb.load_file(file)
        console.print(f"Loaded {len(records)} complaints with narratives from {file}")
    else:
        console.print(f"Fetching up to {pool} complaints from the CFPB API ...")
        records = cfpb.fetch_api(n=pool, since=since)
        console.print(f"Fetched {len(records)} complaints with narratives")
    raw_path = out.with_suffix(".raw.jsonl")
    raw_path.parent.mkdir(parents=True, exist_ok=True)
    raw_path.write_text("".join(json.dumps(r) + "\n" for r in records))
    cases = cfpb.build_cases(records, n=n, seed=seed)
    save_cases(cases, out)
    console.print(f"Built {len(cases)} cases -> {out}  (raw complaints saved to {raw_path})")
    console.print(summarize(cases))
    console.print("[yellow]Next: review the rule-based labels with `supportagent eval label " + str(out) + "`[/]")


@eval_app.command("preflag")
def preflag_cmd(path: Path):
    """Automatically flag CFPB cases whose rule-based label looks doubtful (writes flags into the file)."""
    from .evals.dataset import load_cases, save_cases
    from .evals.preflag import is_flagged, preflag

    cases = load_cases([path])
    stats = preflag(cases)
    save_cases(cases, path)
    t = Table("Case", "Scenario", "Label", "Why flagged")
    for c in cases:
        if is_flagged(c):
            t.add_row(c.id, c.category, c.expected.outcome, c.notes.split("| FLAGS:")[1].strip()[:160])
    console.print(t)
    console.print(f"Flagged {stats['flagged']} of {stats['cfpb_cases']} CFPB cases. Review them with "
                  f"`supportagent eval label {path} --flagged-only`")


@eval_app.command("label")
def label(path: Path, all_cases: bool = typer.Option(False, "--all", help="Include already-reviewed cases"),
          flagged_only: bool = typer.Option(False, help="Only review cases flagged by `eval preflag`")):
    """Review and correct expected outcomes by hand (marks them labels_source=human)."""
    from .evals.labeling import review_cases

    review_cases(path, only_unreviewed=not all_cases, flagged_only=flagged_only)


@eval_app.command("stats")
def stats(paths: list[Path] = typer.Argument(None)):
    """Summarize case files (counts by source, scenario, outcome, label source)."""
    from .evals.dataset import load_cases, summarize

    cases = load_cases(paths or [CASES_DIR])
    s = summarize(cases)
    s["human_labeled"] = sum(c.labels_source == "human" for c in cases)
    console.print_json(json.dumps(s))


@eval_app.command("run")
def run(models_: str = typer.Option("mock", "--models", help="Comma-separated configs, e.g. 'claude-haiku,claude-sonnet,router:claude-haiku>claude-sonnet'"),
        cases: list[Path] = typer.Option(None, "--cases", help="Case files or folders (default: data/cases)"),
        simulator: str = typer.Option("mock", help="Model that plays the customer"),
        judge: str | None = typer.Option(None, help="Model for LLM-as-judge scoring (omit to skip)"),
        source: str | None = typer.Option(None, help="Only run cases from this source: cfpb, synthetic, adversarial"),
        limit: int | None = typer.Option(None, help="Run only the first N cases (after filtering)"),
        concurrency: int = typer.Option(4),
        max_turns: int | None = typer.Option(None),
        out: Path | None = typer.Option(None, help="Output folder (default runs/<timestamp>)"),
        resume: bool = typer.Option(False, help="Continue an interrupted run in --out (skips finished cases)"),
        rpm: float = typer.Option(0, help="Max requests per minute per provider (e.g. 8 for Gemini free tier)")):
    """Run the eval suite and write results + reports."""
    from .evals.dataset import load_cases
    from .evals.report import write_report
    from .evals.runner import run_suite

    all_cases = load_cases(cases or [CASES_DIR])
    if source:
        all_cases = [c for c in all_cases if c.source == source]
    if limit:
        all_cases = all_cases[:limit]
    configs = [m.strip() for m in models_.split(",") if m.strip()]
    if rpm:
        os.environ["SUPPORTAGENT_RPM"] = str(rpm)
    if resume and not out:
        raise typer.BadParameter("--resume needs --out <run folder>")
    console.print(f"Running {len(all_cases)} cases x {len(configs)} config(s) · simulator={simulator} · judge={judge or 'none'}")

    def progress(done, total, r):
        mark = "[green]pass[/]" if r.get("success") else "[red]fail[/]"
        console.print(f"[{done}/{total}] {mark} {r['config']} · {r['case_id']}"
                      + ("" if r.get("success") else f" · {'; '.join(r.get('failure_reasons', []))[:140]}"))

    run_dir = run_suite(all_cases, configs, simulator=simulator, judge=judge, concurrency=concurrency,
                        out_dir=out, max_turns=max_turns, progress=progress, resume=resume)
    meta = json.loads((run_dir / "run.json").read_text())
    if meta.get("stopped"):
        console.print(f"[yellow]{meta['stopped']}[/]")
    summary = write_report(run_dir)
    _print_summary(summary)
    console.print(f"\nReports: {run_dir / 'report.md'}  and  {run_dir / 'report.html'}")


@eval_app.command("report")
def report(run_dir: Path):
    """Rebuild reports for an existing run folder."""
    from .evals.report import write_report

    _print_summary(write_report(run_dir))
    console.print(f"Reports: {run_dir / 'report.md'}  and  {run_dir / 'report.html'}")


@eval_app.command("annotate")
def annotate(run_dir: Path, out: Path = typer.Option(Path("data/human_judgments.jsonl")), n: int = 50):
    """Grade sampled transcripts yourself (for judge-agreement)."""
    from .evals.labeling import annotate_run

    annotate_run(run_dir, out, n=n)


@eval_app.command("agreement")
def agreement_cmd(run_dir: Path, human: Path = typer.Option(Path("data/human_judgments.jsonl"))):
    """Compare LLM-judge pass/fail and rule graders against your human grades."""
    from .evals.agreement import agreement
    from .evals.runner import load_results

    console.print_json(json.dumps(agreement(load_results(run_dir), human)))


@eval_app.command("load-test")
def load_test_cmd(model: str = "mock", n: int = 200, concurrency: int = 16,
                  url: str | None = typer.Option(None, help="Test a running server instead, e.g. http://127.0.0.1:8000")):
    """Run many conversations concurrently and report throughput, latency, errors and cost."""
    from .evals.dataset import load_cases
    from .evals.loadtest import load_test, load_test_http

    if url:
        console.print_json(json.dumps(load_test_http(url, n=n, concurrency=concurrency)))
    else:
        cases = [c for c in load_cases([CASES_DIR]) if c.source == "synthetic"]
        console.print_json(json.dumps(load_test(cases, model, n=n, concurrency=concurrency)))


def _print_summary(summary: dict) -> None:
    from .evals.report import METRIC_ROWS

    cfgs = list(summary["configs"])
    t = Table("Metric", *cfgs)
    for key, label, fmt in METRIC_ROWS:
        vals = [summary["configs"][c].get(key) for c in cfgs]
        if any(v is not None for v in vals):
            t.add_row(label, *[fmt(v) for v in vals])
    console.print(t)
    for c in summary.get("comparisons", []):
        console.print(f"Router {c['router']} vs {c['baseline']}: success {c['success_delta_pts']:+.1f} pts, cost {c['cost_change_pct']:+.1f}%")


if __name__ == "__main__":
    app()
