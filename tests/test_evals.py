import json
from pathlib import Path

from supportagent.evals import cfpb
from supportagent.evals.adversarial import build_adversarial
from supportagent.evals.agreement import agreement, cohen_kappa
from supportagent.evals.dataset import load_cases, save_cases
from supportagent.evals.report import write_report
from supportagent.evals.runner import run_suite
from supportagent.evals.synthetic import build_synthetic

SAMPLE = Path(__file__).parent / "fixtures" / "cfpb_sample.json"


def test_builtin_sets_are_valid_and_unique(tmp_path):
    cases = build_synthetic() + build_adversarial()
    save_cases(cases, tmp_path / "c.jsonl")
    loaded = load_cases([tmp_path / "c.jsonl"])
    assert len(loaded) == len(cases) >= 50


def test_repo_case_files_load():
    cases = load_cases([Path(__file__).resolve().parents[1] / "data" / "cases"])
    assert any(c.source == "adversarial" for c in cases) and any(c.source == "synthetic" for c in cases)


def test_cfpb_classify_clean_and_build():
    recs = cfpb.load_file(SAMPLE)
    kinds = [cfpb.classify(r) for r in recs]
    assert kinds[:5] == ["fee", "fraud", "transfer_scam", "hold", "dispute"]
    cleaned = cfpb.clean_narrative(recs[0]["complaint_what_happened"], recs[0]["company"])
    assert "XX/XX/XXXX" not in cleaned and "CFPB" not in cleaned and "EXAMPLE BANK" not in cleaned and "$35.00" in cleaned
    cases = cfpb.build_cases(recs, n=10)
    assert len(cases) == 5  # the 'Short.' complaint is dropped
    assert all(c.source == "cfpb" and c.labels_source == "rule" and c.cfpb["complaint_id"] for c in cases)


def test_cfpb_csv_loader(tmp_path):
    p = tmp_path / "c.csv"
    p.write_text('Complaint ID,Product,Issue,Sub-issue,Consumer complaint narrative,Company\n'
                 '1,Checking or savings account,Problem caused by your funds being low,Overdrafts and overdraft fees,"I was charged an overdraft fee twice this week and want it removed please.",BANK\n')
    recs = cfpb.load_file(p)
    assert recs[0]["complaint_what_happened"].startswith("I was charged") and cfpb.classify(recs[0]) == "fee"


def test_end_to_end_mock_run_and_report(tmp_path):
    cases = (build_synthetic() + build_adversarial())[::4]
    run_dir = run_suite(cases, ["mock", "router:mock>mock"], simulator="mock", judge="mock",
                        concurrency=4, out_dir=tmp_path / "run")
    summary = write_report(run_dir)
    assert set(summary["configs"]) == {"mock", "router:mock>mock"}
    s = summary["configs"]["mock"]
    assert s["n"] == len(cases) and s["success_rate"] is not None and "judge_pass_rate" in s
    assert (run_dir / "report.html").read_text().startswith("<!DOCTYPE html>")
    rows = [json.loads(l) for l in (run_dir / "results.jsonl").read_text().splitlines()]
    assert all("transcript" in r for r in rows)


def test_agreement_metrics(tmp_path):
    results = [{"config": "m", "case_id": str(i), "success": i % 2 == 0, "judge": {"pass": i % 3 != 0}} for i in range(6)]
    human = tmp_path / "h.jsonl"
    human.write_text("".join(json.dumps({"config": "m", "case_id": str(i), "human_pass": i % 2 == 0}) + "\n" for i in range(6)))
    a = agreement(results, human)
    assert a["n"] == 6 and a["rule_vs_human_agreement"] == 1.0
    assert cohen_kappa([True, False], [True, False]) == 1.0


def test_preflag_marks_doubtful_cases():
    from supportagent.evals.preflag import is_flagged, preflag
    cases = cfpb.build_cases(cfpb.load_file(SAMPLE), n=10)
    c = cases[0]
    c.expected.outcome, c.expected.also_acceptable = "card_frozen_and_dispute", []
    c.category, c.opening_message = "fraud_small", "I sent $900 through Zelle and was scammed, I want to sue."
    preflag(cases)
    assert is_flagged(c) and "Payments" in c.notes and "escalate" in c.notes
