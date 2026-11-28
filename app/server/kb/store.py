"""一位候选人的知识库：sources/ 目录下的 Markdown 文件 → 片段 → BM25。

文件改了会按指纹（文件名 + 修改时间 + 大小）自动重建，所以主人模式保存后、或手工改文件后都立即生效。
"""

from __future__ import annotations

import threading
from dataclasses import dataclass
from pathlib import Path

from .bm25 import BM25, Hit
from .chunker import Chunk, chunk_markdown
from .tokenizer import tokenize

SUPPORTED = {".md", ".markdown", ".txt"}


@dataclass
class SourceDoc:
    id: str
    filename: str
    title: str
    text: str


@dataclass
class SearchHit:
    chunk: Chunk
    score: float
    matched: int


class AgentKB:
    def __init__(self, sources_dir: Path):
        self.dir = Path(sources_dir)
        self._lock = threading.RLock()
        self._fingerprint: tuple | None = None
        self.docs: list[SourceDoc] = []
        self.chunks: list[Chunk] = []
        self.by_id: dict[str, Chunk] = {}
        self.bm25 = BM25()

    # ---------- 加载 ----------
    def _current_fingerprint(self) -> tuple:
        if not self.dir.exists():
            return ()
        return tuple(
            (p.name, p.stat().st_mtime_ns, p.stat().st_size)
            for p in sorted(self.dir.iterdir())
            if p.is_file() and p.suffix.lower() in SUPPORTED
        )

    def ensure(self) -> None:
        fp = self._current_fingerprint()
        if fp == self._fingerprint:
            return
        with self._lock:
            if fp == self._fingerprint:
                return
            self._load(fp)

    def reload(self) -> None:
        with self._lock:
            self._load(self._current_fingerprint())

    def _load(self, fp: tuple) -> None:
        docs, chunks = [], []
        for p in sorted(self.dir.glob("*")) if self.dir.exists() else []:
            if not p.is_file() or p.suffix.lower() not in SUPPORTED:
                continue
            text = p.read_text(encoding="utf-8", errors="replace").strip()
            if not text:
                continue
            title, pieces = chunk_markdown(text, p.stem)
            docs.append(SourceDoc(id=p.stem, filename=p.name, title=title, text=text))
            chunks.extend(pieces)
        self.docs, self.chunks = docs, chunks
        self.by_id = {c.id: c for c in chunks}
        self.bm25.build(
            {c.id: tokenize(f"{c.title}\n{c.section}\n{c.text}") for c in chunks},
            {c.id: tokenize(f"{c.title}\n{c.section}") for c in chunks},
        )
        self._fingerprint = fp

    # ---------- 检索 ----------
    def search(self, query: str, k: int = 6) -> list[SearchHit]:
        self.ensure()
        tokens = tokenize(query)
        hits: list[SearchHit] = []
        for h in self.bm25.search(tokens, top_k=k):
            c = self.by_id.get(h.id)
            if c:
                hits.append(SearchHit(chunk=c, score=h.score, matched=h.matched))
        return hits

    def read_document(self, ref: str) -> list[Chunk]:
        """按文件名、标题或标题的一部分取整份文档的片段。"""
        self.ensure()
        ref = (ref or "").strip()
        if not ref:
            return []
        docs = self.docs
        doc = next((d for d in docs if ref == d.id or ref == d.filename or ref == d.title), None)
        if doc is None:
            lowered = ref.lower()
            cands = [d for d in docs if lowered in d.title.lower() or lowered in d.id.lower()]
            if len(cands) > 1:
                exact = [d for d in cands if d.title.lower() == lowered]
                cands = exact or cands
            doc = cands[0] if cands else None
        if doc is None:
            return []
        return [c for c in self.chunks if c.doc == doc.id]

    # ---------- 目录与统计 ----------
    def outline(self) -> list[dict]:
        self.ensure()
        out = []
        for d in self.docs:
            sections: list[str] = []
            for c in self.chunks:
                if c.doc == d.id and c.section and c.section not in sections:
                    sections.append(c.section)
            out.append({"doc": d.id, "title": d.title, "sections": sections})
        return out

    def stats(self) -> dict:
        self.ensure()
        return {
            "docs": len(self.docs),
            "chunks": len(self.chunks),
            "chars": sum(len(c.text) for c in self.chunks),
        }
