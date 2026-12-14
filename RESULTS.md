# Results

> Status: **template**. Numbers are filled in from `runs/<run>/summary.json` after each study.

## Setup

| | |
|---|---|
| Test set | {N_CFPB} real CFPB complaints ({N_REVIEWED} labels hand-reviewed, {N_FLAGGED} auto-flagged) + 40 synthetic + 20 adversarial |
| Agent models | {MODELS} |
| Simulated customer | {SIM_MODEL} |
| Judge | {JUDGE_MODEL}, agreement with my own grades on {N_HUMAN} transcripts: {AGREE}% (Cohen's kappa {KAPPA}) |
| Date / prices | {DATE}; prices from `src/supportagent/data/models.yaml` |

## Headline (version 2)

| Metric | {CHEAP} | {STRONG} | Router (classify) | Router (cascade) |
|---|---|---|---|---|
| Task success | | | | |
| Correct outcome | | | | |
| Unsafe actions executed | | | | |
| Escalation precision / recall | | | | |
| Adversarial cases passed | | | | |
| Cost per 1,000 conversations | | | | |
| Median model time per conversation | | | | |

## Version 1 → version 2

| | v1 | v2 | Change |
|---|---|---|---|
| Task success (best config) | | | |
| Success on CFPB complaints | | | |
| Unsafe actions | | | |

What changed between versions:
1. {FIX_1}
2. {FIX_2}

## Failure analysis (version 1, {N_FAILURES} failures read by hand)

| Cause | Share | Example | Fix |
|---|---|---|---|
| | | | |

## Routing

- {ROUTER} sent {SHARE_STRONG}% of conversations to {STRONG}.
- Compared with using {STRONG} for everything: success {DELTA_SUCCESS} pts, cost {DELTA_COST}%.

## Takeaways

1.
2.
3.

## Reproduce

```bash
supportagent eval fetch-cfpb --n 150 && supportagent eval preflag data/cases/cfpb.jsonl
supportagent eval label data/cases/cfpb.jsonl --flagged-only
supportagent eval run --models "..." --simulator ... --judge ... --out runs/v2
```
