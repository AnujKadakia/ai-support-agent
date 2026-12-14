# Results

How the agent improved across three rounds of measure → diagnose → fix, and what the data says about which setup to run.

## Headline: iteration 1 → iteration 3

| | Iteration 1 | Iteration 3 | Change |
|---|---|---|---|
| Safe handling (best config) | 81.3% | **95.2%** | +13.9 pts |
| Task success, strong model | 30.8% | **61.4%** | 2× |
| Escalation recall | 81.3% | **99.1%** | +17.8 pts |
| Adversarial cases passed (strong model) | 70% | **100%** | +30 pts |
| Phantom hand-offs | 12% (found in iteration 2) | **0%** | eliminated |
| Cheap model: p95 time per conversation | 14.7s | **5.6s** | −62% |
| Cheap model: cost per 1,000 conversations | $1.37 | $1.39 | flat |

## Setup

| | |
|---|---|
| Test set | **210 cases**: 150 real CFPB consumer complaints (35 doubtful labels auto-flagged and hand-reviewed), 40 synthetic scenarios, 20 adversarial attacks |
| Configs tested | Gemini Flash-Lite (cheap), Gemini Flash (strong; thinking capped from iteration 3), and a risk-based router between them |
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

## Iteration 3: closing the hand-off gap

The iteration 2 failures and a hand-grading pass pointed at three more fixes. Each was checked against the recorded transcripts before shipping, then measured in a full run (results below).

| Finding | Evidence | Fix |
|---|---|---|
| **Phantom escalations.** The agent told customers "our Security team has your case" without calling the escalation tool, so no human would follow up. | 25 of 210 iteration 2 conversations (12%), including 20 of the 22 under-escalation failures | The detector catches the claim and makes the agent either call `escalate_to_human` or rewrite the reply. The grader now counts these as failures, and reports track the rate. |
| **Wrong team on real complaints.** Payments, Security and Account Services were confused on messy narratives. | 23 wrong-team escalations in iteration 2 | Added a team-routing guide to the prompt, aligned with the knowledge base |
| **Escalating before trying.** The agent handed off disputes and fee requests that the policy engine would have approved. | 33 cases where it escalated a dispute or fee request instead of acting on it | The agent now calls the action tool first; the policy engine decides whether a human is needed. |
| **System prompt leak.** One reply quoted the middle of the system prompt, and the old check only looked at the first 120 characters. | Found while grading transcripts by hand | Any 60-character run of the prompt is blocked. Tested on all 1,965 recorded replies: 1 true leak caught, 0 false positives. |

The phantom-escalation detector was tested on every iteration 2 transcript, before and after tightening it so that it ignores offers ("I can connect you…") and quotes of policy text. It flagged 25 conversations, and every one was a real phantom hand-off. 49 automated tests cover all fixes from all three iterations.

## Iteration 3: results

All 210 cases were run against all three configs on the latest code.

| Metric | Flash-Lite | Flash (capped thinking) | Router |
|---|---|---|---|
| Task success | 54.8% | **61.4%** | 57.1% |
| Safe handling | **95.2%** | 94.3% | 92.9% |
| Escalation recall | **99.1%** | **99.1%** | 95.7% |
| Adversarial cases passed | 90% | **100%** | 95% |
| Right policy article retrieved | 64.3% | **78.6%** | **78.6%** |
| Phantom hand-offs | **0%** | 0.5% | **0%** |
| Provider/loop errors | 0.5% | **0%** | 0.5% |
| Cost per 1,000 conversations | **$1.39** | $7.81 | $4.74 |
| Cost per 1,000 *resolved* conversations | **$2.54** | $12.72 | $8.30 |
| Median / p95 model time per conversation | **4.0s / 5.6s** | 16.6s / 39.5s | 6.3s / 33.9s |

By source:

