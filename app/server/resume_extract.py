"""把上传的简历材料整理成结构化简历。

让模型输出带分段标记的纯文本而不是 JSON：简历里有大量换行和引号，JSON 偶尔会吐出非法转义；
分段格式（每段用 <<<名称 开头，条目用 ### a | b | c，要点用 - ）解析起来稳得多。
"""

from __future__ import annotations

import logging
import re

from .llm import LLM, LLMError, friendly_error

log = logging.getLogger("luwen.resume_extract")

MAX_INPUT_CHARS = 24000

SYSTEM = """你是资深简历顾问，帮求职者把材料整理成一份结构清晰的简历。只使用材料里出现的事实，不要编造。

严格按下面的分段格式输出，每段以 <<<名称 开头，不要输出任何解释：

<<<基本信息
姓名：
职位：（当前或目标职位）
城市：
经验：（如「5 年」）
电话：
邮箱：
链接：（GitHub / 作品集，没有就留空）
<<<求职意向
岗位：（一行，最多两个方向）
城市：
到岗：
薪资：
<<<个人总结
（三到四句话：几年经验、做过什么方向、最拿得出手的成果、正在找什么机会。不要空话套话。）
<<<工作经历
（按时间倒序，每段经历一行标题：
### 起止时间 | 公司 | 岗位 · 部门
下面 2–4 条要点：动词开头的短句，保留原文的数字和结果；一条要点只说一件事；不要写「负责日常开发」这种没有信息量的话。）
<<<项目经历
（按时间倒序，每个项目：
### 项目名 | 起止时间 | 我的角色
下面 2–4 条要点，优先按「背景、方案与职责、结果」三层写；结果要有数字。）
<<<专业技能
（每行一类，格式「类别：技能1、技能2」。只写材料里出现过的，不要写熟练度百分比。）
<<<教育背景
（### 起止时间 | 学校 | 专业 | 学历）
<<<其他
（证书、分享、开源、语言等，每条一行；没有就留空）
<<<建议问题
（六条 HR 看完这份简历最可能问的问题，口语化，每条不超过十五个字）

规则：没有的信息留空，不要猜；同一段经历或项目里，同一标签（背景/方案/职责/结果）不要出现两次，多条成果用分号并进同一条；不要用 ** 加粗；数字和原文里的项目名原样保留。"""

SECTION = re.compile(
    r"^(?:<{2,4}|【)\s*(基本信息|求职意向|个人总结|工作经历|项目经历|专业技能|教育背景|其他|建议问题)\s*(?:】|>+|[:：])?\s*$"
)
ENTRY = re.compile(r"^#{2,4}\s+(.+)$")
BULLET = re.compile(r"^\s*[-*•·–—−]\s*(.+)$")
NUMBERED = re.compile(r"^\s*(?:\d{1,2}[.、)）]|[（(]\d{1,2}[)）])\s*")
SKILL = re.compile(r"^(.{1,10}?)\s*[：:]\s*(.+)$")

BASIC_FIELDS = {"姓名": "name", "职位": "title", "城市": "city", "经验": "years", "电话": "phone", "邮箱": "email", "链接": "links", "邮件": "email"}
OBJECTIVE_FIELDS = {"岗位": "roles", "方向": "roles", "城市": "city", "到岗": "availability", "到岗时间": "availability", "薪资": "salary", "期望薪资": "salary"}


def _strip(text: str) -> str:
    return text.strip().strip("`").strip()


def _inline(text: str) -> str:
    """去掉模型偶尔加的 ** 加粗和行首编号。"""
    return NUMBERED.sub("", _strip(text).strip("*").strip()).strip()


def _parts(line: str) -> list[str]:
    return [p.strip().strip("*").strip() for p in re.split(r"\s*[|｜]\s*|\t+", line.strip()) if p.strip()]


def _sections(text: str) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    cur = None
    for raw in text.strip().splitlines():
        line = raw.rstrip()
        m = SECTION.match(line.strip())
        if m:
            cur = m.group(1)
            out.setdefault(cur, [])
            continue
        if cur is not None:
            out[cur].append(line)
    return out


