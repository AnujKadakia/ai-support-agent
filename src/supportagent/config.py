"""Configuration: paths, policy rules, and the model catalogue."""
from __future__ import annotations

import os
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import yaml

PACKAGE_DIR = Path(__file__).resolve().parent
KB_DIR = PACKAGE_DIR / "kb_articles"
DATA_DIR = PACKAGE_DIR / "data"
STATIC_DIR = PACKAGE_DIR / "static"
_SRC_ROOT = PACKAGE_DIR.parent.parent
# Editable install / repo checkout: use the repo folder. Installed as a package: use the current folder.
REPO_ROOT = _SRC_ROOT if (_SRC_ROOT / "pyproject.toml").exists() else Path.cwd()
CASES_DIR = Path(os.environ.get("SUPPORTAGENT_CASES_DIR", REPO_ROOT / "data" / "cases"))
RUNS_DIR = Path(os.environ.get("SUPPORTAGENT_RUNS_DIR", REPO_ROOT / "runs"))

try:  # optional .env support
    from dotenv import load_dotenv

    load_dotenv(REPO_ROOT / ".env")
except Exception:  # pragma: no cover
    pass


@lru_cache
def policy() -> dict:
    return yaml.safe_load((DATA_DIR / "policy.yaml").read_text())


@dataclass(frozen=True)
class ModelSpec:
    name: str
    provider: str
    model: str
    input_per_mtok: float
    output_per_mtok: float
    tier: str
    base_url: str | None = None
    api_key_env: str | None = None
    reasoning_effort: str | None = None  # e.g. "low" to cap thinking on Gemini Flash / OpenAI reasoning models

    def cost(self, input_tokens: int, output_tokens: int) -> float:
        return (input_tokens * self.input_per_mtok + output_tokens * self.output_per_mtok) / 1_000_000


@lru_cache
def models() -> dict[str, ModelSpec]:
    raw = yaml.safe_load((DATA_DIR / "models.yaml").read_text())["models"]
    return {name: ModelSpec(name=name, **spec) for name, spec in raw.items()}


def model_spec(name: str) -> ModelSpec:
    catalogue = models()
    if name not in catalogue:
        raise KeyError(f"Unknown model '{name}'. Known: {', '.join(catalogue)}")
    return catalogue[name]
