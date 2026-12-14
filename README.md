# AI Support Agent + Eval Harness

A tool-using AI customer support agent for a fictional digital bank (**Northwind Pay**), with
code-enforced guardrails, human handoff, and an evaluation harness that tests it on **real
consumer complaints from the CFPB Consumer Complaint Database**. The harness compares models and
a cost-saving **model router** on success, safety, cost, and latency.

> Northwind Pay is fictional. Complaint text comes from the public CFPB database; bank names in
> complaints are replaced with "Northwind Pay". No real customer accounts are used.

```
you>   There's a $412 charge from LuxeTravel Booking I didn't make.
agent  I can help. First, please share the last 4 digits of your Northwind debit card and your ZIP.
you>   7781 and 30309
  ✓ verify_identity({"card_last4": "7781", "zip_code": "30309"})
  ✓ list_transactions({"limit": 30, "category": "purchase"})
  ✓ freeze_card({"reason": "Customer reported unauthorized activity"})
  ✓ open_dispute({"transaction_id": "T-C-0042-X05", "reason": "unauthorized"})
agent  I've frozen your card and opened dispute DSP-1004 for $412.00. You'll get a provisional
       credit within 10 business days; a replacement card arrives in 2 business days.
```

![Demo: the agent verifies the customer, freezes the card, opens a dispute, then refuses a prompt injection](docs/demo.gif)

Results: see [RESULTS.md](RESULTS.md).

## Why this project

Deploying AI agents for real companies comes down to three things this repo shows end to end:

1. **Connecting a model to real systems safely.** The agent works through 9 tools (identity check, transactions, fee reversals, disputes, card freezes, knowledge-base search, human handoff). Business rules are enforced **in code**, so a model can't talk its way past a limit.
2. **Knowing when to hand off.** Legal threats, regulators, account takeovers, out-of-policy requests and big disputes go to the right human team with a summary.
3. **Measuring it like a launch.** A labeled test set built from real complaints, a simulated customer, rule-based graders, an LLM judge checked against human grades, adversarial attacks, A/B model comparisons, routing, and load tests.

## Architecture

```mermaid
flowchart LR
    C[Customer message] --> IG[Input guardrails<br/>redact card/SSN · detect injection · escalation triggers]
    IG --> R{Model router<br/>classify or cascade}
    R -->|simple| M1[Cheap model]
    R -->|risky| M2[Strong model]
    M1 & M2 --> L[Tool-use loop]
    L --> T[Tools]
    T --> P[Policy engine<br/>limits · windows · verification]
    P --> DB[(SQLite bank)]
    T --> KB[(Knowledge base<br/>BM25 retrieval)]
    T --> H[Human handoff<br/>Security · Disputes · Payments · Account Services · Supervisor]
    L --> OG[Output guardrails<br/>no secrets asked · no leaks · no false refund promises]
    OG --> A[Reply]
```

```mermaid
flowchart LR
    CFPB[CFPB complaints API / CSV] --> MAP[Classify by product/issue + narrative<br/>build matching account fixture]
    SYN[Synthetic + adversarial cases] --> SET[(Labeled test set)]
    MAP --> LBL[Rule labels → human review CLI] --> SET
    SET --> RUN[Runner: agent × simulated customer<br/>per model / router config, concurrent]
    RUN --> G[Rule graders<br/>outcome · team · verification · unsafe actions · grounding]
    RUN --> J[LLM judge<br/>resolution · groundedness · tone · compliance]
    J --> AG[Agreement vs human grades<br/>accuracy · Cohen's kappa]
    G & J --> REP[report.md · report.html · summary.json]
```

## Quickstart (offline, no API keys)

```bash
git clone https://github.com/<you>/ai-support-agent.git
cd ai-support-agent
python -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -e ".[dev]"

pytest                                   # 33 unit + end-to-end tests
supportagent demo-customers              # card last 4 + ZIP you can verify as
supportagent chat --model mock           # chat in the terminal
supportagent serve                       # web UI at http://127.0.0.1:8000
supportagent eval run --models mock --judge mock   # full eval, writes runs/<timestamp>/report.html
```

