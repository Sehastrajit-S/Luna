"""Memory recall eval: does the right memory come back for a question?

Stores the facts in memory_recall_cases.json in a throwaway database, asks each
question, and scores recall: the share of expected facts that come back in the
top `memory_retrieval_count` memories. Expired facts must never come back.

    python -m tests.evals.memory_recall           # stand-in embeddings, no model needed
    python -m tests.evals.memory_recall --real    # the configured embedding model (uses Ollama)

The unit test tests/tools/test_memory_recall.py runs the stand-in version on
every test run.
"""
from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import math
import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from unittest import mock

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

CASES = Path(__file__).with_name("memory_recall_cases.json")
DIMS = 512


def _stem(word: str) -> str:
    if len(word) > 4 and word.endswith("ies"):
        return word[:-3] + "y"
    if len(word) > 3 and word.endswith("s") and not word.endswith("ss"):
        return word[:-1]
    return word


def stand_in_embedding(text: str) -> list[float]:
    """Bag of stemmed words hashed into a vector: shared words, not meaning.

    Deliberately weaker than a real model (no synonyms), so it tests the recall
    pipeline rather than the embedding model.
    """
    vec = [0.0] * DIMS
    for word in re.findall(r"[a-z0-9]+", text.lower()):
        if len(word) < 3 and not word.isdigit():
            continue
        slot = int(hashlib.md5(_stem(word).encode()).hexdigest(), 16) % DIMS
        vec[slot] += 1.0
    return vec if any(vec) else [1e-6] * DIMS


class MemoryCollection:
    """In-memory stand-in for the Chroma collection (cosine distance)."""

    def __init__(self) -> None:
        self.rows: dict[str, tuple[list[float], str, dict]] = {}

    def count(self) -> int:
        return len(self.rows)

    def upsert(self, ids, embeddings, documents, metadatas) -> None:
        for i, e, d, m in zip(ids, embeddings, documents, metadatas):
            self.rows[i] = (e, d, m)

    def delete(self, ids) -> None:
        for i in ids:
            self.rows.pop(i, None)

    def get(self, include=None):
        ids = list(self.rows)
        return {"ids": ids, "documents": [self.rows[i][1] for i in ids], "metadatas": [self.rows[i][2] for i in ids]}

    def query(self, query_embeddings, n_results, where=None, include=None):
        q = query_embeddings[0]
        qn = math.sqrt(sum(a * a for a in q)) or 1.0

        def ok(meta):
            clauses = (where or {}).get("$and", [where] if where else [])
            return all(meta.get(k) == v for c in clauses for k, v in c.items())

        def dist(e):
            en = math.sqrt(sum(a * a for a in e)) or 1.0
            return 1 - sum(a * b for a, b in zip(q, e)) / (qn * en)

        hits = sorted((dist(e), i, d, m) for i, (e, d, m) in self.rows.items() if ok(m))[:n_results]
        return {"ids": [[h[1] for h in hits]], "documents": [[h[2] for h in hits]],
                "metadatas": [[h[3] for h in hits]], "distances": [[h[0] for h in hits]]}


@dataclass
class Report:
    recall: float
    found: int
    expected: int
    leaks: list[str] = field(default_factory=list)          # expired facts that came back
    misses: list[tuple[str, list[str]]] = field(default_factory=list)


async def run(embed=None, *, keyword: bool = True, links: bool = True, n: int | None = None) -> Report:
    from server.models.database import Base, Fact
    from server.services.memory_manager import MemoryManager

    cases = json.loads(CASES.read_text(encoding="utf-8"))
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    db = sessionmaker(bind=engine)()
    collection = MemoryCollection()

    async def default_embed(text):
        return stand_in_embedding(text)

    memory = MemoryManager(db)
    memory._get_collection = lambda: collection
    memory._embed = embed or default_embed
    if not keyword:
        memory._keyword_hits = lambda query: {}
    if not links:
        memory._linked_facts = lambda fact_id, now_dt: []

    now = datetime.utcnow()
    text_of: dict[str, str] = {}
    with mock.patch.object(MemoryManager, "_bg_llm_contradiction_check", new=mock.AsyncMock()):
        for key, spec in cases["facts"].items():
            fact_id = await memory.store_fact(spec["text"], spec["category"],
                                              expires_in_days=spec.get("expires_in_days"))
            fact = db.get(Fact, fact_id)
            fact.created_at = fact.updated_at = now - timedelta(days=spec.get("age_days", 0))
            text_of[key] = spec["text"]
    # Expired after the last save: nothing has had a chance to clean them up yet.
    for key, spec in cases["facts"].items():
        if spec.get("expired"):
            db.query(Fact).filter(Fact.content == spec["text"]).update({"expires_at": now - timedelta(hours=1)})
    db.commit()

    found = expected = 0
    leaks, misses = [], []
    for case in cases["questions"]:
        got = await memory.retrieve_relevant(case["q"], n=n)
        returned = set(got["short_term"]) | set(got["long_term"])
        hit = [k for k in case["expect"] if text_of[k] in returned]
        found += len(hit)
        expected += len(case["expect"])
        if len(hit) < len(case["expect"]):
            misses.append((case["q"], [k for k in case["expect"] if k not in hit]))
        leaks += [f"{case['q']} -> {k}" for k in case.get("never", []) if text_of[k] in returned]
    db.close()
    return Report(found / expected if expected else 1.0, found, expected, leaks, misses)


def _print(label: str, r: Report) -> None:
    print(f"{label:<28} recall {r.recall:.0%} ({r.found}/{r.expected})  expired leaks: {len(r.leaks)}")
    for q, keys in r.misses:
        print(f"    missed {', '.join(keys)}  <- {q!r}")
    for leak in r.leaks:
        print(f"    LEAK {leak}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--real", action="store_true", help="use the configured embedding model")
    args = parser.parse_args()
    embed = None
    if args.real:
        from server.services.llm import ollama
        embed = ollama.embed
    _print("meaning only", asyncio.run(run(embed, keyword=False, links=False)))
    _print("meaning + keywords", asyncio.run(run(embed, links=False)))
    _print("meaning + keywords + links", asyncio.run(run(embed)))


if __name__ == "__main__":
    main()
