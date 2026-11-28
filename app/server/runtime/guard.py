"""回答护栏：联系方式打码、状态判定、限流。"""

from __future__ import annotations

import re
import time

PHONE_RE = re.compile(
    r"(?<!\d)(?:\+?86[\s-]?)?1[3-9]\d[\s-]?\d{4}[\s-]?\d{4}(?!\d)|(?<!\d)0\d{2,3}[\s-]?\d{7,8}(?!\d)"
)
EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
WECHAT_RE = re.compile(r"(?:微信|wechat|wx|vx)\s*(?:号|id)?\s*[:：]\s*[a-zA-Z][\w-]{5,19}", re.I)
QQ_RE = re.compile(r"(?:qq)\s*[:：]\s*\d{5,12}", re.I)
IDCARD_RE = re.compile(r"(?<!\d)\d{17}[\dXx](?!\d)")

STATUS_LABELS = {
    "answered": "已回答",
    "gap": "资料里没有",
    "boundary": "不在这里公开",
    "offtopic": "超出范围",
    "ungrounded": "没有依据",
}

_GAP = re.compile(r"没有写到|没有提到|没有记录|没有找到|资料里没有|暂未提供|没有相关|没有写明|没有写")
_BOUNDARY = re.compile(r"不在这里公开|不方便公开|不公开|私下|留下联系方式|直接联系|单独沟通")
_OFFTOPIC = re.compile(r"无法回答|不能回答|不在可回答|与.{0,8}无关|只聊|只回答|换个话题|帮不上")


def redact_contact(text: str, repl: str = "[不公开]") -> str:
    text = IDCARD_RE.sub(repl, text)
    text = EMAIL_RE.sub(repl, text)
    text = WECHAT_RE.sub(lambda m: m.group(0)[:2] + "：" + repl, text)
    text = QQ_RE.sub(lambda m: m.group(0)[:2] + "：" + repl, text)
    text = PHONE_RE.sub(repl, text)
    return text


# 名片会原样显示在页面上，不经过对话护栏，所以要按回答边界清理。
SENSITIVE = {
    "salary": re.compile(r"薪|待遇|报酬|年薪|月薪|工资|补偿"),
    "availability": re.compile(r"到岗|入职|离职|交接|竞业"),
    "contact": re.compile(r"联系|电话|手机|邮箱|微信|QQ|地址"),
}


def sanitize_card(card: dict, boundaries: dict) -> dict:
    card = dict(card or {})
    drop = [
        SENSITIVE[k]
        for k, v in boundaries.items()
        if (k == "contact" and v == "private") or (k != "contact" and v == "deflect")
    ]
    card["facts"] = [
        f for f in card.get("facts", [])
        if not any(r.search(str(f.get("label", ""))) or r.search(str(f.get("value", ""))) for r in drop)
    ]
    if boundaries.get("contact") == "private":
        for key in ("title", "location", "years", "summary", "greeting"):
            if card.get(key):
                card[key] = redact_contact(str(card[key]), "")
        for key in ("highlights", "skills"):
            card[key] = [x for x in (redact_contact(str(v), "") for v in card.get(key, [])) if x.strip()]
        card["facts"] = [
            {**f, "value": redact_contact(str(f.get("value", "")), "")} for f in card["facts"]
        ]
        card["facts"] = [f for f in card["facts"] if f["value"].strip()]
    return card


def sanitize_document(text: str, boundaries: dict) -> str:
    """按候选人的回答边界清理公开预览的简历正文，防止泄露私密联系方式或敏感项。"""
    drop = [
        SENSITIVE[k]
        for k, v in boundaries.items()
        if (k == "contact" and v == "private") or (k != "contact" and v == "deflect")
    ]
    out: list[str] = []
    for line in str(text or "").splitlines():
        stripped = line.strip()
        if stripped and not stripped.startswith("#"):
            if any(r.search(stripped) for r in drop):
                continue
        if boundaries.get("contact") == "private":
            line = redact_contact(line, "[不公开]")
        out.append(line)
    return "\n".join(out).strip()


def classify(answer: str, cited: bool) -> str:
    """模型没给状态标记时的兜底判定。"""
    if cited:
        return "answered"
    if _GAP.search(answer):
        return "gap"
    if _BOUNDARY.search(answer):
        return "boundary"
    if _OFFTOPIC.search(answer):
        return "offtopic"
    return "ungrounded"


class RateLimiter:
    """滑动窗口计数，够本地单机用。"""

    def __init__(self):
        self._hits: dict[str, list[float]] = {}

    def allow(self, key: str, limit: int, window_sec: int) -> bool:
        now = time.monotonic()
        bucket = [t for t in self._hits.get(key, []) if now - t < window_sec]
        if len(bucket) >= limit:
            self._hits[key] = bucket
            return False
        bucket.append(now)
        self._hits[key] = bucket
        if len(self._hits) > 5000:
            for k in [k for k, v in self._hits.items() if not v or now - v[-1] > window_sec]:
                self._hits.pop(k, None)
        return True