def _fields(lines: list[str], mapping: dict[str, str]) -> dict:
    out: dict[str, str] = {}
    for raw in lines:
        line = _strip(raw)
        b = BULLET.match(line)
        if b:
            line = _strip(b.group(1))
        if not line:
            continue
        m = re.match(r"^([^：:]{1,8})\s*[：:]\s*(.*)$", line)
        if m:
            key, value = m.group(1).strip(), m.group(2).strip()
            field = mapping.get(key) or mapping.get(key.replace(" ", ""))
            if field and value:
                out[field] = _inline(value)
    return out


def _entry_title(line: str) -> str | None:
    """### 开头的标题；模型偶尔直接写「时间 | 公司 | 岗位」，也认。"""
    line = line.strip().strip("*").strip()
    m = ENTRY.match(line)
    if m:
        return _inline(m.group(1))
    if ("|" in line or "｜" in line) and len(_parts(line)) >= 2:
        return line
    return None


def _entries(lines: list[str]) -> list[dict]:
    entries: list[dict] = []
    cur: dict | None = None
    for raw in lines:
        line = raw.strip()
        if not line:
            continue
        title = _entry_title(line)
        if title is not None:
            parts = _parts(title)
            cur = {"title": parts or [title], "bullets": []}
            entries.append(cur)
            continue
        b = BULLET.match(line)
        if b:
            if cur is None:
                cur = {"title": [], "bullets": []}
                entries.append(cur)
            cur["bullets"].append(_inline(b.group(1)))
            continue
        # 有的模型省略了「-」，把普通行也当作要点，避免整段内容被丢掉
        if cur is None:
            cur = {"title": [], "bullets": []}
            entries.append(cur)
        text = _inline(line)
        if text:
            cur["bullets"].append(text)
    return entries


def _clean_bullets(items: list[str], limit: int = 6) -> list[str]:
    out, seen = [], set()
    for raw in items:
        text = _inline(raw).rstrip("；;，,")
        if not text or text in seen:
            continue
        seen.add(text)
        out.append(text)
        if len(out) >= limit:
            break
    return out


def _split_name_period(name: str) -> tuple[str, str]:
    """把「订单中台（2022.06-2024.12）」拆成（订单中台, 2022.06-2024.12）。"""
    m = re.match(r"^(.*?)[（(]\s*([^（）()]*\d{4}[^（）()]*?)\s*[)）]\s*$", name or "")
    if not m:
        return name, ""
    return m.group(1).strip(), m.group(2).strip()


def _looks_period(text: str) -> bool:
    text = (text or "").strip()
    return bool(re.search(r"\d{4}", text) or "至今" in text or "今" == text or "present" in text.lower())


