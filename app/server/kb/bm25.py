"""极简 BM25（Okapi）。每个候选人的知识库只有几十到几百个片段，内存倒排足够。

在标准 BM25 上加了一条：查询词命中片段所在标题时加权。简历类问题（「带过团队吗」「英语怎么样」）
经常只和标题对得上，正文换了一种说法，这一条能把它们捞上来。
"""

from __future__ import annotations

import math
from collections import Counter, defaultdict
from dataclasses import dataclass


@dataclass
class Hit:
    id: str
    score: float
    matched: int  # 命中的查询词个数，用来判断相关性是否太低


class BM25:
    def __init__(self, k1: float = 1.5, b: float = 0.55, heading_boost: float = 0.8):
        self.k1, self.b, self.heading_boost = k1, b, heading_boost
        self.postings: dict[str, dict[str, int]] = defaultdict(dict)
        self.len: dict[str, int] = {}
        self.headings: dict[str, set[str]] = {}
        self.avgdl = 0.0
        self.n = 0

    def build(self, docs: dict[str, list[str]], headings: dict[str, list[str]] | None = None) -> None:
        self.postings = defaultdict(dict)
        self.len, self.headings = {}, {}
        for cid, tokens in docs.items():
            self.len[cid] = max(len(tokens), 1)
            for t, f in Counter(tokens).items():
                self.postings[t][cid] = f
        for cid, tokens in (headings or {}).items():
            self.headings[cid] = {t for t in tokens if len(t) >= 2}
        self.n = len(docs)
        self.avgdl = (sum(self.len.values()) / self.n) if self.n else 0.0

    def search(self, tokens: list[str], top_k: int = 6) -> list[Hit]:
        if not self.n or not tokens:
            return []
        scores: dict[str, float] = defaultdict(float)
        matched: dict[str, set[str]] = defaultdict(set)
        terms = set(tokens)
        for t in terms:
            postings = self.postings.get(t)
            if not postings:
                continue
            idf = math.log(1 + (self.n - len(postings) + 0.5) / (len(postings) + 0.5))
            for cid, f in postings.items():
                denom = f + self.k1 * (1 - self.b + self.b * self.len[cid] / self.avgdl)
                scores[cid] += idf * f * (self.k1 + 1) / denom
                matched[cid].add(t)
        for cid in scores:
            in_heading = len(terms & self.headings.get(cid, set()))
            if in_heading:
                scores[cid] *= 1 + self.heading_boost * min(in_heading, 2)
        ranked = sorted(scores.items(), key=lambda kv: kv[1], reverse=True)[:top_k]
        return [Hit(id=cid, score=round(s, 4), matched=len(matched[cid])) for cid, s in ranked]
