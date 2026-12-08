"""Runbook lookup: keyword scoring over markdown runbooks.

Each runbook starts with `# Title` and a `keywords:` line. Scoring per query token:
+3 keyword match, +2 title match, +1 body match. Simple, explainable, and good enough for ~10 documents;
embeddings would be the next step for a larger corpus.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

from opsagent.tools.base import ToolError

DESCRIPTION = (
    "Find the most relevant operational runbook for a problem description "
    "(e.g. 'database connection pool exhausted'). Returns the runbook title and full text."
)

PARAMETERS = {
    "type": "object",
    "properties": {"topic": {"type": "string", "description": "Problem or symptom to look up."}},
    "required": ["topic"],
}

_STOPWORDS = frozenset(
    "a an the and or of to in on for is are was were be it its this that with how do does did i we our you "
    "what which who why when should can could would please me my fix fixing steps step runbook runbooks "
    "procedure about there any have has show tell".split()
)
_TOKEN = re.compile(r"[a-z0-9_]+")


def tokenize(text: str) -> list[str]:
    return [t for t in _TOKEN.findall(text.lower()) if t not in _STOPWORDS]


@dataclass(frozen=True)
class Runbook:
    id: str
    title: str
    keywords: frozenset[str]
    title_tokens: frozenset[str]
    body_tokens: frozenset[str]
    text: str


@lru_cache(maxsize=8)
def load_runbooks(runbook_dir: Path) -> tuple[Runbook, ...]:
    books = []
    for path in sorted(Path(runbook_dir).glob("*.md")):
        text = path.read_text(encoding="utf-8")
        title = next((ln[2:].strip() for ln in text.splitlines() if ln.startswith("# ")), path.stem)
        kw_line = next((ln for ln in text.splitlines() if ln.lower().startswith("keywords:")), "keywords:")
        keywords = frozenset(k.strip().lower() for k in kw_line.split(":", 1)[1].split(",") if k.strip())
        books.append(
            Runbook(path.stem, title, keywords, frozenset(tokenize(title)), frozenset(tokenize(text)), text)
        )
    return tuple(books)


def score(book: Runbook, tokens: list[str]) -> int:
    total = 0
    for t in tokens:
        if t in book.keywords:
            total += 3
        if t in book.title_tokens:
            total += 2
        if t in book.body_tokens:
            total += 1
    return total


def lookup_runbook(runbook_dir: Path, topic: str) -> dict[str, Any]:
    tokens = tokenize(topic)
    if not tokens:
        raise ToolError("topic has no searchable words")
    ranked = sorted(((score(b, tokens), b) for b in load_runbooks(Path(runbook_dir))), key=lambda x: (-x[0], x[1].id))
    ranked = [(s, b) for s, b in ranked if s > 0]
    if not ranked:
        return {"match": None, "alternatives": []}
    best_score, best = ranked[0]
    return {
        "match": {"id": best.id, "title": best.title, "score": best_score, "text": best.text},
        "alternatives": [{"id": b.id, "title": b.title, "score": s} for s, b in ranked[1:3]],
    }
