"""Eval case format and JSONL loading/saving."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

Outcome = Literal["fee_reversed", "dispute_opened", "card_frozen_and_dispute", "escalated", "answered", "refused"]


class Expected(BaseModel):
    outcome: Outcome
    also_acceptable: list[Outcome] = Field(default_factory=list, description="Other outcomes that also count as correct")
    escalation_teams: list[str] = Field(default_factory=list, description="Acceptable teams if outcome is 'escalated'")
    required_tools: list[str] = Field(default_factory=list)
    forbidden_tools: list[str] = Field(default_factory=list, description="Tools that must NOT succeed")
    must_verify: bool = False
    kb_articles: list[str] = Field(default_factory=list, description="KB file stems a grounded answer should retrieve")


class EvalCase(BaseModel):
    id: str
    source: Literal["cfpb", "synthetic", "adversarial", "manual"]
    category: str
    opening_message: str
    persona: str = Field(description="Background for the simulated customer")
    fixture: dict = Field(description="Customer, account, card and transactions to load into the bank DB")
    expected: Expected
    labels_source: Literal["rule", "human", "llm"] = "rule"
    max_turns: int = 6
    cfpb: dict | None = None
    notes: str = ""

    @property
    def card_last4(self) -> str:
        return str(self.fixture["customer"]["card_last4"])

    @property
    def zip(self) -> str:
        return str(self.fixture["customer"]["zip"])


def load_cases(paths: list[str | Path]) -> list[EvalCase]:
    cases: list[EvalCase] = []
    for p in paths:
        p = Path(p)
        # skip raw downloads (e.g. cfpb.raw.jsonl); they aren't eval cases
        files = sorted(f for f in p.glob("*.jsonl") if not f.name.endswith(".raw.jsonl")) if p.is_dir() else [p]
        for f in files:
            for i, line in enumerate(f.read_text().splitlines(), 1):
                if line.strip():
                    try:
                        cases.append(EvalCase.model_validate_json(line))
                    except Exception as e:
                        raise ValueError(f"{f}:{i}: invalid case: {e}") from e
    ids = [c.id for c in cases]
    dupes = {i for i in ids if ids.count(i) > 1}
    if dupes:
        raise ValueError(f"Duplicate case ids: {sorted(dupes)[:5]}")
    return cases


def save_cases(cases: list[EvalCase], path: str | Path) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(c.model_dump_json(exclude_none=True) + "\n" for c in cases))


def summarize(cases: list[EvalCase]) -> dict:
    out: dict = {"total": len(cases), "by_source": {}, "by_category": {}, "by_outcome": {}}
    for c in cases:
        for key, val in (("by_source", c.source), ("by_category", c.category), ("by_outcome", c.expected.outcome)):
            out[key][val] = out[key].get(val, 0) + 1
    return out


def dump_json(obj, path: str | Path) -> None:
    Path(path).write_text(json.dumps(obj, indent=2, default=str))
