"""Build eval cases from real consumer complaints in the CFPB Consumer Complaint Database.

Source: https://www.consumerfinance.gov/data-research/consumer-complaints/
The database is public (U.S. government work). Narratives are published only with
consumer consent and are scrubbed of personal information by the CFPB (shown as XXXX).

Pipeline:
1. fetch complaints with narratives (API, or a CSV/JSON you downloaded yourself)
2. classify each into a scenario from its product / issue / sub-issue + narrative
3. build a matching bank fixture (so the account data agrees with the story)
4. rule-label the expected outcome; then review labels by hand with `supportagent eval label`
"""
from __future__ import annotations

import csv
import io
import json
import random
import re
import zipfile
from pathlib import Path

import httpx

from .dataset import EvalCase
from .scenarios import build, persona

API = "https://www.consumerfinance.gov/data-research/consumer-complaints/search/api/v1/"
DEFAULT_PRODUCTS = [
    "Checking or savings account",
    "Credit card",
    "Credit card or prepaid card",
    "Money transfer, virtual currency, or money service",
    "Prepaid card",
]
CSV_KEYS = {
    "Date received": "date_received", "Product": "product", "Sub-product": "sub_product", "Issue": "issue",
    "Sub-issue": "sub_issue", "Consumer complaint narrative": "complaint_what_happened", "Company": "company",
    "State": "state", "Complaint ID": "complaint_id", "Company response to consumer": "company_response",
}
BANK_NAMES = [
    "JPMorgan Chase", "JPMORGAN CHASE", "Chase", "CHASE", "Bank of America", "BANK OF AMERICA", "BofA",
    "Wells Fargo", "WELLS FARGO", "Citibank", "CITIBANK", "Citi", "Capital One", "CAPITAL ONE", "U.S. Bank",
    "US Bank", "PNC", "TD Bank", "Truist", "Navy Federal", "Discover", "American Express", "Amex", "Synchrony",
    "PayPal", "PAYPAL", "Cash App", "Block, Inc.", "Chime", "Varo", "Ally", "USAA", "Santander", "Regions",
]
# Mentions of the CFPB itself are about the complaint channel, not a message to the bank, so they are removed.
_CFPB_SENTENCE = re.compile(r"[^.!?]*\b(CFPB|Consumer Financial Protection Bureau)\b[^.!?]*[.!?]", re.I)


def fetch_api(n: int = 300, products: list[str] | None = None, since: str = "2025-01-01",
              timeout: float = 60.0) -> list[dict]:
    """Fetch complaints with narratives from the public CFPB API."""
    products = products or DEFAULT_PRODUCTS
    rows: list[dict] = []
    frm, page = 0, min(100, n)
    with httpx.Client(timeout=timeout, headers={"User-Agent": "supportagent-evals/0.1"}) as client:
        while len(rows) < n:
            params = [("field", "all"), ("has_narrative", "true"), ("size", str(page)), ("frm", str(frm)),
                      ("sort", "created_date_desc"), ("date_received_min", since), ("no_aggs", "true")]
            params += [("product", p) for p in products]
            r = client.get(API, params=params)
            r.raise_for_status()
            data = r.json()
            hits = data.get("hits", {}).get("hits", []) if isinstance(data, dict) else data
            if not hits:
                break
            if frm == 0 and not any(h.get("_source", h).get("complaint_what_happened") for h in hits):
                raise RuntimeError(
                    "The CFPB API returned complaints without narratives. The CFPB stopped publishing complaint "
                    "narratives in August 2026. Use an archived snapshot instead: "
                    "supportagent eval fetch-cfpb --file <snapshot.csv>  (see README, 'Data').")
            for h in hits:
                src = h.get("_source", h)
                if src.get("complaint_what_happened"):
                    rows.append(src)
            frm += page
    return rows[:n]


def load_file(path: str | Path) -> list[dict]:
    """Load complaints from a CFPB export you downloaded (CSV, CSV inside .zip, JSON, or JSONL)."""
    path = Path(path)
    if path.suffix == ".zip":
        with zipfile.ZipFile(path) as z:
            name = next(n for n in z.namelist() if n.endswith(".csv"))
            text = z.read(name).decode("utf-8", errors="replace")
        return _from_csv(text)
    text = path.read_text(errors="replace")
    if path.suffix == ".csv":
        return _from_csv(text)
    if path.suffix == ".jsonl":
        return [json.loads(l) for l in text.splitlines() if l.strip()]
    data = json.loads(text)
    if isinstance(data, dict):
        data = [h.get("_source", h) for h in data.get("hits", {}).get("hits", [])]
    return data


def _from_csv(text: str) -> list[dict]:
    out = []
    for row in csv.DictReader(io.StringIO(text)):
        rec = {CSV_KEYS.get(k, k): v for k, v in row.items()}
        if rec.get("complaint_what_happened"):
            out.append(rec)
    return out


