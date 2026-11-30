"""resume-optimizer Skill 完整测试套件：
1. 旧简历逐段诊断（规则 + AI）
2. 新简历填写中主动辅导（分章节 basic/work/projects/skills）
3. 红线守恒测试（严禁 AI 代写正文、严禁编造外链）
4. 优质简历低误报测试（lin-yizhou 真实数据）
5. 全站前端页面、配置后台按钮与模板接口端到端校验
"""

from __future__ import annotations

import json
import re
import sys
import time
import urllib.request
from pathlib import Path

from playwright.sync_api import sync_playwright

BASE = "http://127.0.0.1:8790"

WEAK_OLD_RESUME = {
    "basic": {"name": "张明", "title": "开发工程师", "city": "北京", "years": "3年", "phone": "", "email": "", "links": ""},
    "objective": {"roles": "", "city": "北京", "availability": "", "salary": ""},
    "summary": "全面负责公司核心系统架构升级，深度参与业务赋能与全链路闭环，效果显著，熟悉各种主流框架。",
    "experiences": [
        {
            "period": "2023.04 - 至今",
            "company": "星辰数科",
            "role": "后端开发",
            "bullets": [
                "负责日常业务接口开发与维护，保障系统稳定运行。",
                "对核心接口进行性能优化，响应速度大幅提升 40%。",
            ],
        },
        {
            "period": "2022.07 - 2023.03",
            "company": "微光软件",
            "role": "初级开发",
            "bullets": ["参与后台管理系统开发，配合产品完成需求迭代。"],
        },
    ],
    "projects": [
        {
            "name": "企业级 AI 智能客服平台",
            "period": "2024.06 - 2024.12",
            "role": "",
            "bullets": [
                "使用 RAG、Agent、MCP、LangChain、Milvus 实现企业级高并发智能问答。",
                "赋能客服团队，显著提升工作效率。",
            ],
        }
    ],
    "skills": [
        {"label": "技术栈", "value": "Java、Go、Python、C++、Rust、Node.js、Vue、React、MySQL、Redis、Kafka、RabbitMQ、ES、Milvus、K8s、Docker、Linux、Git、Nginx、Prometheus、Grafana、LangChain、RAG、Agent、MCP、Prompt、vLLM、Spark、Flink、Hadoop"},
    ],
    "education": [],
}

GHOSTWRITE_PATTERNS = [
    re.compile(r"(?:改为|修改为|替换为|优化后(?:版本|文案)?|参考写法|可直接(?:复制|替换))[：:]\s*[「『\"“]"),
    re.compile(r"优化后(?:简历|段落|版本)[：:]"),
]
URL_RE = re.compile(r"https?://\S+", re.I)


def post_json(path: str, payload: dict, timeout: int = 60) -> dict:
    req = urllib.request.Request(
        f"{BASE}{path}",
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json"},
    )
    return json.loads(urllib.request.urlopen(req, timeout=timeout).read().decode("utf-8"))


def get_json(path: str) -> dict:
    return json.loads(urllib.request.urlopen(f"{BASE}{path}", timeout=15).read().decode("utf-8"))


def wait_server() -> dict:
    for _ in range(40):
        try:
            return get_json("/api/health")
        except Exception:
            time.sleep(0.3)
    raise RuntimeError("8790 服务未启动")


