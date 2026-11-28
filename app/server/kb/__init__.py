"""知识库层：把候选人的 Markdown 资料变成可检索、可引用的片段。"""

from .chunker import Chunk, chunk_markdown
from .store import AgentKB, SourceDoc

__all__ = ["Chunk", "chunk_markdown", "AgentKB", "SourceDoc"]
