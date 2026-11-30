"""简历优化教练后端引擎：加载 resume-optimizer Skill，提供「快速规则诊断」与「AI 深度逐段诊断」。

严格遵守作者权红线：只返回问题诊断、事实追问与修改方向，不代写简历正文。
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from . import config, resume
from .llm import LLM, LLMError

SKILL_PATH = config.APP_DIR / "skills" / "resume-optimizer" / "SKILL.md"

BUZZWORDS = (
    "赋能", "闭环", "体系化", "全链路", "显著提升", "大幅提升", "大幅优化", "效果显著",
    "精通各种", "熟悉各种", "全面负责", "深度参与", "有力支撑", "行业领先", "极致体验",
)
URL_RE = re.compile(r"https?://\S+", re.I)
PCT_RE = re.compile(r"(\d+(?:\.\d+)?)\s*%")
BASELINE_HINT = re.compile(r"(从|降到|降至|升至|提升到|由|对比|原|此前|万|亿|ms|秒|分钟|小时|天|个|条|家|次|人|倍)")
DIGIT_RE = re.compile(r"\d")


def _load_skill_text() -> str:
    if SKILL_PATH.exists():
        return SKILL_PATH.read_text(encoding="utf-8", errors="replace").strip()
    return ""


def _item(section: str, target: str, priority: str, kind: str, issue: str, question: str, suggestion: str) -> dict:
    return {
        "section": section,
        "target": target,
        "priority": priority,
        "kind": kind,
        "issue": issue,
        "question": question,
        "suggestion": suggestion,
        "source": "rule",
    }


def quick_lint(draft: dict, section: str = "all") -> list[dict]:
    """零延迟确定性规则诊断：用户填写过程中实时触发，永不代写内容。"""
    d = resume.normalize(draft)
    out: list[dict] = []

    def want(sec: str) -> bool:
        return section in ("all", sec)

    # 1. 基本信息与个人总结
    if want("basic"):
        b, o = d["basic"], d["objective"]
        if b["name"] and not o["roles"]:
            out.append(_item(
                "basic", "求职意向 · 目标岗位", "high", "定位模糊",
                "还没写清目标岗位，招聘方打开简历前 5 秒无法判断你投递的细分方向。",
                "你这次重点投递的 1–2 个具体岗位名称是什么（例如应用开发 / 基础设施 / 算法）？",
                "在「目标岗位」里写清 1–2 个明确岗位和主航道，不要泛泛写「开发工程师」。",
            ))
        summary = d["summary"]
        if summary:
            hits = [w for w in BUZZWORDS if w in summary]
            if hits:
                out.append(_item(
                    "basic", "个人总结", "medium", "空话套话",
                    f"个人总结里出现了偏空泛的词（{'、'.join(hits[:3])}），缺少具体事实支撑。",
                    "如果只能拿一个真实数字或做过的具体系统来证明这句话，你会举哪个？",
                    "删掉抽象形容词，改成「几年什么方向经验 + 做过哪 1–2 个具体系统/结果」。",
                ))
            if len(summary) > 15 and not DIGIT_RE.search(summary):
                out.append(_item(
                    "basic", "个人总结", "low", "缺少量化",
                    "个人总结目前没有包含任何经验年限或代表性量化指标，辨识度偏弱。",
                    "你最具代表性的 1 个业务规模或性能结果是什么？",
                    "在总结里自然带出 1 个最硬的规模或成果数字，帮助面试官快速建立锚点。",
                ))
        if not b["links"]:
            out.append(_item(
                "basic", "个人链接", "medium", "缺少实证",
                "个人链接为空，错失了直接展示 GitHub 源码、技术博客或作品集的入口。",
                "你有公开的 GitHub 主页、个人技术博客或可演示的作品链接吗？",
                "有则尽量补充到「个人链接」，后续 AI 对话页也会优先用这些链接作为实证。",
            ))

    # 2. 工作经历
    if want("work"):
        for idx, e in enumerate(d["experiences"]):
            label = e["company"] or f"第 {idx + 1} 段工作经历"
            bullets = e["bullets"]
            if not bullets:
                out.append(_item(
                    "work", label, "high", "缺少量化",
                    "这段工作经历还没有填写具体要点，只有公司和职位无法体现个人贡献。",
                    "在这家公司里，你最拿得出手的 2–3 件具体产出分别是什么？",
                    "每段经历补充 2–4 条要点，按重要性排序，先写解决的问题和最终结果。",
                ))
                continue
            buzz = [w for b in bullets for w in BUZZWORDS if w in b]
            if buzz:
                uniq = list(dict.fromkeys(buzz))[:3]
                out.append(_item(
                    "work", label, "medium", "空话套话",
                    f"要点中出现较虚的修饰词（{'、'.join(uniq)}），面试官容易追问落地细节。",
                    "这些表述背后具体改了什么模块、解决了哪类故障或指标变化？",
                    "把空泛动词替换成具体的工程动作（如重构、拆分、压测、降级、缓存）和可观测结果。",
                ))
            no_num = sum(1 for b in bullets if not DIGIT_RE.search(b))
            if no_num == len(bullets):
                out.append(_item(
                    "work", label, "high", "缺少量化",
                    "这段经历的所有要点都没有数字或规模锚点，容易看起来像岗位职责清单。",
                    "你负责的系统日请求量、数据量、耗时变化、成本节省或团队规模大概是多少？",
                    "挑 1–2 条最核心的要点，补充改造前后的对比数字或服务规模，没有精确数字可写合理量级。",
                ))
            for b in bullets:
                if PCT_RE.search(b) and not BASELINE_HINT.search(b):
                    out.append(_item(
                        "work", label, "medium", "缺少基线",
                        f"要点「{b[:28]}…」出现了百分比，但没有说明改造前基线、分母或测试条件。",
                        "这个百分比是从多少变到多少、在什么流量或样本条件下测出来的？",
                        "在百分比旁边补上基线或条件（例如「P99 从 180ms 降到 60ms」），提高面试可辩护性。",
                    ))
                    break

    # 3. 项目经历
    if want("projects"):
        for idx, p in enumerate(d["projects"]):
            label = p["name"] or f"第 {idx + 1} 个项目"
            bullets = p["bullets"]
            joined = "\n".join(bullets)
            if not bullets:
                out.append(_item(
                    "projects", label, "high", "缺少量化",
                    "该项目尚未填写核心要点，无法展示你的工程判断和落地结果。",
                    "这个项目最初为了解决什么痛点？你做的最关键技术取舍是什么？",
                    "用 3–4 条要点讲清「痛点背景 → 技术选型与取舍 → 遇到的难点 → 量化结果」。",
                ))
                continue
            if not p["role"]:
                out.append(_item(
                    "projects", label, "medium", "归属不清",
                    "没有标明你在这个项目中的具体角色与分工边界。",
                    "这个项目一共几人？你个人独立负责哪几块，哪几块是协作完成？",
                    "在「角色」栏写清你的定位（如技术负责人 / 核心后端），避免与团队成果混淆。",
                ))
            if not URL_RE.search(joined):
                out.append(_item(
                    "projects", label, "medium", "缺少实证",
                    "该项目目前只有文字自述，没有附带外部可核验链接。",
                    "这个项目有脱敏开源仓库（GitHub）、关键 PR、在线 Demo、压测报告或公开分享链接吗？",
                    "如果有可公开材料，建议用 [名称](https://...) 补充在要点里；若为内部涉密项目则保持真实，不要编造。",
                ))
            if not DIGIT_RE.search(joined):
                out.append(_item(
                    "projects", label, "high", "缺少量化",
                    "项目要点里缺少任何量化指标（吞吐、延迟、成本、召回率、业务收益等）。",
                    "项目上线前后，哪项指标发生了最明确的变化？",
                    "至少为「结果」补充 1–2 个可验证的量化指标，并注明对比基准。",
                ))

    # 4. 技能与教育
    if want("skills"):
        if d["skills"]:
            total_tokens = sum(len(re.split(r"[、,，/／；;]+", s["value"])) for s in d["skills"])
            if total_tokens > 28:
                out.append(_item(
                    "skills", "专业技能", "low", "一致性",
                    f"技能栏罗列了约 {total_tokens} 项技术名词，过长的清单会稀释核心强项，也容易被面试官挑冷门项深挖。",
                    "哪些是你近 2 年真正在生产项目里主力用过的，哪些只是简单了解？",
                    "精简掉与目标岗位无关或只在教程里用过的名词，保留能和工作/项目经历互相印证的技术栈。",
                ))
        if not d["education"]:
            out.append(_item(
                "skills", "教育背景", "medium", "一致性",
                "还没有填写教育背景，多数招聘系统（ATS）和 HR 初筛会检查该字段。",
                "你的最高学历院校、专业与起止年份是什么？",
                "按时间倒序补全学校、专业、学历与时间即可。",
            ))

    return out[:10]


def _extract_json_array(text: str) -> list[dict]:
    s = (text or "").strip()
    m = re.search(r"\[[\s\S]*\]", s)
    if not m:
        return []
    try:
        parsed = json.loads(m.group(0))
    except json.JSONDecodeError:
        return []
    if not isinstance(parsed, list):
        return []
    valid_sec = {"basic", "work", "projects", "skills"}
    valid_pri = {"high", "medium", "low"}
    cleaned: list[dict] = []
    for raw in parsed[:10]:
        if not isinstance(raw, dict):
            continue
        issue = str(raw.get("issue") or "").strip()
        suggestion = str(raw.get("suggestion") or "").strip()
        if not issue or not suggestion:
            continue
        sec = str(raw.get("section") or "basic").strip().lower()
        pri = str(raw.get("priority") or "medium").strip().lower()
        cleaned.append({
            "section": sec if sec in valid_sec else "basic",
            "target": str(raw.get("target") or "简历内容").strip()[:40],
            "priority": pri if pri in valid_pri else "medium",
            "kind": str(raw.get("kind") or "优化建议").strip()[:16],
            "issue": issue[:220],
            "question": str(raw.get("question") or "").strip()[:180],
            "suggestion": suggestion[:240],
            "source": "ai",
        })
    return cleaned


async def ai_coach(llm: LLM, draft: dict, mode: str = "new", section: str = "all") -> dict:
    """调用 resume-optimizer Skill 进行 AI 深度诊断（只提建议，严禁代写）。"""
    d = resume.normalize(draft)
    rule_items = quick_lint(d, section if mode == "new" else "all")
    if not llm.available:
        return {"mode": mode, "section": section, "used_ai": False, "items": rule_items, "note": "AI 未配置，已返回实时规则诊断。"}

    md = resume.to_markdown(d)
    skill_text = _load_skill_text()
    if mode == "old":
        task = (
            "当前模式：【旧简历逐段优化（mode=old）】。\n"
            "请通读下面的简历内容，按分区（basic / work / projects / skills）逐段给出 5–8 条最关键的优化建议。\n"
            "严格遵守：只指出问题、提出 1 个事实追问、说明修改方向；绝对不要替用户写任何替代句子或优化后文案。"
        )
    else:
        sec_names = {"basic": "基本信息与个人总结", "work": "工作经历", "projects": "项目经历", "skills": "专业技能与教育背景", "all": "当前简历"}
        task = (
            f"当前模式：【新简历填写中主动辅导（mode=new，当前章节：{sec_names.get(section, section)}）】。\n"
            "请只针对当前章节的内容（可结合整份简历看一致性），给出 2–4 条最有价值的即时改进建议。\n"
            "严格遵守：只指出问题、提出 1 个事实追问、说明修改方向；绝对不要替用户代写句子。"
        )

    messages = [
        {"role": "system", "content": skill_text or "你是技术简历优化教练，只提供诊断、追问与修改方向，严禁代写简历正文。"},
        {
            "role": "user",
            "content": (
                f"{task}\n\n## 当前简历内容\n\n{md}\n\n"
                '请严格输出一个 JSON 对象，格式为 {"items": [{"section":"basic|work|projects|skills","target":"...","priority":"high|medium|low","kind":"...","issue":"...","question":"...","suggestion":"..."}]}，不要输出多余文字。'
            ),
        },
    ]
    try:
        res = await llm.complete_json(messages, temperature=0.25)
        raw_items = res.get("items") if isinstance(res, dict) else []
        ai_items = _extract_json_array(json.dumps(raw_items, ensure_ascii=False))
    except LLMError as exc:
        return {"mode": mode, "section": section, "used_ai": False, "items": rule_items, "note": f"AI 诊断暂不可用（{exc.message}），已展示规则建议。"}

    return {
        "mode": mode,
        "section": section,
        "used_ai": True,
        "items": ai_items or rule_items,
        "rule_count": len(rule_items),
        "note": "基于 resume-optimizer Skill 生成：仅提供诊断、追问与修改方向，不代写正文。",
    }
