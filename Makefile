.PHONY: install test demo serve eval-offline cfpb eval-claude eval-full report

install:            ## install with all providers + dev tools
	pip install -e ".[dev]"

test:               ## unit + end-to-end tests (offline)
	pytest

demo:               ## chat in the terminal with the offline mock model
	supportagent chat --model mock

serve:              ## web UI at http://127.0.0.1:8000
	supportagent serve

eval-offline:       ## full eval with the offline mock (no API keys)
	supportagent eval run --models mock --judge mock

cfpb:               ## download 150 real CFPB complaints and build eval cases
	supportagent eval fetch-cfpb --n 150

eval-claude:        ## Claude Haiku vs Sonnet vs router, Claude as simulator + judge
	supportagent eval run --models "claude-haiku,claude-sonnet,router:claude-haiku>claude-sonnet,router-cascade:claude-haiku>claude-sonnet" --simulator claude-haiku --judge claude-sonnet --concurrency 4

eval-full:          ## cross-provider comparison
	supportagent eval run --models "claude-haiku,claude-sonnet,gpt-mini,gpt-strong,router:claude-haiku>claude-sonnet" --simulator claude-haiku --judge claude-sonnet --concurrency 4
