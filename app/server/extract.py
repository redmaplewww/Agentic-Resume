"""用 AI 把简历原文整理成：结构化 Markdown + 名片 + 建议问题。只在主人模式里调用。

让模型输出带标记的分段文本而不是 JSON：简历 Markdown 很长，里面全是引号和换行，JSON 模式偶尔会吐出非法转义。
"""

from __future__ import annotations

import logging
import re

from .agents import _norm_card
from .llm import LLM, LLMError, friendly_error
from .runtime.guard import sanitize_card

log = logging.getLogger("luwen.extract")

SYSTEM = """你是简历整理助手。把用户发来的简历原文整理成三段，严格按下面的格式输出，不要输出其他说明：

<<<简历
（整理成 Markdown 简历：一级标题写「姓名 · 简历」；二级标题依次为 基本信息 / 求职意向 / 个人总结 / 工作经历 / 项目经历 / 专业技能 / 教育背景 / 其他，原文没有的段落省略；每段经历用三级标题「起止时间　公司　岗位」，下面用列表写职责与成果。严格保留原文的事实、时间和数字，不要润色出新内容。）
<<<名片
姓名：
职位：（当前或目标职位）
城市：
经验：（如「4 年」）
简介：（一两句话，说明经验方向和正在找什么机会）
亮点：
- （三条最能量化的成果）
基本信息：
- 学历：学校 专业 学历
- 方向：（擅长的业务或技术方向）
技能：（八到十二项，用顿号分隔）
<<<建议问题
- （六条 HR 最可能问的问题，口语化，每条不超过十五个字）

名片的简介、亮点、基本信息和技能里不要写期望薪资、到岗时间和联系方式，这些不放在名片上。"""

SECTION = re.compile(r"^(?:<{2,4}|【)\s*(简历|名片|建议问题)\s*(?:】|>+)?\s*$")
FIELD = {"姓名": "name", "职位": "title", "城市": "location", "经验": "years", "简介": "summary"}


def _sections(text: str) -> dict[str, str]:
    out: dict[str, list[str]] = {}
    cur = None
    for raw in text.strip().splitlines():
        m = SECTION.match(raw.strip())
        if m:
            cur = m.group(1)
            out[cur] = []
            continue
        if cur:
            out[cur].append(raw)
    return {k: "\n".join(v).strip() for k, v in out.items()}


def _strip_item(line: str) -> str:
    return re.sub(r"^[-*•·\d.、\s]+", "", line.strip()).strip()


def _parse_card(block: str) -> dict:
    card: dict = {}
    lists: dict[str, list[str]] = {"亮点": [], "基本信息": []}
    cur_list = None
    for raw in block.splitlines():
        line = raw.strip()
        if not line:
            continue
        m = re.match(r"^(亮点|基本信息)\s*[:：]?\s*$", line)
        if m:
            cur_list = m.group(1)
            continue
        m = re.match(r"^(姓名|职位|城市|经验|简介|技能)\s*[:：]\s*(.*)$", line)
        if m:
            key, val = m.group(1), m.group(2).strip()
            cur_list = None
            if key == "技能":
                card["skills"] = [x for x in re.split(r"[、,，;；]+", val) if x.strip()]
            else:
                card[FIELD[key]] = val
            continue
        if cur_list:
            lists[cur_list].append(_strip_item(line))
    card["highlights"] = [x for x in lists["亮点"] if x]
    facts = []
    for item in lists["基本信息"]:
        m = re.match(r"^(.+?)\s*[:：]\s*(.*)$", item)
        if m:
            facts.append({"label": m.group(1).strip(), "value": m.group(2).strip()})
    card["facts"] = facts
    return card


def _from_json(data: dict) -> dict:
    card = dict(data.get("card") or {})
    card["facts"] = [f for f in card.get("facts") or [] if isinstance(f, dict)]
    return {"markdown": str(data.get("markdown") or "").strip(), "card": _norm_card(card),
            "suggested_questions": [_strip_item(str(q)) for q in data.get("suggested_questions") or [] if str(q).strip()]}


def _from_sections(text: str) -> dict:
    sec = _sections(text)
    if "简历" not in sec and "名片" not in sec:
        raise ValueError("输出里没有分段标记")
    questions = [_strip_item(ln) for ln in sec.get("建议问题", "").splitlines()]
    return {"markdown": sec.get("简历", ""), "card": _parse_card(sec.get("名片", "")),
            "suggested_questions": [q for q in questions if q]}


def parse_output(text: str, boundaries: dict) -> dict:
    text = (text or "").strip()
    if text.startswith("{"):
        try:
            import json

            parsed = _from_json(json.loads(text))
        except Exception:  # noqa: BLE001
            parsed = None
        if parsed and (parsed["markdown"] or parsed["card"].get("name")):
            parsed["card"] = sanitize_card(parsed["card"], boundaries)
            return parsed
    parsed = _from_sections(text)
    parsed["card"] = sanitize_card(_norm_card(parsed["card"]), boundaries)
    return parsed


async def extract_resume(llm: LLM, text: str, boundaries: dict, fallback_name: str = "") -> dict:
    llm.require()
    text = (text or "").strip()[:14000]
    if len(text) < 30:
        raise LLMError("简历内容太短，没法整理。", "too_short")
    try:
        r = await llm.client.chat.completions.create(
            model=llm.model, temperature=0.2,
            messages=[
                {"role": "system", "content": SYSTEM},
                {"role": "user", "content": f"下面是简历原文，请按要求整理：\n\n{text}"},
            ],
        )
        parsed = parse_output(r.choices[0].message.content or "", boundaries)
    except LLMError:
        raise
    except ValueError as exc:
        log.warning("AI 整理输出无法解析：%s", exc)
        raise LLMError("AI 整理的结果读不出来，请再点一次。", "parse") from exc
    except Exception as exc:  # noqa: BLE001
        log.exception("AI 整理失败")
        raise friendly_error(exc) from exc
    if not parsed["card"].get("name"):
        m = re.search(r"姓\s*名\s*[:：]?\s*([^\s，,、（(]{2,6})", text)
        parsed["card"]["name"] = m.group(1) if m else fallback_name
    if not parsed["card"].get("name") and not parsed["markdown"]:
        raise LLMError("AI 整理的结果是空的，请再点一次。", "empty")
    return parsed