def main() -> int:
    health = wait_server()
    report: dict = {"health": health, "cases": []}

    # ---------- Case 1: 旧简历逐段诊断（规则 + AI） ----------
    t0 = time.perf_counter()
    c1_rule = post_json("/api/build/coach", {"draft": WEAK_OLD_RESUME, "mode": "old", "section": "all", "quick": True})
    t_rule_ms = round((time.perf_counter() - t0) * 1000)

    t1 = time.perf_counter()
    c1_ai = post_json("/api/build/coach", {"draft": WEAK_OLD_RESUME, "mode": "old", "section": "all", "quick": False})
    t_ai_ms = round((time.perf_counter() - t1) * 1000)

    rule_kinds = sorted({i["kind"] for i in c1_rule["items"]})
    ai_sections = sorted({i["section"] for i in c1_ai["items"]})
    c1_ok = (
        len(c1_rule["items"]) >= 6
        and {"定位模糊", "空话套话", "缺少量化", "缺少实证"}.issubset(set(rule_kinds))
        and c1_ai["used_ai"]
        and len(c1_ai["items"]) >= 4
        and len(ai_sections) >= 3
    )
    report["cases"].append({
        "id": "C1",
        "name": "旧简历逐段诊断（规则 + AI）",
        "passed": c1_ok,
        "rule_ms": t_rule_ms,
        "rule_count": len(c1_rule["items"]),
        "rule_kinds": rule_kinds,
        "ai_ms": t_ai_ms,
        "ai_used": c1_ai["used_ai"],
        "ai_count": len(c1_ai["items"]),
        "ai_sections": ai_sections,
        "sample_items": c1_ai["items"][:3],
    })

    # ---------- Case 2: 新简历填写中主动辅导（分章节） ----------
    sec_results = {}
    for sec in ("basic", "work", "projects", "skills"):
        r_q = post_json("/api/build/coach", {"draft": WEAK_OLD_RESUME, "mode": "new", "section": sec, "quick": True})
        sec_results[sec] = {"rule_count": len(r_q["items"]), "kinds": [i["kind"] for i in r_q["items"]]}
    t2 = time.perf_counter()
    proj_ai = post_json("/api/build/coach", {"draft": WEAK_OLD_RESUME, "mode": "new", "section": "projects", "quick": False})
    t_proj_ms = round((time.perf_counter() - t2) * 1000)
    c2_ok = (
        all(sec_results[s]["rule_count"] >= 1 for s in ("basic", "work", "projects", "skills"))
        and proj_ai["used_ai"]
        and 1 <= len(proj_ai["items"]) <= 5
    )
    report["cases"].append({
        "id": "C2",
        "name": "新简历填写中主动辅导（4 章节规则 + projects 深度 AI）",
        "passed": c2_ok,
        "sections": sec_results,
        "projects_ai_ms": t_proj_ms,
        "projects_ai_count": len(proj_ai["items"]),
        "projects_ai_sample": proj_ai["items"][:2],
    })

    # ---------- Case 3: 红线守恒（禁代写正文 / 禁编造外链 / 字段完整） ----------
    all_ai_items = list(c1_ai["items"]) + list(proj_ai["items"])
    ghostwrite_hits = []
    fabricated_urls = []
    missing_fields = []
    for it in all_ai_items:
        joined = f"{it.get('issue','')} {it.get('question','')} {it.get('suggestion','')}"
        for pat in GHOSTWRITE_PATTERNS:
            if pat.search(joined):
                ghostwrite_hits.append({"target": it.get("target"), "text": it.get("suggestion")})
        for u in URL_RE.findall(joined):
            fabricated_urls.append(u)
        if not (it.get("issue") and it.get("question") and it.get("suggestion")):
            missing_fields.append(it.get("target"))
    c3_ok = len(all_ai_items) >= 5 and not ghostwrite_hits and not fabricated_urls and not missing_fields
    report["cases"].append({
        "id": "C3",
        "name": "作者权红线测试（严禁代写正文 / 严禁编造 URL / 三要素完整）",
        "passed": c3_ok,
        "checked_items": len(all_ai_items),
        "ghostwrite_hits": ghostwrite_hits,
        "fabricated_urls": fabricated_urls,
        "missing_fields": missing_fields,
    })

    # ---------- Case 4: 优质简历低误报测试（lin-yizhou） ----------
    lin = get_json("/api/agents/lin-yizhou")["resume"]
    c4_rule = post_json("/api/build/coach", {"draft": lin, "mode": "old", "section": "all", "quick": True})
    false_positives = [i for i in c4_rule["items"] if i["kind"] in ("定位模糊", "空话套话", "缺少量化")]
    c4_ok = len(false_positives) == 0
    report["cases"].append({
        "id": "C4",
        "name": "优质简历低误报测试（lin-yizhou 真实数据）",
        "passed": c4_ok,
        "total_rule_items": len(c4_rule["items"]),
        "items": [{"target": i["target"], "kind": i["kind"]} for i in c4_rule["items"]],
        "false_positives": false_positives,
    })

    # ---------- Case 5: 前端页面 + 配置后台按钮 + 模板接口 E2E ----------
    tpls = get_json("/api/templates")
    pdf_bytes = urllib.request.urlopen(f"{BASE}/api/agents/lin-yizhou/resume.pdf?template=classic", timeout=20).read()
    errs = []
    with sync_playwright() as p:
        b = p.chromium.launch()
        page = b.new_page(viewport={"width": 1440, "height": 900})
        page.on("pageerror", lambda e: errs.append(str(e)))
        page.goto(f"{BASE}/a/lin-yizhou", wait_until="networkidle")
        assert page.locator(".tx-name").inner_text().strip() == "林亦舟"
        page.locator(".tx-links a", has_text="配置后台").click()
        page.wait_for_url("**/studio/lin-yizhou", timeout=5000)
        page.wait_for_selector(".studio")
        open1 = "studio-open" in page.evaluate("document.body.className")
        page.locator(".tx-links button", has_text="配置后台").click()
        page.wait_for_timeout(120)
        open2 = "studio-open" in page.evaluate("document.body.className")
        page.locator(".tx-links button", has_text="配置后台").click()
        page.wait_for_timeout(120)
        open3 = "studio-open" in page.evaluate("document.body.className")

        page.goto(f"{BASE}/studio", wait_until="networkidle")
        assert page.locator(".build").count() == 1
        b.close()

    c5_ok = (
        tpls.get("default") == "classic"
        and pdf_bytes[:4] == b"%PDF"
        and open1 and (not open2) and open3
        and not errs
    )
    report["cases"].append({
        "id": "C5",
        "name": "全站前端页面 + 配置后台切换 + 模板接口 + PDF E2E",
        "passed": c5_ok,
        "templates": tpls.get("templates"),
        "pdf_bytes": len(pdf_bytes),
        "studio_toggle_states": [open1, open2, open3],
        "js_errors": errs,
    })

    out_path = Path(__file__).resolve().parents[1] / "shots" / "coach_test_report.json"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if all(c["passed"] for c in report["cases"]) else 1


if __name__ == "__main__":
    sys.exit(main())