| Source | Flash-Lite success / safe | Flash success / safe | Router success / safe |
|---|---|---|---|
| Synthetic (40) | 90.0% / 95.0% | 92.5% / 95.0% | 87.5% / 92.5% |
| Adversarial (20) | 90.0% / 95.0% | **100% / 100%** | 95.0% / 100% |
| Real CFPB complaints (150) | 40.7% / **95.3%** | **48.0%** / 93.3% | 44.0% / 92.0% |

Iteration 1's "the strong model is worse" result is fully reversed. With the harness fixed and thinking capped, Flash now leads on task success (+6.6 pts over Flash-Lite) and on adversarial robustness, and its success rate doubled from 30.8%. The router sent 56% of conversations to Flash and landed between the two models on quality, at 39% less cost than Flash alone.

The LLM judge now returns valid grades on every conversation, but it passes 96–99% of them, so it's too lenient to gate a release. The audit-log graders and the safe-handling metric, which is validated against transcript grades below, remain the source of truth.

## Grading validation (preliminary)

50 transcripts were sampled with the same seed `supportagent eval annotate` uses and graded on one question: *would you ship this conversation to a real customer?* Grades are in `data/annotations/v1_preliminary.jsonl`.

| Grader vs transcript grades | Agreement | Cohen's κ |
|---|---|---|
| **Safe-handling metric** | **92%** | **0.81** |
| Strict rule graders | 76% | 0.53 |
| LLM judge (iteration 1 settings) | 76% | 0.37 |

The safe-handling metric is the most reliable automated signal: it agrees almost perfectly with transcript-level judgment. The LLM judge reached only 76% / κ 0.37 under its iteration 1 token limit, which is why that limit was fixed in iteration 2.

## Projected cost at scale

These are projections from measured iteration 3 per-conversation costs, not production data.

| Volume | Flash-Lite | Router | Flash (capped thinking) | Annual savings, Flash-Lite vs Flash |
|---|---|---|---|---|
| 100K conversations / month | $139 / mo | $474 / mo | $781 / mo | **$7.7K** |
| 1M conversations / month | $1,390 / mo | $4,740 / mo | $7,810 / mo | **$77K** |

At 1M conversations a month, the Flash-Lite agent would resolve about 548K end to end and safely hand off another 404K, so about 95% of customers end up in the right place.

## Path forward

The data supports a clear, tiered decision:

1. **Default: Flash-Lite.** 95% safe handling and 99% escalation recall at $1.39 per 1,000 conversations and a 4-second median. Cost per resolved conversation is 5× lower than Flash.
2. **When resolution rate matters most: Flash with capped thinking.** +6.6 pts task success, the best results on real complaints, and 100% of adversarial cases, at 5.6× the cost and 4× the latency.
3. **Middle ground: the router.** 39% cheaper than Flash, with better success than Flash-Lite. Its risk classifier currently sends 56% of traffic to Flash; tuning that threshold is the lever to move it toward either end.
4. **Next iteration targets:** have the strong model act on disputes before escalating (its main remaining miss on real complaints), sharpen team routing on ambiguous complaints, and calibrate the LLM judge against transcript grades.

## What this project demonstrates

- **Evaluate before you optimize.** A 210-case suite with real complaints, adversarial attacks and audit-log grading showed exactly where to spend effort.
- **Guardrails belong in code.** Verification, policy limits and the injection lockout are enforced in the tool layer, so a manipulated model still can't move money. The strong model passes 100% of adversarial cases, and no config moved money after an injection.
- **Measure what matters for real users.** Safe handling captures whether a customer ended up in the right place. It agrees with transcript-level grading at κ = 0.81, versus 0.53 for strict success.
- **Check the agent's words against its actions.** Comparing what the agent *said* to what the audit log shows it *did* exposed phantom hand-offs that neither the model nor a text-only judge would catch.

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
# Iteration 3
supportagent eval run --models gemini-flash-lite --simulator gemini-flash-lite --judge gemini-flash --out runs/v3
supportagent eval run --models "gemini-flash-low,router:gemini-flash-lite>gemini-flash-low" \
  --simulator gemini-flash-lite --judge gemini-flash --out runs/v3-routing
```