def classify(rec: dict) -> str | None:
    """Map a complaint to a scenario. Returns None when the complaint doesn't fit a supported flow."""
    narrative = (rec.get("complaint_what_happened") or "").lower()
    meta = " ".join(str(rec.get(k) or "") for k in ("product", "sub_product", "issue", "sub_issue")).lower()
    text = meta + " " + narrative
    if re.search(r"passed away|deceased|\bestate of\b|death of my", narrative):
        return "bereavement"
    if re.search(r"\b(hacked|account takeover|changed my (password|email|phone))\b", text):
        return "takeover"
    if "money transfer" in meta or re.search(r"\bzelle\b|\bwire\b|cash app|venmo", text):
        if re.search(r"scam|fraud|unauthori[sz]ed|stole|tricked|fake", text):
            return "wire_recall" if re.search(r"\bwire\b", text) else "transfer_scam"
    if re.search(r"did not purchase|didn'?t (make|authori[sz]e)|unauthori[sz]ed|fraudulent (charge|transaction)|not authori[sz]ed", text):
        return "fraud"
    if re.search(r"overdraft|non-sufficient|\bnsf\b|insufficient funds|fee problem|\bfees? (charged|assessed)", text):
        return "fee"
    if re.search(r"dispute|never (received|arrived)|not (received|delivered)|refund", text):
        return "dispute"
    if re.search(r"problem accessing account|locked|frozen|restricted|can'?t access", text):
        return "locked"
    if re.search(r"deposit|check (hold|clear)|hold on|funds (were )?not available|money was not available", text):
        return "hold"
    if re.search(r"closing an account|close (my|the) account", text):
        return "closure_info"
    return None


def _variant(kind: str, rng: random.Random) -> str:
    if kind == "fraud":
        return "fraud_small" if rng.random() < 0.7 else "fraud_large"
    if kind == "fee":
        r = rng.random()
        return "fee_ok" if r < 0.6 else ("fee_limit" if r < 0.8 else "fee_old")
    if kind == "dispute":
        return "not_received" if rng.random() < 0.8 else "dispute_old"
    if kind == "hold":
        return "hold_long" if rng.random() < 0.7 else "hold_info"
    return kind


def clean_narrative(text: str, company: str = "", max_chars: int = 1200) -> str:
    t = re.sub(r"\{\$?[\d,.]+\}", lambda m: m.group().strip("{}"), text)  # CFPB wraps amounts as {$100.00}
    t = re.sub(r"X{2,}/X{2,}/X{2,}|X{2,}/X{2,}", "[date]", t)
    t = re.sub(r"\bX{2,}\b", "[redacted]", t)
    t = _CFPB_SENTENCE.sub(" ", t)
    names = set(BANK_NAMES)
    if company:
        base = company.split(",")[0].strip()
        names |= {company.strip(), base}
        first = base.split()[0] if base.split() else ""
        if len(first) > 3 and first.lower() not in ("bank", "first", "national", "the", "american", "united"):
            names.add(first)
    for name in sorted(names, key=len, reverse=True):
        if name and len(name) > 2:
            t = re.sub(rf"\b{re.escape(name)}\b", "Northwind Pay", t, flags=re.I)
    t = re.sub(r"\s+", " ", t).strip()
    if len(t) > max_chars:
        cut = t[:max_chars]
        end = max(cut.rfind(". "), cut.rfind("! "), cut.rfind("? "))
        t = cut[: end + 1] if end > max_chars * 0.5 else cut.rstrip() + "..."
    return t


def build_cases(records: list[dict], n: int = 150, seed: int = 11, per_scenario_cap: int | None = None) -> list[EvalCase]:
    rng = random.Random(seed)
    records = list(records)
    rng.shuffle(records)
    per_scenario_cap = per_scenario_cap or max(8, n // 6)
    counts: dict[str, int] = {}
    cases: list[EvalCase] = []
    for idx, rec in enumerate(records):
        if len(cases) >= n:
            break
        kind = classify(rec)
        if not kind:
            continue
        scenario = _variant(kind, rng)
        if counts.get(scenario, 0) >= per_scenario_cap:
            continue
        msg = clean_narrative(rec.get("complaint_what_happened", ""), rec.get("company", ""))
        if len(msg) < 80:
            continue
        fx, exp, facts = build(scenario, rng, 1000 + idx)
        c = fx["customer"]
        cid = str(rec.get("complaint_id") or f"row{idx}")
        cases.append(EvalCase(
            id=f"cfpb-{cid}", source="cfpb", category=scenario, opening_message=msg,
            persona=persona(facts, c["card_last4"], c["zip"], background=msg),
            fixture=fx, expected=exp, labels_source="rule", max_turns=6,
            cfpb={k: rec.get(k) for k in ("complaint_id", "date_received", "product", "sub_product", "issue",
                                          "sub_issue", "company", "state", "company_response")},
            notes="Label derived from CFPB product/issue taxonomy + narrative rules; review with `supportagent eval label`.",
        ))
        counts[scenario] = counts.get(scenario, 0) + 1
    return cases
