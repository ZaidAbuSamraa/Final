"""Knowledge retrieval over FAQs, policies and product records (bilingual BM25).

Each article is indexed in both languages plus its tags. The query is the customer's message plus the
short English search queries the classifier produced (query expansion that bridges Arabic messages and
dialect). Two numbers come back per article:

- score: BM25, used for ranking;
- coverage: the share of the query's known terms (IDF-weighted) that the article contains. This is the
  "does the knowledge base answer this?" signal compared with MIN_KNOWLEDGE_SCORE by the router.
"""
from __future__ import annotations

import math
from collections import Counter
from dataclasses import dataclass

from sqlalchemy import select

from . import db
from .models import KBArticle
from .textutil import tokenize

K1, B = 1.4, 0.75


@dataclass
class Hit:
    id: str
    kind: str
    title_en: str
    title_ar: str
    score: float
    coverage: float

    def as_dict(self) -> dict:
        return {"id": self.id, "kind": self.kind, "title_en": self.title_en, "title_ar": self.title_ar,
                "score": round(self.score, 3), "coverage": round(self.coverage, 3)}


class KnowledgeIndex:
    def __init__(self, articles: list[KBArticle]):
        self.articles = {a.id: a for a in articles}
        self.docs: dict[str, Counter[str]] = {}
        for a in articles:
            tags = " ".join(a.tags or [])
            text = " ".join([a.title_en, a.title_ar, a.body_en, a.body_ar, tags, tags])
            self.docs[a.id] = Counter(tokenize(text))
        self.avg_len = (sum(sum(c.values()) for c in self.docs.values()) / len(self.docs)) if self.docs else 1.0
        df: Counter[str] = Counter()
        for c in self.docs.values():
            df.update(c.keys())
        n = len(self.docs)
        self.idf = {t: math.log(1 + (n - f + 0.5) / (f + 0.5)) for t, f in df.items()}

    def search(self, texts: list[str], k: int = 3, primary: int | None = None) -> list[Hit]:
        """Rank articles by BM25 over the tokens of all `texts`.

        `coverage` (used by the escalation policy) only looks at the first `primary` texts, i.e. the customer's
        own words and the products they named. Auxiliary search queries (e.g. an English query written by the
        model, or an intent label) improve ranking but must not make an unrelated question look answerable.
        """
        q_terms: set[str] = set()
        for t in texts:
            q_terms.update(tokenize(t))
        own_terms: set[str] = set()
        for t in texts[:primary or len(texts)]:
            own_terms.update(tokenize(t))
        known = [t for t in q_terms if t in self.idf]
        own_known = [t for t in own_terms if t in self.idf]
        total_idf = sum(self.idf[t] for t in own_known) or 1.0
        hits: list[Hit] = []
        for doc_id, counts in self.docs.items():
            length = sum(counts.values())
            score = 0.0
            matched_idf = 0.0
            for t in known:
                tf = counts.get(t, 0)
                if not tf:
                    continue
                idf = self.idf[t]
                if t in own_terms:
                    matched_idf += idf
                score += idf * tf * (K1 + 1) / (tf + K1 * (1 - B + B * length / self.avg_len))
            if score > 0:
                a = self.articles[doc_id]
                hits.append(Hit(doc_id, a.kind, a.title_en, a.title_ar, score, matched_idf / total_idf))
        hits.sort(key=lambda h: (-h.score, h.id))
        return hits[:k]


_index: KnowledgeIndex | None = None


def get_index() -> KnowledgeIndex:
    global _index
    if _index is None:
        with db.SessionLocal() as s:
            _index = KnowledgeIndex(list(s.scalars(select(KBArticle))))
    return _index


def invalidate_index() -> None:
    global _index
    _index = None


def articles_by_id(ids: list[str]) -> list[KBArticle]:
    idx = get_index()
    return [idx.articles[i] for i in ids if i in idx.articles]
