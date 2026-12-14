"""Knowledge base search (retrieval for grounded answers).

Articles are Markdown files split into sections by heading. Search uses BM25,
which needs no API key or vector database and is easy to inspect. Swap in an
embedding index later if you want; the `search` interface stays the same.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from rank_bm25 import BM25Okapi

from .config import KB_DIR

_TOKEN = re.compile(r"[a-z0-9$%]+")
_STOP = set("a an the to of and or for in on at is are be it this that with by as from can your you our we not".split())


def tokenize(text: str) -> list[str]:
    return [t for t in _TOKEN.findall(text.lower()) if t not in _STOP]


@dataclass(frozen=True)
class Chunk:
    id: str
    article: str
    section: str
    text: str


def load_chunks(kb_dir: Path = KB_DIR) -> list[Chunk]:
    chunks: list[Chunk] = []
    for path in sorted(kb_dir.glob("*.md")):
        lines = path.read_text().splitlines()
        title = lines[0].lstrip("# ").strip() if lines else path.stem
        section, buf, n = "Overview", [], 0

        def flush() -> None:
            nonlocal n
            body = "\n".join(buf).strip()
            if body:
                n += 1
                chunks.append(Chunk(id=f"{path.stem}#{n}", article=title, section=section, text=body))

        for line in lines[1:]:
            if line.startswith("## "):
                flush()
                section, buf = line[3:].strip(), []
            else:
                buf.append(line)
        flush()
    return chunks


class KnowledgeBase:
    def __init__(self, chunks: list[Chunk] | None = None):
        self.chunks = chunks or load_chunks()
        self._bm25 = BM25Okapi([tokenize(f"{c.article} {c.section} {c.text}") for c in self.chunks])

    def search(self, query: str, k: int = 3) -> list[dict]:
        scores = self._bm25.get_scores(tokenize(query))
        ranked = sorted(zip(scores, self.chunks), key=lambda x: x[0], reverse=True)[:k]
        return [
            {"id": c.id, "article": c.article, "section": c.section, "text": c.text, "score": round(float(s), 3)}
            for s, c in ranked if s > 0
        ]


@lru_cache
def default_kb() -> KnowledgeBase:
    return KnowledgeBase()
