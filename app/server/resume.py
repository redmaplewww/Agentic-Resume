"""简历工坊 · 结构化简历的规范化、Markdown 生成与发布成对话页。"""

from __future__ import annotations

import re
from pathlib import Path

from .agents import DEFAULT_BOUNDARIES, Agent, Registry

BASIC_KEYS = ("name", "title", "city", "years", "phone", "email", "links")
OBJECTIVE_KEYS = ("roles", "city", "availability", "salary")

MAX_BULLETS = 8
MAX_ENTRIES = 12


def empty() -> dict:
    return {
        "basic": {k: "" for k in BASIC_KEYS},
        "objective": {k: "" for k in OBJECTIVE_KEYS},
        "summary": "",
        "experiences": [],
        "projects": [],
        "skills": [],
        "education": [],
        "extras": [],
        "suggested_questions": [],
        "materials": [],
    }


def _text(value) -> str:
    return str(value or "").strip()


def _lines(value) -> list[str]:
    items = value if isinstance(value, list) else str(value or "").splitlines()
    out, seen = [], set()
    for raw in items:
        line = _text(raw).lstrip("-•· ").strip()
        if line and line not in seen:
            seen.add(line)
            out.append(line)
    return out


def normalize(data: dict) -> dict:
    """前端提交/存盘前统一清洗，避免脏字段进入模板和知识库。"""
    data = data if isinstance(data, dict) else {}
    basic_in = data.get("basic") or {}
    obj_in = data.get("objective") or {}
    out = empty()
    out["basic"] = {k: _text(basic_in.get(k))[:120] for k in BASIC_KEYS}
    out["objective"] = {k: _text(obj_in.get(k))[:160] for k in OBJECTIVE_KEYS}
    out["summary"] = _text(data.get("summary"))[:1200]

    for key, fields in (("experiences", ("period", "company", "role")), ("projects", ("name", "period", "role")),
                        ("education", ("period", "school", "major", "degree"))):
        entries = []
        for raw in (data.get(key) or [])[:MAX_ENTRIES]:
            if not isinstance(raw, dict):
                continue
            entry = {f: _text(raw.get(f))[:120] for f in fields}
            entry["bullets"] = _lines(raw.get("bullets"))[:MAX_BULLETS]
            if any(entry[f] for f in fields) or entry["bullets"]:
                entries.append(entry)
        out[key] = entries

    skills = []
    for raw in (data.get("skills") or [])[:16]:
        if isinstance(raw, dict):
            label, value = _text(raw.get("label"))[:20], _text(raw.get("value"))[:300]
            if value:
                skills.append({"label": label or "技能", "value": value})
    out["skills"] = skills
    out["extras"] = _lines(data.get("extras"))[:12]
    out["suggested_questions"] = [q[:60] for q in _lines(data.get("suggested_questions"))][:8]

    materials = []
    for raw in (data.get("materials") or [])[:12]:
        if not isinstance(raw, dict):
            continue
        name = _text(raw.get("name"))[:120] or "粘贴的文字"
        text = _text(raw.get("text"))
        if text:
            materials.append({"name": name, "text": text[:60000], "chars": len(text)})
    out["materials"] = materials
    return out


# ============================================================ Markdown（给对话 agent 的知识库）

def to_markdown(data: dict) -> str:
    d = normalize(data)
    b, o = d["basic"], d["objective"]
    name = b["name"] or "候选人"
    lines = [f"# {name} · 简历", ""]

    info = []
    for label, key in (("姓名", "name"), ("职位", "title"), ("城市", "city"), ("经验", "years"), ("电话", "phone"), ("邮箱", "email"), ("链接", "links")):
        if b[key]:
            info.append(f"- {label}：{b[key]}")
    if info:
        lines += ["## 基本信息", ""] + info + [""]

    aim = []
    for label, key in (("岗位", "roles"), ("城市", "city"), ("到岗", "availability"), ("薪资", "salary")):
        if o[key]:
            aim.append(f"- {label}：{o[key]}")
    if aim:
        lines += ["## 求职意向", ""] + aim + [""]

    if d["summary"]:
        lines += ["## 个人总结", "", d["summary"], ""]

    if d["experiences"]:
        lines += ["## 工作经历", ""]
        for e in d["experiences"]:
            head = " | ".join(x for x in (e["period"], e["company"], e["role"]) if x)
            lines += [f"### {head}", ""]
            lines += [f"- {x}" for x in e["bullets"]] or ["- （待补充）"]
            lines.append("")

    if d["projects"]:
        lines += ["## 项目经历", ""]
        for p in d["projects"]:
            head = " | ".join(x for x in (p["name"], p["period"], p["role"]) if x)
            lines += [f"### {head}", ""]
            lines += [f"- {x}" for x in p["bullets"]] or ["- （待补充）"]
            lines.append("")

    if d["skills"]:
        lines += ["## 专业技能", ""] + [f"- {s['label']}：{s['value']}" for s in d["skills"]] + [""]

    if d["education"]:
        lines += ["## 教育背景", ""]
        for e in d["education"]:
            head = " | ".join(x for x in (e["period"], e["school"], e["major"], e["degree"]) if x)
            lines.append(f"- {head}")
            lines += [f"  - {x}" for x in e["bullets"]]
        lines.append("")

    if d["extras"]:
        lines += ["## 其他", ""] + [f"- {x}" for x in d["extras"]] + [""]

    return "\n".join(lines).rstrip() + "\n"