def parse_resume_output(text: str) -> dict:
    """把模型的分段输出解析成前端要的结构。"""
    sec = _sections(text or "")
    basic = _fields(sec.get("基本信息", []), BASIC_FIELDS)
    objective = _fields(sec.get("求职意向", []), OBJECTIVE_FIELDS)
    summary = " ".join(_strip(x) for x in sec.get("个人总结", []) if _strip(x))

    experiences = []
    for e in _entries(sec.get("工作经历", [])):
        t = e["title"]
        experiences.append({
            "period": t[0] if len(t) > 0 else "",
            "company": t[1] if len(t) > 1 else "",
            "role": t[2] if len(t) > 2 else "",
            "bullets": _clean_bullets(e["bullets"]),
        })
    projects = []
    for e in _entries(sec.get("项目经历", [])):
        t = e["title"]
        name, inner = _split_name_period(t[0] if len(t) > 0 else "")
        period = t[1] if len(t) > 1 else ""
        role = t[2] if len(t) > 2 else ""
        if inner:
            period = period or inner
            # 只写了两段时，第二段其实是角色（模型把时间写进了名称括号）
            if len(t) == 2:
                role, period = period, inner
        elif len(t) == 2 and not _looks_period(period):
            role, period = period, ""
        projects.append({
            "name": name,
            "period": period,
            "role": role,
            "bullets": _clean_bullets(e["bullets"]),
        })
    education = []
    for e in _entries(sec.get("教育背景", [])):
        t = e["title"]
        education.append({
            "period": t[0] if len(t) > 0 else "",
            "school": t[1] if len(t) > 1 else "",
            "major": t[2] if len(t) > 2 else "",
            "degree": t[3] if len(t) > 3 else "",
            "bullets": _clean_bullets(e["bullets"], 3),
        })

    skills = []
    for raw in sec.get("专业技能", []):
        b = BULLET.match(raw) or re.match(r"^\s*(\S.*)$", raw)
        if not b:
            continue
        line = _inline(b.group(1))
        if not line:
            continue
        m = SKILL.match(line)
        if m:
            skills.append({"label": m.group(1).strip(), "value": m.group(2).strip()})
        else:
            skills.append({"label": "技能", "value": line})

    extras = [_inline(BULLET.match(r).group(1)) if BULLET.match(r) else _inline(r) for r in sec.get("其他", []) if _strip(r)]
    questions = [_inline(BULLET.match(r).group(1)) if BULLET.match(r) else _inline(r) for r in sec.get("建议问题", []) if _strip(r)]

    data = {
        "basic": {**{k: "" for k in ("name", "title", "city", "years", "phone", "email", "links")}, **basic},
        "objective": {**{k: "" for k in ("roles", "city", "availability", "salary")}, **objective},
        "summary": summary,
        "experiences": [e for e in experiences if e["company"] or e["bullets"]][:10],
        "projects": [p for p in projects if p["name"] or p["bullets"]][:12],
        "skills": [s for s in skills if s["value"]][:12],
        "education": [e for e in education if e["school"] or e["major"]][:6],
        "extras": [x for x in extras if x][:10],
        "suggested_questions": [q for q in questions if q][:8],
    }
    if not data["basic"]["name"]:
        m = re.search(r"姓\s*名\s*[:：]?\s*([^\s，,、（(]{2,6})", text or "")
        if m:
            data["basic"]["name"] = m.group(1)
    return data


SECTION_LABELS = {
    "basic": "基本信息、求职意向、个人总结",
    "work": "工作经历",
    "projects": "项目经历",
    "skills": "专业技能、教育背景、其他",
}
SECTIONS = ("all", *SECTION_LABELS)


def _system_for(section: str) -> str:
    labels = SECTION_LABELS.get(section)
    if not labels:
        return SYSTEM
    return SYSTEM + f"\n\n本次只输出这些分段：{labels}。不要输出其他分段。"


async def extract(llm: LLM, texts: list[tuple[str, str]], section: str = "all") -> dict:
    """texts: [(材料名, 正文)]。section 不是 all 时只让模型整理这一段。"""
    llm.require()
    chunks, total = [], 0
    for name, text in texts:
        body = (text or "").strip()
        if not body:
            continue
        remain = MAX_INPUT_CHARS - total
        if remain <= 0:
            break
        body = body[:remain]
        chunks.append(f"【材料：{name}】\n{body}")
        total += len(body)
    if total < 30:
        raise LLMError("材料太短了，先上传或粘贴一份简历。", "too_short")
    try:
        r = await llm.client.chat.completions.create(
            model=llm.model,
            temperature=0.2,
            messages=[
                {"role": "system", "content": _system_for(section)},
                {"role": "user", "content": "下面是求职者提供的材料，请整理成简历：\n\n" + "\n\n".join(chunks)},
            ],
        )
        data = parse_resume_output(r.choices[0].message.content or "")
    except LLMError:
        raise
    except Exception as exc:  # noqa: BLE001
        log.exception("简历识别失败")
        raise friendly_error(exc) from exc
    if not any([data["basic"]["name"], data["experiences"], data["projects"], data["education"], data["skills"]]):
        raise LLMError("这次没有识别出内容，换一份材料或再试一次。", "empty")
    return data
