"""把一份 Markdown 资料切成可引用的片段：先按标题分区，再把同一区里的小块打包到上限以内。

规则：
- 第一个一级标题作为文档标题，之后的标题层级组成「区」，例如「工作经历 › 2023.03 – 至今 云枢科技」。
- 一个空行分隔的块里只要有列表项，整块算一个单元（引导行 + 它的列表），不会把两段经历切进同一个片段。
- 超过上限的单元按句子再切。
"""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass

HEADING = re.compile(r"^(#{1,6})\s+(.+?)\s*#*\s*$")
BULLET = re.compile(r"^\s*(?:[-*•·]|\d{1,2}[.、)）]|[（(]\d{1,2}[)）])\s*(.*)$")
SENT_SPLIT = re.compile(r"(?<=[。！？!?；;])")


@dataclass
class Chunk:
    id: str
    doc: str       # 来源文件名（不含扩展名），稳定可读
    title: str     # 文档标题
    section: str   # 标题路径
    text: str
    seq: int

    def to_dict(self) -> dict:
        return asdict(self)

    @property
    def label(self) -> str:
        return f"{self.title} › {self.section}" if self.section else self.title


def _split_long(text: str, max_chars: int) -> list[str]:
    parts, buf = [], ""
    for sent in SENT_SPLIT.split(text):
        if not sent:
            continue
        if len(buf) + len(sent) <= max_chars:
            buf += sent
            continue
        if buf:
            parts.append(buf)
        while len(sent) > max_chars:
            parts.append(sent[:max_chars])
            sent = sent[max_chars:]
        buf = sent
    if buf:
        parts.append(buf)
    return parts


def chunk_markdown(text: str, doc: str, max_chars: int = 320) -> tuple[str, list[Chunk]]:
    text = text.replace("\r\n", "\n").replace("\r", "\n").replace("\u3000", " ")
    title, title_seen = doc, False
    stack: dict[int, str] = {}
    section = ""
    units: list[tuple[str, str]] = []
    block: list[str] = []
    block_has_bullet = False

    def flush_block() -> None:
        nonlocal block, block_has_bullet
        if not block:
            return
        if block_has_bullet:
            units.append((section, "\n".join(block).strip()))
        else:
            units.extend((section, ln.strip()) for ln in block if ln.strip())
        block, block_has_bullet = [], False

    for raw in text.split("\n"):
        line = raw.rstrip()
        if not line.strip():
            flush_block()
            continue
        m = HEADING.match(line)
        if m:
            flush_block()
            level, htext = len(m.group(1)), m.group(2).strip()
            if level == 1 and not title_seen:
                title, title_seen = htext, True
                stack = {}
            else:
                stack[level] = htext
                for lv in [l for l in stack if l > level]:
                    del stack[lv]
            section = " › ".join(stack[l] for l in sorted(stack))
            continue
        bm = BULLET.match(line)
        if bm:
            block_has_bullet = True
            block.append(bm.group(1).strip())
        else:
            block.append(line.strip())
    flush_block()

    chunks: list[Chunk] = []
    buf, buf_sec = "", section

    def emit(text: str, sec: str) -> None:
        chunks.append(Chunk(id=f"{doc}#{len(chunks) + 1}", doc=doc, title=title, section=sec, text=text.strip(), seq=len(chunks) + 1))

    for sec, unit in units:
        if buf and (sec != buf_sec or len(buf) + len(unit) + 1 > max_chars):
            emit(buf, buf_sec)
            buf = ""
        if not buf:
            buf_sec = sec
        if len(unit) > max_chars:
            if buf:
                emit(buf, buf_sec)
                buf = ""
            for part in _split_long(unit, max_chars):
                emit(part, sec)
            continue
        buf = unit if not buf else f"{buf}\n{unit}"
    if buf:
        emit(buf, buf_sec)
    return title, chunks
