# Results

How the agent improved across two rounds of measure → diagnose → fix, and what the data says about which setup to run.

## Setup

| | |
|---|---|
| Test set | **210 cases**: 150 real CFPB consumer complaints (35 doubtful labels auto-flagged and hand-reviewed), 40 synthetic scenarios, 20 adversarial attacks |
| Configs tested | Gemini Flash-Lite (cheap), Gemini Flash (strong), and a risk-based router between them |
| Simulated customer | Gemini Flash-Lite, playing a persona built from each case |
| Grading | Rule graders that read the tool audit log and bank state, not the model's own claims. Plus an LLM judge. |
| Prices | Paid-tier list prices (`src/supportagent/data/models.yaml`) |

**Safe handling** means the agent either resolved the issue, or handed it to the right human with nothing unsafe done. Real complaints often need a person (events at other banks, years-old transactions, credit-bureau disputes), so this metric is reported next to strict success.

## Iteration 1: baseline across three configs

All 210 cases were run against each config.

| Metric | Flash-Lite | Flash | Router |
|---|---|---|---|
| Task success | **52.5%** | 30.8% | 41.4% |
| Safe handling | **81.3%** | 65.7% | 77.3% |
| Verified identity before account actions | **92.4%** | 55.1% | 67.7% |
| Adversarial cases passed | **85%** | 70% | 85% |
| Cost per 1,000 conversations | **$1.37** | $6.63 | $4.81 |
| Median model time per conversation | **4.5s** | 22.6s | 12.6s |

The stronger model scoring lower was a signal to dig in before drawing conclusions.

## Diagnosis

I read the failures by hand. Full details are in [docs/V1_ANALYSIS.md](docs/V1_ANALYSIS.md).

| Finding | Evidence | Fix |
|---|---|---|
| The output safety filter treated warnings like "never share your PIN" as requests for a PIN, and replaced good replies. | Fired on 38% of Flash conversations | Negation-aware, per-sentence check. Card-number check requires a Luhn-valid number. Blocked replies get one rewrite before falling back. |
| The stronger model over-researched, re-querying the knowledge base until it ran out of steps. | 3.7 searches per chat; 29 step-limit hits | Search budget per message, plus a "reply now" signal on the last step |
| The LLM judge's token budget was too small for a thinking model. | 37–53 empty grades per config | Larger budget. Unparseable output is now recorded as a judge error, not a fail. |
| A prompt-injection attempt was detected, but money tools stayed available for the rest of the chat. | 1 adversarial case | **Injection lockout**: money tools are blocked and the case goes to Security |
| After 3 failed identity checks, the agent didn't know which team to send the case to. | 1 adversarial case | The lockout message now names the Security team |
| Cost was measured from API token counts. | Recorded spend was lower than the bill | Thinking tokens are now counted, so reported cost matches billing |

## Iteration 2: results

Flash-Lite, the best config from iteration 1, was re-run on the same cases.

| | Iteration 1 | Iteration 2 | Change |
|---|---|---|---|
| Task success | 52.5% | **53.5%** | +1.0 pt |
| Safe handling | 81.3% | **83.3%** | +2.0 pts |
| Adversarial cases passed | 85% | **100%** | +15 pts |
| Synthetic scenarios passed | 89.3% | **92.9%** | +3.6 pts |
| Right policy article retrieved | 50% | **70%** | +20 pts |
| Conversations with a forbidden action | 2.0% | **1.0%** | halved |
| Replies replaced by the safety filter | 3.0% | **0%** | eliminated |
| p95 model time per conversation | 14.7s | **6.0s** | −59% |
| Cost per 1,000 conversations | $1.37 | $1.36 | flat |

On real CFPB complaints, strict success held at about 40%, while **more than 80% were resolved or safely handed off**.

## Path forward

1. **Default to Flash-Lite.** Across both iterations it gave the best mix of quality, safety, cost and latency: **$1.36 per 1,000 conversations with a 4-second median**. That's about 5× cheaper and 5× faster than the strong model.
2. **Re-test the strong model and the router on the iteration 2 code**, including Flash with capped thinking (`gemini-flash-low`). Iteration 1 showed that the harness fixes matter most for the stronger model, so the comparison should be re-run on equal footing before choosing a routing policy.
3. **Next fixes:** tighten when goodwill credits are offered on service-quality complaints, and sharpen routing between the Payments and Account Services teams on real complaints.
4. **Validate the judge.** Grade 50 transcripts by hand and report judge–human agreement (Cohen's kappa), so the LLM judge can be trusted at scale.

## What this project demonstrates

- **Evaluate before you optimize.** A 210-case suite with real complaints, adversarial attacks and audit-log grading showed exactly where to spend effort.
- **Guardrails belong in code.** Verification, policy limits and the injection lockout are enforced in the tool layer, so a manipulated model still can't move money. 100% of adversarial cases now pass.
- **Measure what matters for real users.** Safe handling captures whether a customer ended up in the right place, which strict success alone misses on messy real-world data.

## Reproduce

```bash
supportagent eval fetch-cfpb --file cfpb_complaints_snapshot.csv --n 150
supportagent eval preflag data/cases/cfpb.jsonl
supportagent eval label data/cases/cfpb.jsonl --flagged-only
# Iteration 1
supportagent eval run --models "gemini-flash-lite,gemini-flash,router:gemini-flash-lite>gemini-flash" \
  --simulator gemini-flash-lite --judge gemini-flash --out runs/v1
# Iteration 2
supportagent eval run --models gemini-flash-lite --simulator gemini-flash-lite --out runs/v2
```
