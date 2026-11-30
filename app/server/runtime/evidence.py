"""实证提取：从候选人资料中识别可核验的外部佐证（GitHub 源码/PR、在线实例、公开演讲、压测报告、技术文章）。

把「可核验外部实证」和「本人自述」区分开，避免证据系统只反指回简历原文。
"""

from __future__ import annotations

import re
from urllib.parse import urlparse

MD_LINK_RE = re.compile(r"\[([^\]]{1,100})\]\((https?://[^\s)]+)\)")
BARE_URL_RE = re.compile(r"(?<![(\w])(https?://[^\s<>)\"']+)")

TYPE_LABELS = {
    "github": "源码",
    "pr": "PR",
    "demo": "实例",
    "talk": "演讲",
    "bench": "压测",
    "article": "文章",
    "link": "链接",
}


def _classify(url: str, label: str = "") -> tuple[str, str]:
    low_u = url.lower()
    low_l = label.lower()
    host = (urlparse(url).netloc or "").lower()
    path = (urlparse(url).path or "").lower()

    if any(k in low_l for k in ("压测", "基准", "benchmark", "latency")) or "bench" in path:
        return "bench", TYPE_LABELS["bench"]
    if any(k in low_l for k in ("演讲", "ppt", "qcon", "分享", "实录", "视频")) or "qcon" in host:
        return "talk", TYPE_LABELS["talk"]
    if any(h in host for h in ("github.com", "gitlab.com", "gitee.com")):
        if "/pull/" in path or "/pulls/" in path or "/commit/" in path or re.search(r"\bpr\b", low_l):
            return "pr", TYPE_LABELS["pr"]
        return "github", TYPE_LABELS["github"]
    if any(k in low_l for k in ("实例", "demo", "沙盒", "演示", "在线体验")) or host.startswith("demo."):
        return "demo", TYPE_LABELS["demo"]
    if any(k in low_l for k in ("文章", "复盘", "博客", "blog", "post")) or "/posts/" in path or "/blog/" in path:
        return "article", TYPE_LABELS["article"]
    return "link", TYPE_LABELS["link"]


def _clean_url(url: str) -> str:
    return url.rstrip(".,;:!?。，；：！？）】』")


def _default_label(url: str, kind: str) -> str:
    parsed = urlparse(url)
    host = (parsed.netloc or "").replace("www.", "")
    path = (parsed.path or "").strip("/")
    if kind in ("github", "pr") and path:
        parts = path.split("/")
        if len(parts) >= 2:
            return f"{parts[0]}/{parts[1]}"
    return f"{host}/{path}" if path else host


def extract_evidence(text: str, doc_id: str = "", doc_title: str = "") -> list[dict]:
    """从一段 Markdown 文本中提取所有可核验的外部链接，按出现顺序去重。"""
    s = str(text or "")
    out: list[dict] = []
    seen: set[str] = set()

    for m in MD_LINK_RE.finditer(s):
        raw_label = m.group(1).strip()
        url = _clean_url(m.group(2).strip())
        if not url or url in seen:
            continue
        seen.add(url)
        kind, type_label = _classify(url, raw_label)
        # 去掉前缀如 "GitHub 源码：" 避免和类型标签重复
        clean_label = re.sub(r"^(?:GitHub\s*(?:源码|主页|PR\s*#?\d*)?|在线实例|公开演讲|压测报告|技术文章)[：:\s]*", "", raw_label, flags=re.I).strip() or raw_label
        out.append({
            "type": kind,
            "type_label": type_label,
            "label": clean_label[:64],
            "raw_label": raw_label[:80],
            "url": url,
            "doc": doc_id,
            "doc_title": doc_title,
        })

    # 捕获没有写成 Markdown 链接的裸 URL
    stripped = MD_LINK_RE.sub(" ", s)
    for m in BARE_URL_RE.finditer(stripped):
        url = _clean_url(m.group(1).strip())
        if not url or url in seen:
            continue
        seen.add(url)
        kind, type_label = _classify(url, "")
        label = _default_label(url, kind)
        out.append({
            "type": kind,
            "type_label": type_label,
            "label": label[:64],
            "raw_label": label[:80],
            "url": url,
            "doc": doc_id,
            "doc_title": doc_title,
        })

    return out


def doc_evidence_map(kb) -> dict[str, list[dict]]:
    """按文档 ID 归集每份资料里的可核验外部佐证。"""
    kb.ensure()
    return {d.id: extract_evidence(d.text, d.id, d.title) for d in kb.docs}


def kb_evidence_list(kb) -> list[dict]:
    """汇总整位候选人所有去重后的外部佐证（优先源码/PR/实例/演讲/压测）。"""
    kb.ensure()
    order = {"github": 0, "pr": 1, "demo": 2, "talk": 3, "bench": 4, "article": 5, "link": 6}
    seen: set[str] = set()
    items: list[dict] = []
    # 先扫非简历文档（项目详情与实证索引通常标签更完整），再扫简历
    docs = sorted(kb.docs, key=lambda d: (1 if ("简历" in d.title or d.filename.startswith("01-")) else 0, d.filename))
    for d in docs:
        for ev in extract_evidence(d.text, d.id, d.title):
            if ev["url"] in seen:
                continue
            seen.add(ev["url"])
            items.append(ev)
    items.sort(key=lambda x: order.get(x["type"], 9))
    return items
