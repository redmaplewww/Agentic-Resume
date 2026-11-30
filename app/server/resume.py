"""简历工坊 · 结构化简历的规范化、Markdown 生成与发布成对话页。"""

from __future__ import annotations

import html as html_lib
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from .agents import DEFAULT_BOUNDARIES, Agent, Registry
from .runtime.guard import sanitize_document

BASIC_KEYS = ("name", "title", "city", "years", "phone", "email", "links")
OBJECTIVE_KEYS = ("roles", "city", "availability", "salary")

MAX_BULLETS = 8
MAX_ENTRIES = 12


def empty() -> dict:
    return {
        "template": "classic",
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
    out["template"] = _text(data.get("template"))[:40] or "classic"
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
    patch = {"card": card, "suggested_questions": questions, "template": d.get("template") or "classic"}
    if not agent.config.get("boundaries"):
        patch["boundaries"] = dict(DEFAULT_BOUNDARIES)
    agent.update(patch)
    registry.ensure()
    registry.kb(agent.id).reload()
    return registry.get(agent.id) or agent


# ============================================================ Markdown 解析（供侧边栏完整简历 & A4 PDF）

_BULLET_PREFIX = re.compile(r"^[-•·*]\s*")
_KV_RE = re.compile(r"^([^：:]{1,14})[：:]\s*(.+)$")
_PERIOD_HINT = re.compile(r"\d{4}")
_PAREN_PERIOD = re.compile(r"^(.*?)[（(]\s*(\d{4}[^）)]*)[）)]\s*$")
_LABEL_BULLET = re.compile(r"^(背景|挑战|目标|方案|职责|做法|结果|成效|收益|影响|实证)[：:]\s*(.*)$")
_MD_LINK_PDF = re.compile(r"\[([^\]]{1,100})\]\((https?://[^\s)]+)\)")


def _split_heading(text: str) -> list[str]:
    if "|" in text:
        parts = [p.strip() for p in text.split("|") if p.strip()]
        if len(parts) >= 2:
            return parts
    parts = [p.strip() for p in re.split(r"\u3000+|\s{2,}", text) if p.strip()]
    return parts if parts else [text.strip()]


def parse_markdown(md: str, card: dict | None = None, boundaries: dict | None = None) -> dict:
    """把 Markdown 简历（01-简历.md）解析为标准结构化简历，自动兼容工坊输出和手写 Markdown。"""
    raw = sanitize_document(md, boundaries) if boundaries else str(md or "")
    out = empty()
    sections: list[tuple[str, list[str]]] = []
    cur_title, cur_lines = "", []
    for line in raw.splitlines():
        m = re.match(r"^##\s+(.+?)\s*$", line)
        if m:
            if cur_title or cur_lines:
                sections.append((cur_title, cur_lines))
            cur_title, cur_lines = m.group(1).strip(), []
        else:
            cur_lines.append(line)
    if cur_title or cur_lines:
        sections.append((cur_title, cur_lines))

    for title, slines in sections:
        if any(k in title for k in ("基本", "个人资料", "基础")):
            for l in slines:
                s = _BULLET_PREFIX.sub("", l.strip())
                m = _KV_RE.match(s)
                if not m:
                    continue
                k, v = m.group(1).strip(), m.group(2).strip()
                if "姓名" in k:
                    out["basic"]["name"] = v
                elif any(x in k for x in ("职位", "岗位", "头衔")):
                    out["basic"]["title"] = v
                elif any(x in k for x in ("城市", "现居", "地点", "坐标")):
                    out["basic"]["city"] = v
                elif any(x in k for x in ("经验", "年限", "工龄")):
                    out["basic"]["years"] = v
                elif any(x in k for x in ("电话", "手机")):
                    out["basic"]["phone"] = v
                elif "邮箱" in k or "email" in k.lower():
                    out["basic"]["email"] = v
                elif any(x in k for x in ("链接", "主页", "github", "作品")):
                    out["basic"]["links"] = v

        elif any(k in title for k in ("求职", "意向")):
            for l in slines:
                s = _BULLET_PREFIX.sub("", l.strip())
                m = _KV_RE.match(s)
                if not m:
                    continue
                k, v = m.group(1).strip(), m.group(2).strip()
                if any(x in k for x in ("岗位", "职位")):
                    out["objective"]["roles"] = v
                elif "方向" in k and not out["objective"]["roles"]:
                    out["objective"]["roles"] = v
                elif any(x in k for x in ("城市", "地点")):
                    out["objective"]["city"] = v
                elif any(x in k for x in ("到岗", "入职")):
                    out["objective"]["availability"] = v
                elif any(x in k for x in ("薪资", "薪水", "待遇")):
                    out["objective"]["salary"] = v

        elif any(k in title for k in ("总结", "简介", "自我评价", "关于我")):
            paras = [l.strip() for l in slines if l.strip() and not l.strip().startswith("#")]
            out["summary"] = " ".join(paras)

        elif any(k in title for k in ("工作", "履历", "职业")):
            cur = None
            for l in slines:
                s = l.strip()
                if not s:
                    continue
                mh = re.match(r"^###\s+(.+)$", s)
                if mh:
                    parts = _split_heading(mh.group(1))
                    if len(parts) >= 3:
                        cur = {"period": parts[0], "company": parts[1], "role": " · ".join(parts[2:]), "bullets": []}
                    elif len(parts) == 2:
                        if _PERIOD_HINT.search(parts[0]):
                            cur = {"period": parts[0], "company": parts[1], "role": "", "bullets": []}
                        else:
                            cur = {"period": "", "company": parts[0], "role": parts[1], "bullets": []}
                    else:
                        cur = {"period": "", "company": parts[0], "role": "", "bullets": []}
                    out["experiences"].append(cur)
                elif cur is not None:
                    b = _BULLET_PREFIX.sub("", s).strip()
                    if b and b != "（待补充）":
                        cur["bullets"].append(b)

        elif "项目" in title:
            cur = None
            for l in slines:
                s = l.strip()
                if not s:
                    continue
                mh = re.match(r"^###\s+(.+)$", s)
                if mh:
                    head = mh.group(1).strip()
                    if "|" in head:
                        parts = _split_heading(head)
                        cur = {
                            "name": parts[0] if len(parts) > 0 else "",
                            "period": parts[1] if len(parts) > 1 else "",
                            "role": " · ".join(parts[2:]) if len(parts) > 2 else "",
                            "bullets": [],
                        }
                    else:
                        mp = _PAREN_PERIOD.match(head)
                        if mp:
                            cur = {"name": mp.group(1).strip(), "period": mp.group(2).strip(), "role": "", "bullets": []}
                        else:
                            parts = _split_heading(head)
                            cur = {
                                "name": parts[0],
                                "period": parts[1] if len(parts) > 1 else "",
                                "role": " · ".join(parts[2:]) if len(parts) > 2 else "",
                                "bullets": [],
                            }
                    out["projects"].append(cur)
                elif cur is not None:
                    b = _BULLET_PREFIX.sub("", s).strip()
                    if b and b != "（待补充）":
                        cur["bullets"].append(b)

        elif any(k in title for k in ("技能", "技术栈")):
            for l in slines:
                s = _BULLET_PREFIX.sub("", l.strip())
                if not s:
                    continue
                m = _KV_RE.match(s)
                if m:
                    out["skills"].append({"label": m.group(1).strip(), "value": m.group(2).strip()})
                else:
                    out["skills"].append({"label": "技能", "value": s})

        elif "教育" in title:
            cur = None
            for l in slines:
                if not l.strip():
                    continue
                indent = len(l) - len(l.lstrip(" \t"))
                s = l.strip()
                mh = re.match(r"^###\s+(.+)$", s)
                if mh:
                    parts = _split_heading(mh.group(1))
                    cur = {
                        "period": parts[0] if len(parts) > 0 else "",
                        "school": parts[1] if len(parts) > 1 else "",
                        "major": parts[2] if len(parts) > 2 else "",
                        "degree": parts[3] if len(parts) > 3 else "",
                        "bullets": [],
                    }
                    out["education"].append(cur)
                elif indent >= 2 and cur is not None:
                    b = _BULLET_PREFIX.sub("", s).strip()
                    if b:
                        cur["bullets"].append(b)
                else:
                    cleaned = _BULLET_PREFIX.sub("", s).strip()
                    parts = _split_heading(cleaned)
                    if len(parts) >= 2:
                        cur = {
                            "period": parts[0],
                            "school": parts[1],
                            "major": parts[2] if len(parts) > 2 else "",
                            "degree": parts[3] if len(parts) > 3 else "",
                            "bullets": [],
                        }
                        out["education"].append(cur)
                    elif cur is not None:
                        cur["bullets"].append(cleaned)

        elif any(k in title for k in ("其他", "证书", "荣誉", "分享", "开源", "附加")):
            for l in slines:
                s = _BULLET_PREFIX.sub("", l.strip())
                if s and not s.startswith("#"):
                    out["extras"].append(s)

    # 用名片补全可能缺失的基本字段
    c = card or {}
    if not out["basic"]["name"] and c.get("name"):
        out["basic"]["name"] = str(c["name"]).strip()
    if not out["basic"]["title"] and c.get("title"):
        out["basic"]["title"] = str(c["title"]).strip()
    if not out["basic"]["city"] and c.get("location"):
        out["basic"]["city"] = str(c["location"]).strip()
    if not out["basic"]["years"] and c.get("years"):
        out["basic"]["years"] = str(c["years"]).strip()
    if not out["summary"] and c.get("summary"):
        out["summary"] = str(c["summary"]).strip()
    if not out["skills"] and c.get("skills"):
        out["skills"].append({"label": "核心技能", "value": "、".join(str(x) for x in c["skills"] if str(x).strip())})

    # 再次按边界清洗结构化字段
    if boundaries:
        if boundaries.get("contact") == "private":
            out["basic"]["phone"] = ""
            out["basic"]["email"] = ""
        if boundaries.get("salary") == "deflect":
            out["objective"]["salary"] = ""
        if boundaries.get("availability") == "deflect":
            out["objective"]["availability"] = ""

    return normalize(out)


# ============================================================ A4 PDF HTML 渲染

_PDF_CSS = """
@page { size: A4; margin: 0; }
* { box-sizing: border-box; }
html, body { margin: 0; padding: 0; background: #fff; }
.resume {
  width: 210mm;
  min-height: 297mm;
  padding: 13mm 16mm 13mm;
  background: #fff;
  color: #141414;
  font-family: "Noto Sans SC", "PingFang SC", "Microsoft YaHei UI", "Microsoft YaHei", sans-serif;
  font-size: 9.8pt;
  line-height: 1.5;
  text-align: left;
  -webkit-font-smoothing: antialiased;
}
.resume p, .resume h1, .resume h2, .resume ul, .resume dl, .resume dd { margin: 0; }
.resume ul { list-style: disc; }
.r-head {
  display: flex; align-items: flex-end; justify-content: space-between; gap: 10mm;
  padding-bottom: 2.8mm; border-bottom: 1.6px solid #2443B0;
}
.r-who { min-width: 0; }
.r-name {
  font-family: "Noto Serif SC", "Songti SC", "STSong", "SimSun", serif;
  font-size: 22pt; font-weight: 600; line-height: 1.15; letter-spacing: .04em; color: #141414;
}
.r-title { margin-top: 1.2mm; font-size: 10pt; color: #4A4A46; }
.r-contact {
  max-width: 96mm;
  display: flex; flex-direction: column; align-items: flex-end; gap: .5mm;
  font-size: 8.8pt; line-height: 1.5; color: #4A4A46; word-break: break-word;
}
.r-aim { display: flex; gap: 4mm; padding-top: 2.8mm; font-size: 9.4pt; }
.r-aim-label { flex: none; color: #2443B0; font-weight: 600; letter-spacing: .06em; }
.r-aim-text { color: #2A2A27; }
.r-dot { color: #A6A59D; margin: 0 2mm; }
.r-sec { margin-top: 4mm; }
.r-h {
  display: flex; align-items: center; gap: 3mm;
  font-size: 10pt; font-weight: 600; letter-spacing: .1em; color: #141414;
  break-after: avoid;
}
.r-h::after { content: ""; flex: 1; height: 1px; background: #D7D6CE; }
.r-summary { margin-top: 1.6mm; font-size: 9.5pt; color: #262623; }
.r-items { margin-top: 1.6mm; }
.r-item {
  display: grid; grid-template-columns: 30mm 1fr; gap: 3.5mm;
  margin-bottom: 2.3mm; break-inside: avoid;
}
.r-item:last-child { margin-bottom: 0; }
.r-period {
  font-size: 8.6pt; color: #6B6A64; padding-top: .4mm;
  white-space: nowrap; font-variant-numeric: tabular-nums;
}
.r-line { display: flex; flex-wrap: wrap; align-items: baseline; gap: 1mm 2.8mm; }
.r-org { font-size: 9.8pt; font-weight: 600; color: #141414; }
.r-role { font-size: 9.1pt; color: #4A4A46; }
.r-bullets { margin: 1mm 0 0; padding-left: 3.8mm; }
.r-bullets li { margin: .55mm 0; font-size: 9.2pt; line-height: 1.5; color: #242421; }
.r-bullets li::marker { color: #2443B0; }
.r-lab { font-weight: 600; color: #141414; }
.r-skills { margin-top: 1.6mm; display: grid; grid-template-columns: 30mm 1fr; gap: 1mm 3.5mm; }
.r-skill { display: contents; }
.r-skill dt { font-size: 9pt; color: #6B6A64; }
.r-skill dd { margin: 0; font-size: 9.2pt; color: #1F1F1D; }
.r-foot {
  margin-top: 5mm; padding-top: 2mm; border-top: 1px solid #E5E4DC;
  font-size: 8pt; color: #6B6A64; display: flex; justify-content: space-between;
}
"""


def _esc(s: str) -> str:
    return html_lib.escape(str(s or ""), quote=True)


def _esc_with_links(s: str) -> str:
    escaped = _esc(s)
    return _MD_LINK_PDF.sub(
        lambda m: f'<a href="{m.group(2)}" style="color:#2443B0;text-decoration:underline;">{m.group(1)}</a>',
        escaped,
    )


def _render_bullet(text: str, used: set[str]) -> str:
    m = _LABEL_BULLET.match(text.strip())
    if not m:
        return f"<li>{_esc_with_links(text)}</li>"
    lab, body = m.group(1), m.group(2)
    if lab in used:
        return f"<li>{_esc_with_links(body)}</li>"
    used.add(lab)
    return f'<li><strong class="r-lab">{_esc(lab)}</strong>：{_esc_with_links(body)}</li>'


def _render_entry(period: str, org: str, role: str, bullets: list[str]) -> str:
    head_parts = []
    if org.strip():
        head_parts.append(f'<strong class="r-org">{_esc(org)}</strong>')
    if role.strip():
        head_parts.append(f'<span class="r-role">{_esc(role)}</span>')
    head = f'<p class="r-line">{"".join(head_parts)}</p>' if head_parts else ""
    used: set[str] = set()
    blist = [b for b in (bullets or []) if b.strip()]
    ul = f'<ul class="r-bullets">{"".join(_render_bullet(b, used) for b in blist)}</ul>' if blist else ""
    return f'<div class="r-item"><p class="r-period">{_esc(period)}</p><div class="r-body">{head}{ul}</div></div>'


def _render_section(title: str, body: str) -> str:
    return f'<section class="r-sec"><h2 class="r-h">{_esc(title)}</h2>{body}</section>'


def _render_classic_pdf_html(data: dict, redacted: bool = False) -> str:
    """内置默认模板（单栏经典 · ATS）：将结构化简历渲染为可由 Playwright 打印成标准 A4 PDF 的完整 HTML。"""
    d = normalize(data)
    b, o = d["basic"], d["objective"]
    title_bits = [b["title"]]
    if b["years"]:
        title_bits.append(b["years"] if "经验" in b["years"] else f"{b['years']}经验")
    title_str = " · ".join(x for x in title_bits if x)

    contact_lines = [
        " · ".join(x for x in (b["city"], b["phone"]) if x),
        b["email"],
        b["links"],
    ]
    contact_lines = [x for x in contact_lines if x]
    if redacted and not b["phone"] and not b["email"]:
        contact_lines.append("联系方式已按隐私设置隐藏 · 请在访谈页预约面试")

    head = (
        '<header class="r-head"><div class="r-who">'
        f'<h1 class="r-name">{_esc(b["name"] or "候选人")}</h1>'
        + (f'<p class="r-title">{_esc(title_str)}</p>' if title_str else "")
        + "</div>"
        + (
            '<div class="r-contact">' + "".join(f"<span>{_esc(x)}</span>" for x in contact_lines) + "</div>"
            if contact_lines
            else ""
        )
        + "</header>"
    )

    aim_bits = []
    if o["roles"]:
        aim_bits.append(o["roles"])
    if o["city"]:
        aim_bits.append(o["city"])
    if o["availability"]:
        avail = o["availability"]
        aim_bits.append(avail if ("到岗" in avail or "入职" in avail) else f"{avail}到岗")
    if o["salary"]:
        aim_bits.append(o["salary"] if "薪" in o["salary"] else f"期望 {o['salary']}")
    aim_html = (
        '<section class="r-aim"><span class="r-aim-label">求职意向</span>'
        f'<p class="r-aim-text">{"""<span class="r-dot">·</span>""".join(_esc(x) for x in aim_bits)}</p></section>'
        if aim_bits
        else ""
    )

    parts = [head, aim_html]
    if d["summary"]:
        parts.append(_render_section("个人总结", f'<p class="r-summary">{_esc(d["summary"])}</p>'))
    if d["experiences"]:
        items = "".join(_render_entry(e["period"], e["company"], e["role"], e["bullets"]) for e in d["experiences"])
        parts.append(_render_section("工作经历", f'<div class="r-items">{items}</div>'))
    if d["projects"]:
        items = "".join(_render_entry(p["period"], p["name"], p["role"], p["bullets"]) for p in d["projects"])
        parts.append(_render_section("项目经历", f'<div class="r-items">{items}</div>'))
    if d["skills"]:
        rows = "".join(f'<div class="r-skill"><dt>{_esc(s["label"])}</dt><dd>{_esc(s["value"])}</dd></div>' for s in d["skills"])
        parts.append(_render_section("专业技能", f'<dl class="r-skills">{rows}</dl>'))
    if d["education"]:
        items = "".join(
            _render_entry(e["period"], e["school"], " · ".join(x for x in (e["major"], e["degree"]) if x), e["bullets"])
            for e in d["education"]
        )
        parts.append(_render_section("教育背景", f'<div class="r-items">{items}</div>'))
    if d["extras"]:
        items = "".join(_render_bullet(x, set()) for x in d["extras"])
        parts.append(_render_section("其他", f'<ul class="r-bullets">{items}</ul>'))

    body = "".join(parts)
    return (
        '<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">'
        f"<title>{_esc(b['name'] or '候选人')} · 简历</title>"
        f"<style>{_PDF_CSS}</style></head>"
        f'<body><article class="resume" lang="zh-CN">{body}</article></body></html>'
    )


# ============================================================ 后端简历模板注册中心（可插拔替换）

DEFAULT_PDF_TEMPLATE = "classic"


@dataclass(frozen=True)
class PdfTemplate:
    """可插拔后端 A4 PDF 简历模板契约。"""

    id: str
    name: str
    description: str
    render_html: Callable[[dict, bool], str]


_PDF_TEMPLATES: dict[str, PdfTemplate] = {}


def register_pdf_template(tpl: PdfTemplate) -> None:
    """注册一套后端 PDF 简历模板（后续新增模板只需调用此接口）。"""
    tid = str(tpl.id or "").strip()
    if not tid or not callable(tpl.render_html):
        raise ValueError("后端模板需要有效的 id 与 render_html(data, redacted) 函数")
    _PDF_TEMPLATES[tid] = tpl


def get_pdf_template(template_id: str | None = None) -> PdfTemplate:
    key = (template_id or "").strip() or DEFAULT_PDF_TEMPLATE
    return _PDF_TEMPLATES.get(key) or _PDF_TEMPLATES[DEFAULT_PDF_TEMPLATE]


def list_pdf_templates() -> list[dict]:
    return [{"id": t.id, "name": t.name, "description": t.description} for t in _PDF_TEMPLATES.values()]


register_pdf_template(
    PdfTemplate(
        id=DEFAULT_PDF_TEMPLATE,
        name="单栏经典 · ATS",
        description="参照 Jake's Resume 与 Harvard 简历指南的单栏标准 A4 PDF 模板。",
        render_html=_render_classic_pdf_html,
    )
)


def render_pdf_html(data: dict, redacted: bool = False, template: str | None = None) -> str:
    """按模板 ID 渲染标准 A4 PDF HTML（默认 classic）。"""
    return get_pdf_template(template).render_html(data, redacted)