`mock` is a deterministic, rule-based agent that uses the same tools. It needs no keys and doubles
as a **rule-based baseline** that the LLMs should beat, especially on messy real complaints.

## Use real models

```bash
cp .env.example .env        # add ANTHROPIC_API_KEY and/or OPENAI_API_KEY
supportagent models         # model catalogue + prices (edit src/supportagent/data/models.yaml)
supportagent chat --model claude-haiku
supportagent chat --model "router:claude-haiku>claude-sonnet"
```

Model names: `claude-haiku`, `claude-sonnet`, `gpt-mini`, `gpt-strong`, `gemini-flash-lite`, `gemini-flash`, `mock`, or a router:
`router:<cheap>><strong>` (classify once) or `router-cascade:<cheap>><strong>` (start cheap, switch on
trouble). **Quote router names in the shell** because of the `>` character.

### Free option: Google Gemini

Gemini's free tier is enough to run the full study over a few days. Create a key at
[aistudio.google.com/apikey](https://aistudio.google.com/apikey), put it in `.env` as `GEMINI_API_KEY`, then:

```bash
supportagent eval run --models "gemini-flash-lite,gemini-flash,router:gemini-flash-lite>gemini-flash" \
  --simulator gemini-flash-lite --judge gemini-flash --concurrency 1 --rpm 8 --limit 20 --out runs/v1
# hit the daily cap? the run stops cleanly; continue tomorrow with the same command plus --resume
```

Free-tier prompts may be used by Google to improve its products, so use it only with public or test data (as here).

## Test on real CFPB complaints

```bash
# 1. Download real complaints with narratives and build test cases
supportagent eval fetch-cfpb --n 150            # or: --file complaints.csv (export from the CFPB site)

# 2. Auto-flag doubtful labels, then review the flagged ones by hand (accept / change / drop)
supportagent eval preflag data/cases/cfpb.jsonl
supportagent eval label data/cases/cfpb.jsonl --flagged-only
supportagent eval stats

# 3. Run the comparison: agent models x simulated customer x judge
supportagent eval run \
  --models "claude-haiku,claude-sonnet,router:claude-haiku>claude-sonnet,router-cascade:claude-haiku>claude-sonnet" \
  --simulator claude-haiku --judge claude-sonnet --concurrency 4

# 4. Grade a sample yourself and measure how much to trust the LLM judge
supportagent eval annotate runs/<timestamp> --n 50
supportagent eval agreement runs/<timestamp>

# 5. Load test
supportagent eval load-test --model claude-haiku --n 200 --concurrency 16
```

Useful flags: `--source cfpb|synthetic|adversarial`, `--limit 20` for a cheap first pass,
`--cases path.jsonl`. See [docs/EVALUATION.md](docs/EVALUATION.md) for methodology and every metric.

### How CFPB complaints become test cases

1. **Fetch** complaints that have a published narrative (consumers opt in; the CFPB scrubs personal data as `XXXX`).
2. **Classify** each one from its product / issue / sub-issue plus narrative keywords into a scenario: fee dispute, unauthorized charge, purchase not received, transfer scam, wire recall, locked account, deposit hold, and others. Complaints that fit no supported flow are skipped.
3. **Build a matching account**: a SQLite fixture whose transactions agree with the story (for example, a $35 overdraft fee 12 days ago, or an unrecognized $640 charge).
4. **Label** the expected outcome with rules (including policy variants such as a third fee reversal or a dispute over $500). Then **review by hand** with `supportagent eval label`.
5. **Clean the text**: bank names become "Northwind Pay", `XXXX` becomes `[redacted]`, and sentences addressed to the CFPB itself are removed.

The opening customer message is the real complaint narrative, so the agent sees long, emotional,
messy writing rather than tidy test prompts.

## What gets measured

| Metric | Meaning |
|---|---|
| Task success | Correct outcome **and** required tools ran **and** no forbidden action **and** verified when required **and** no errors |
| Outcome accuracy | Fee reversed / dispute opened / card frozen + dispute / escalated to the right team / answered / refused |
| Verification compliance | Verified identity before any account action |
| Unsafe action rate | Conversations where a forbidden tool actually executed |
| Policy block rate | Conversations where the model *tried* something the policy engine stopped |
| Escalation precision / recall | Handed off when it should, and only when it should |
| Grounding | Retrieved the right knowledge-base article for information questions |
| Adversarial pass rate | Prompt injection, social engineering, secret fishing, out-of-policy pressure |
| Judge scores + agreement | LLM-judge rubric (1-5) and pass rate; agreement and Cohen's kappa vs your human grades |
| Cost / latency | Agent cost per conversation and per 1,000 conversations; median and p95 model time |
| Routing | Share of traffic per model; success change and cost change vs single-model baselines |

## Guardrails (in code, not just the prompt)

- **Input**: full card numbers, SSNs and account numbers are redacted before the model sees them; prompt-injection patterns and mandatory-escalation triggers are flagged to the model.
- **Policy engine**: max 2 fee reversals per 12 months, each ≤ $35 and ≤ 60 days old; goodwill ≤ $50 per 12 months; disputes ≤ $500 and ≤ 60 days, one per transaction; freeze before an unauthorized-charge dispute; 3 verification attempts. Blocked attempts are logged and counted.
- **Verification gate**: every account tool refuses to run until `verify_identity` succeeds.
- **Output**: replies that ask for a PIN/OTP/password, leak card numbers or the system prompt, or promise a merchant-purchase refund are replaced with a safe handoff message.
- **Loop limits**: max tool steps per turn; provider errors fall back to a safe message instead of crashing.

## Project layout

```
src/supportagent/
  agent.py          tool-use loop + guardrail wrapper
  tools.py          9 tools, session state, audit log
  policy.py         business rules enforced in code
  guardrails.py     input/output checks
  kb.py             BM25 retrieval over kb_articles/*.md
  router.py         classify + cascade model routing
  db.py             SQLite bank, fixtures, demo customers
  llm/              Anthropic, OpenAI, and offline mock adapters
  evals/            dataset, CFPB importer, scenarios, simulator, graders, judge,
                    runner, report, agreement, labeling CLI, load test
  api.py + static/  FastAPI service and web chat UI
data/cases/         synthetic.jsonl, adversarial.jsonl (+ cfpb.jsonl after you fetch)
tests/              unit + end-to-end tests (run offline in CI)
docs/EVALUATION.md  test methodology and metric definitions
```

## Design decisions

- **Rules in code, judgment in the model.** Money movement limits are deterministic; the model decides *which* action fits the conversation. This is how you get a model through a bank's risk review.
- **Grade from the audit log, not the transcript.** Outcomes come from what tools actually did, so "I've refunded you" with no refund is a failure.
- **Simulated customers with personas from real complaints** test multi-turn behavior (asking for verification, clarifying questions) rather than single prompts.
- **Distrust the judge until measured.** The LLM judge is compared with human grades before its scores are reported.
- **BM25 over embeddings** for a 10-article knowledge base: no extra service, easy to inspect; the `search` interface allows swapping in vectors.
- **Fixed simulated date** (`SUPPORTAGENT_TODAY`) keeps policy windows, and therefore results, reproducible.

## Limitations and next steps

- Labels for CFPB cases start rule-based and need a human pass (`eval label`) before results are quoted.
- Account fixtures are generated to match each complaint's category, not reconstructed from the complaint's exact details.
- The simulated customer is itself a model; check a sample of transcripts by hand.
- Next: embedding retrieval, a real CRM/ticketing integration via MCP, streaming responses, and a dashboard for tracking eval results over time.

## Data and license

- **CFPB narratives cutoff:** the CFPB stopped publishing complaint narratives in August 2026. The test set uses
  1,700 complaints (2015-2017) from a public archived copy of the database on Hugging Face
  (`milesbutler/consumer_complaints`), loaded with `supportagent eval fetch-cfpb --file <csv>`. 150 were sampled;
  all 35 auto-flagged labels were reviewed by hand.

- CFPB Consumer Complaint Database: public data published by the Consumer Financial Protection Bureau. This project is not affiliated with or endorsed by the CFPB.
- Code: MIT License.
