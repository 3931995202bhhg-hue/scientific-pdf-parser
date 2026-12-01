"""Deterministic evidence retrieval (BM25) so a downstream agent can answer a
question *with a page/bbox citation* without re-reading the whole PDF.

No model is called here; this is a pure ranking step over the parsed
paragraphs, which keeps the skill cheap and repeatable.
"""
from __future__ import annotations

import math
import re
from collections import Counter

TOKEN_RE = re.compile(r"[a-z0-9]+")
CJK_RE = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff]")
STOP = set("""a an the of to in for and or on with by from as at is are was were be been this that these those
we our it its their which such can may also than then there here into using used""".split())


def tokenize(text: str) -> list[str]:
    text = text.lower()
    toks = [t for t in TOKEN_RE.findall(text) if t not in STOP and len(t) > 1]
    cjk = CJK_RE.findall(text)
    toks += [cjk[i] + cjk[i + 1] for i in range(len(cjk) - 1)]
    return toks


class BM25:
    def __init__(self, docs: list[list[str]], k1: float = 1.4, b: float = 0.75):
        self.docs = docs
        self.k1, self.b = k1, b
        self.df: Counter = Counter()
        for d in docs:
            for t in set(d):
                self.df[t] += 1
        self.n = max(1, len(docs))
        self.avg = sum(len(d) for d in docs) / self.n if docs else 1.0
        self.tf = [Counter(d) for d in docs]

    def idf(self, term: str) -> float:
        df = self.df.get(term, 0)
        return math.log(1 + (self.n - df + 0.5) / (df + 0.5))

    def scores(self, query: str) -> list[float]:
        q = set(tokenize(query))
        if not q:
            return [0.0] * self.n
        out = []
        for i, tf in enumerate(self.tf):
            dl = len(self.docs[i]) or 1
            s = 0.0
            for term in q:
                f = tf.get(term, 0)
                if not f:
                    continue
                s += self.idf(term) * (f * (self.k1 + 1)) / (f + self.k1 * (1 - self.b + self.b * dl / self.avg))
            out.append(s)
        return out


def retrieve(paragraphs: list, questions: list[str], top_k: int = 6) -> dict:
    pool = [p for p in paragraphs if p.role == "body" and len(p.text) > 40]
    docs = [tokenize(p.text) for p in pool]
    bm = BM25(docs)
    out = {"method": "bm25-paragraph", "top_k": top_k, "questions": []}
    for q in questions:
        sc = bm.scores(q)
        ranked = sorted(range(len(pool)), key=lambda i: -sc[i])[:top_k]
        hits = []
        for i in ranked:
            if sc[i] <= 0:
                continue
            p = pool[i]
            hits.append(
                {
                    "paragraph_id": p.pid,
                    "page": p.page_start,
                    "bbox": [round(v, 2) for v in p.bbox],
                    "score": round(sc[i], 3),
                    "text": p.text if len(p.text) <= 1200 else p.text[:1200] + "…",
                }
            )
        out["questions"].append({"question": q, "passages": hits})
    return out
