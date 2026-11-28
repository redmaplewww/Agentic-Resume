"""中文友好的分词：jieba 词 + 相邻汉字二元组 + 英文/数字词。

二元组是为了兜住人名、公司名这类分词器切不开的词；BM25 的 IDF 会自动压低常见二元组的权重。
"""

from __future__ import annotations

import logging
import re

import jieba

jieba.setLogLevel(logging.ERROR)

_CJK_RUN = re.compile(r"[\u4e00-\u9fff\u3400-\u4dbf]+|[^\u4e00-\u9fff\u3400-\u4dbf\s]+")
_LATIN = re.compile(r"[a-z0-9][a-z0-9_+#.\-]*")
_IS_CJK = re.compile(r"[\u4e00-\u9fff\u3400-\u4dbf]")

STOPWORDS = {
    "的", "了", "是", "在", "和", "与", "有", "等", "及", "或", "及", "对", "把", "被", "让",
    "吗", "呢", "啊", "呀", "吧", "么", "什", "怎么", "什么", "哪些", "哪个", "如何", "为什么",
    "他", "她", "你", "我", "们", "这", "那", "都", "也", "还", "又", "就", "会", "能", "要",
    "the", "a", "an", "of", "and", "or", "to", "in", "is", "are", "for", "on", "with",
}

_initialized = False


def ensure_ready() -> None:
    """jieba 首次加载要 1 秒左右，服务启动时在后台线程里先加载好。"""
    global _initialized
    if not _initialized:
        jieba.initialize()
        _initialized = True


def tokenize(text: str) -> list[str]:
    tokens: list[str] = []
    for m in _CJK_RUN.finditer(text.lower()):
        seg = m.group(0)
        if _IS_CJK.match(seg[0]):
            for w in jieba.lcut_for_search(seg):
                if w.strip() and w not in STOPWORDS:
                    tokens.append(w)
            tokens.extend(seg[i:i + 2] for i in range(len(seg) - 1))
        else:
            tokens.extend(w for w in _LATIN.findall(seg) if w not in STOPWORDS)
    return tokens