def project_markdown(p: dict) -> str:
    lines = [f"# 项目：{p.get('name') or '未命名项目'}", ""]
    meta = []
    if p.get("period"):
        meta.append(f"- 时间：{p['period']}")
    if p.get("role"):
        meta.append(f"- 我的角色：{p['role']}")
    if meta:
        lines += meta + [""]
    if p.get("bullets"):
        lines += ["## 项目要点", ""] + [f"- {x}" for x in p["bullets"]] + [""]
    return "\n".join(lines).rstrip() + "\n"


def _safe_stem(text: str, fallback: str) -> str:
    stem = re.sub(r"[\\/:*?\"<>|\s]+", "-", _text(text)).strip("-")
    return (stem or fallback)[:40]


# ============================================================ 名片

def _short(text: str, limit: int = 46) -> str:
    text = _text(text)
    return text if len(text) <= limit else text[: limit - 1] + "…"


def pick_highlights(d: dict, limit: int = 3) -> list[str]:
    """优先挑带数字的结果型要点，其次任意要点。"""
    bullets = [b for e in d["experiences"] for b in e["bullets"]] + [b for p in d["projects"] for b in p["bullets"]]
    with_digits = [b for b in bullets if re.search(r"\d", b)]
    picks = (with_digits + [b for b in bullets if b not in with_digits])[:limit]
    return [_short(b) for b in picks]


def build_facts(d: dict) -> list[dict]:
    facts = []
    edu = d["education"][0] if d["education"] else None
    if edu:
        value = " · ".join(x for x in (edu["school"], edu["major"], edu["degree"]) if x)
        if value:
            facts.append({"label": "学历", "value": _short(value, 30)})
    if d["objective"]["roles"]:
        facts.append({"label": "方向", "value": _short(d["objective"]["roles"], 30)})
    if d["basic"]["years"]:
        facts.append({"label": "经验", "value": _short(d["basic"]["years"], 20)})
    return facts[:4]


def flatten_skills(d: dict, limit: int = 14) -> list[str]:
    seen, out = set(), []
    for s in d["skills"]:
        for token in re.split(r"[、,，/／；;]+", s["value"]):
            token = token.strip()
            if not token or token in seen:
                continue
            token = re.sub(r"[（(].*?[)）]", "", token).strip()
            if token and token not in seen:
                seen.add(token)
                out.append(token[:24])
    return out[:limit]


def build_card(d: dict) -> dict:
    b = d["basic"]
    title = b["title"] or (d["objective"]["roles"].split("/")[0].strip() if d["objective"]["roles"] else "")
    summary = d["summary"] or (
        "，".join(x for x in (b["years"] and f"{b['years']}经验", d["objective"]["roles"] and f"方向是{d['objective']['roles']}") if x)
        or "简历待完善。"
    )
    return {
        "name": b["name"],
        "title": _short(title, 30),
        "location": b["city"],
        "years": b["years"],
        "summary": _short(summary, 220),
        "highlights": pick_highlights(d),
        "facts": build_facts(d),
        "skills": flatten_skills(d),
        "greeting": "",
    }


# ============================================================ 发布

def publish(registry: Registry, data: dict, agent_id: str | None = None) -> Agent:
    d = normalize(data)
    if not d["basic"]["name"]:
        raise ValueError("先填上姓名，再生成对话页")
    if not (d["experiences"] or d["projects"] or d["education"] or d["summary"]):
        raise ValueError("简历还没有内容，先上传材料或手动填写")

    agent = registry.get(agent_id) if agent_id else None
    if agent_id and agent is None:
        raise ValueError("没有找到要更新的候选人")
    if agent is None:
        agent = registry.create(d["basic"]["name"])

    target = agent.sources_dir
    target.mkdir(parents=True, exist_ok=True)
    # 只覆盖工坊生成的文件，手动补充的问答资料保持不动
    for p in list(target.iterdir()):
        if p.is_file() and (p.name == "01-简历.md" or re.match(r"^\d{2}-项目-", p.name)):
            p.unlink()
    (target / "01-简历.md").write_text(to_markdown(d), encoding="utf-8")
    for i, proj in enumerate(d["projects"][:12]):
        stem = _safe_stem(proj.get("name"), f"项目{i + 1}")
        (target / f"{i + 2:02d}-项目-{stem}.md").write_text(project_markdown(proj), encoding="utf-8")

    card = build_card(d)
    questions = d["suggested_questions"] or ["介绍一下你自己", "最有代表性的项目是哪个？", "为什么看新机会？", "你的技术强项是什么？"]
    patch = {"card": card, "suggested_questions": questions}
    if not agent.config.get("boundaries"):
        patch["boundaries"] = dict(DEFAULT_BOUNDARIES)
    agent.update(patch)
    registry.ensure()
    registry.kb(agent.id).reload()
    return registry.get(agent.id) or agent
