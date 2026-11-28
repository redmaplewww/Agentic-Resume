"""履问 · 简历工作台端到端：真实 API + 浏览器。

覆盖合并后的两条路径：
A. 从零逐段填写：欢迎页看模板 → 基本信息 → 经历 → 项目 → 技能 → 校对（7/7）
B. 上传旧简历：欢迎页上传 DOCX → 真实 API 识别 → 校对 → PDF → 发布 → 分享页
C. 逐段材料：在工作经历里粘一段新材料，只让 AI 整理这一段
D. 移动端 390px：无横向溢出

产物：shots/merge-e2e-*.png、shots/周明-简历.pdf
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

import fitz
import httpx
from playwright.sync_api import expect, sync_playwright

BASE = "http://127.0.0.1:8790"
SHOTS = Path("shots")
DOCX = SHOTS / "build-test-resume.docx"
EMPTY = {
    "basic": {k: "" for k in ("name", "title", "city", "years", "phone", "email", "links")},
    "objective": {k: "" for k in ("roles", "city", "availability", "salary")},
    "summary": "", "experiences": [], "projects": [], "skills": [], "education": [],
    "extras": [], "suggested_questions": [], "materials": [],
}
SECTION_MATERIAL = """杭州星野网络科技有限公司 2021.01 - 2023.02 后端工程师
- 主导会员积分系统重构，接口平均延迟从 380ms 降到 90ms，支撑日活 120 万。
- 设计异步对账任务，每天处理 200 万笔流水，差错率从 0.3% 降到 0.01%。"""


def main() -> int:
    SHOTS.mkdir(exist_ok=True)
    if not DOCX.exists():
        print("缺少测试 DOCX，先跑 scripts/probe_build_extract.py")
        return 1
    checks: list[tuple[str, bool, str]] = []
    agent_id = ""

    def check(name: str, ok: bool, detail: str = "") -> None:
        checks.append((name, ok, detail))
        print(("  ✓ " if ok else "  ✗ ") + name + (f" — {detail}" if detail else ""))

    def reset() -> None:
        httpx.put(f"{BASE}/api/build/draft", json={"draft": EMPTY}, timeout=30).raise_for_status()

    reset()

    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page(viewport={"width": 1440, "height": 940}, device_scale_factor=2, accept_downloads=True)
        errors: list[str] = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)

        # ---------------------------------------------------------- A. 欢迎页
        page.goto(f"{BASE}/studio", wait_until="networkidle")
        expect(page.locator(".bw-welcome .bw-h2")).to_have_text("先看看这份简历模板", timeout=20000)
        expect(page.locator(".bw-sheet .r-name")).to_have_text("陈晓")
        expect(page.locator(".bw-sample-pill")).to_be_visible()
        expect(page.locator(".bw-rail")).to_be_hidden()
        expect(page.locator(".bw-choice-card")).to_have_count(2)
        page.screenshot(path=str(SHOTS / "merge-e2e-01-welcome.png"))
        check("欢迎页先给模板：示例简历 + 两条入口", True)

        # ---------------------------------------------------------- B. 逐段填写
        page.get_by_role("button", name=re.compile("从头填写")).click()
        expect(page.locator(".bw-step .bw-h2")).to_have_text("先告诉我你是谁，想投什么岗位", timeout=10000)
        expect(page.locator(".bw-rail-list li")).to_have_count(5)
        check("从头填写：进入第 1 步，左侧出现 5 步导航", True)

        page.locator('input[data-field="name"]').fill("周明")
        page.locator('input[data-field="title"]').fill("后端技术负责人")
        page.locator('input[data-field="city"]').first.fill("杭州")
        page.locator('input[data-field="years"]').fill("6 年")
        page.locator('input[data-field="phone"]').fill("138 0000 0000")
        page.locator('input[data-field="email"]').fill("zhouming@example.com")
        page.locator('input[data-field="roles"]').fill("后端技术负责人 / 平台工程")
        page.get_by_placeholder(re.compile("3–4 句话")).fill(
            "6 年后端经验，带 5 人小组从零搭建订单中台，大促峰值每秒 1.2 万单；"
            "擅长把复杂状态机收敛成可维护的模型，正在找平台工程方向的机会。")
        expect(page.locator(".bw-sheet .r-name")).to_have_text("周明", timeout=5000)
        expect(page.locator(".bw-sample-pill")).to_be_hidden()
        page.wait_for_timeout(1300)
        saved = httpx.get(f"{BASE}/api/build/draft", timeout=30).json()["draft"]
        check("填写基本信息：预览切换到本人并自动保存", saved["basic"]["name"] == "周明", saved["basic"]["name"])
        page.screenshot(path=str(SHOTS / "merge-e2e-02-manual.png"))

        page.get_by_role("button", name=re.compile("下一步：工作经历")).click()
        expect(page.locator(".bw-step .bw-h2")).to_have_text("你做过哪些工作？")
        expect(page.locator(".bw-empty")).to_be_visible()
        page.get_by_role("button", name=re.compile("添加第一段经历")).click()
        entry = page.locator(".bw-entry").first
        entry.locator("input").nth(0).fill("2023.03 – 至今")
        entry.locator("input").nth(1).fill("云帆科技")
        entry.locator("input").nth(2).fill("后端技术负责人 · 订单平台组")
        entry.locator("textarea").fill(
            "带 5 人小组从零搭建订单中台，大促峰值每秒 1.2 万单。\n"
            "把订单状态机从 12 个收敛到 7 个，线上问题下降 60%。")
        expect(page.locator(".bw-sheet")).to_contain_text("云帆科技")
        check("第 2 步：空状态引导添加经历，预览同步", True)

        page.get_by_role("button", name=re.compile("下一步：项目经历")).click()
        expect(page.locator(".bw-step .bw-h2")).to_have_text("挑一个最能代表你的项目")
        page.get_by_role("button", name=re.compile("添加第一个项目")).click()
        proj = page.locator(".bw-entry").first
        proj.locator("input").nth(0).fill("订单中台")
        proj.locator("input").nth(1).fill("2022.06 – 2024.12")
        proj.locator("input").nth(2).fill("负责人")
        proj.locator("textarea").fill(
            "背景：三条业务线各自维护订单表，财务对账要两天。\n"
            "方案：统一订单模型与事件总线，灰度迁移 12 个下游。\n"
            "结果：对账缩短到 2 小时，大促零资损。")
        expect(page.locator(".bw-sheet")).to_contain_text("订单中台")
        check("第 3 步：项目按背景/方案/结果引导", True)

        page.get_by_role("button", name=re.compile("下一步：技能与教育")).click()
        expect(page.locator(".bw-step .bw-h2")).to_have_text("最后补上技能和学校")
        for _ in range(3):
            page.get_by_role("button", name=re.compile("添加一类技能")).click()
        skills = page.locator(".bw-skill")
        for i, (label, value) in enumerate([
            ("编程语言", "Go、Python、Java"),
            ("存储与中间件", "MySQL、Redis、Kafka"),
            ("工程能力", "高并发、稳定性建设、团队管理"),
        ]):
            skills.nth(i).locator("input").nth(0).fill(label)
            skills.nth(i).locator("input").nth(1).fill(value)
        page.get_by_role("button", name=re.compile("添加一段教育")).click()
        edu = page.locator(".bw-entry").first
        edu.locator("input").nth(0).fill("2014.09 – 2018.06")
        edu.locator("input").nth(1).fill("南京理工大学")
        edu.locator("input").nth(2).fill("计算机科学与技术")
        edu.locator("input").nth(3).fill("本科")
        expect(page.locator(".bw-sheet")).to_contain_text("南京理工大学")
        check("第 4 步：技能分类 + 教育背景", True)

        page.get_by_role("button", name=re.compile("下一步：校对发布")).click()
        expect(page.locator(".bw-step .bw-h2")).to_have_text("检查一遍，然后变成对话页")
        expect(page.locator(".bw-check-row.is-ok")).to_have_count(7, timeout=10000)
        expect(page.locator(".bw-review-row")).to_have_count(7)
        page.screenshot(path=str(SHOTS / "merge-e2e-03-manual-review.png"), full_page=False)
        check("逐段填完：完整度 7/7，校对清单 7 行", True)

        # ---------------------------------------------------------- C. 旧简历导入
        reset()
        page.reload(wait_until="networkidle")
        expect(page.locator(".bw-welcome .bw-h2")).to_be_visible(timeout=15000)
        page.get_by_role("button", name=re.compile("上传旧简历")).click()
        expect(page.locator(".bw-import")).to_be_visible(timeout=10000)
        page.screenshot(path=str(SHOTS / "merge-e2e-04-import.png"))
        page.locator(".bw-import input[type=file]").set_input_files(str(DOCX))
        expect(page.locator(".bw-mat-name")).to_contain_text("build-test-resume", timeout=30000)
        expect(page.locator(".bw-mat-meta")).to_contain_text("字")
        check("欢迎页上传 DOCX：文件名与字数显示", True)

        page.get_by_role("button", name=re.compile("开始识别")).click()
        expect(page.locator(".bw-busy")).to_be_visible(timeout=15000)
        check("真实 API 识别中：显示进度", True)
        expect(page.locator('input[data-field="name"]')).to_have_value("周明", timeout=180000)
        expect(page.locator(".bw-sheet .r-name")).to_have_text("周明")
        expect(page.locator(".bw-sheet")).to_contain_text("订单中台")
        expect(page.locator(".bw-sheet")).to_contain_text("南京理工大学")
        check("识别完成：进入第 1 步，A4 预览同步", True)

        organs = page.locator(".bw-sheet .r-org").all_inner_texts()
        dup = [t for t in organs if re.search(r"[（(]\s*\d{4}", t)]
        check("项目名不再重复日期列", not dup, "; ".join(dup) or f"{len(organs)} 个标题")

        # ---------------------------------------------------------- D. 校对 / PDF
        page.locator(".bw-rail-list li").nth(4).click()
        expect(page.locator(".bw-step .bw-h2")).to_have_text("检查一遍，然后变成对话页")
        expect(page.locator(".bw-check-row.is-ok")).to_have_count(7, timeout=10000)
        page.screenshot(path=str(SHOTS / "merge-e2e-06-review.png"), full_page=False)
        check("识别后完整度 7/7", True)

        with page.expect_download(timeout=180000) as dl:
            page.get_by_role("button", name=re.compile("下载 PDF")).click()
        pdf_path = SHOTS / "周明-简历.pdf"
        dl.value.save_as(str(pdf_path))
        doc = fitz.open(pdf_path)
        text = "\n".join(p.get_text() for p in doc)
        check("PDF 下载成功", pdf_path.exists() and pdf_path.stat().st_size > 10000, f"{pdf_path.stat().st_size} 字节")
        check("PDF 为单页 A4", len(doc) == 1, f"{len(doc)} 页")
        check("PDF 文字可提取（ATS 友好）", all(k in text for k in ("周明", "订单中台", "南京理工大学", "1.2 万单")))
        doc[0].get_pixmap(dpi=150).save(str(SHOTS / "merge-e2e-pdf-page1.png"))

        # ---------------------------------------------------------- F. 发布 / 分享
        page.get_by_role("button", name=re.compile("生成对话页")).click()
        expect(page.locator(".bw-ok")).to_be_visible(timeout=30000)
        link = page.locator(".bw-ok a").first.get_attribute("href") or ""
        m = re.search(r"/studio/(cand-[0-9a-f]+)", link)
        agent_id = m.group(1) if m else ""
        check("发布成对话页：写入知识库", bool(agent_id), link)
        page.screenshot(path=str(SHOTS / "merge-e2e-07-published.png"))

        if agent_id:
            payload = httpx.get(f"{BASE}/api/studio/agents/{agent_id}", timeout=30).json()
            docs = [s["filename"] for s in payload.get("sources", [])]
            check("知识库生成简历与项目文档",
                  any(n.startswith("01-简历") for n in docs) and any(n.startswith("02-项目-") for n in docs),
                  ", ".join(docs))
            check("名片字段来自简历", payload["card"]["name"] == "周明" and bool(payload["card"]["highlights"]))

            page.goto(f"{BASE}{link}", wait_until="networkidle")
            expect(page.locator(".studio")).to_be_visible(timeout=15000)
            expect(page.locator('.tab[data-tab="share"]')).to_have_class(re.compile("is-active"))
            expect(page.locator(".studio")).to_contain_text("分享链接")
            page.screenshot(path=str(SHOTS / "merge-e2e-08-share.png"))
            check("发布后直达对话页的「回答与分享」", True)

            page.locator('.studio button[aria-label="关闭"]').click()
            expect(page.locator('.topbar button.text-btn:has-text("简历")')).to_be_visible(timeout=5000)
            check("对话页顶栏有返回简历工作台的入口", True)

        # ---------------------------------------------------------- E. 逐段材料
        page.goto(f"{BASE}/studio", wait_until="networkidle")
        expect(page.locator(".bw-rail")).to_be_visible(timeout=15000)
        n_exp = len(httpx.get(f"{BASE}/api/build/draft", timeout=30).json()["draft"]["experiences"])
        page.locator(".bw-rail-list li").nth(1).click()
        expect(page.locator(".bw-step .bw-h2")).to_have_text("你做过哪些工作？")
        page.locator("details.bw-import-mini summary").click()
        page.locator("details.bw-import-mini textarea").fill(SECTION_MATERIAL)
        page.get_by_role("button", name=re.compile("识别这一段")).click()
        expect(page.locator(".bw-entry")).to_have_count(n_exp + 1, timeout=180000)
        expect(page.locator(".bw-sheet")).to_contain_text("星野网络")
        page.screenshot(path=str(SHOTS / "merge-e2e-05-section.png"))
        check("逐段材料：只整理工作经历并追加一段", True, f"{n_exp} → {n_exp + 1}")

        # ---------------------------------------------------------- F. 移动端
        reset()
        mobile = browser.new_page(viewport={"width": 390, "height": 844}, device_scale_factor=2)
        merrors: list[str] = []
        mobile.on("pageerror", lambda e: merrors.append(str(e)))
        mobile.on("console", lambda m: merrors.append(m.text) if m.type == "error" else None)
        mobile.goto(f"{BASE}/studio", wait_until="networkidle")
        expect(mobile.locator(".bw-welcome .bw-h2")).to_be_visible(timeout=15000)
        expect(mobile.locator(".bw-peek")).to_be_visible()
        width_welcome = mobile.evaluate("document.documentElement.scrollWidth")
        mobile.get_by_role("button", name=re.compile("从头填写")).click()
        expect(mobile.locator(".bw-step .bw-h2")).to_have_text("先告诉我你是谁，想投什么岗位")
        width_step = mobile.evaluate("document.documentElement.scrollWidth")
        mobile.screenshot(path=str(SHOTS / "merge-e2e-09-mobile.png"))
        check("移动端 390px 无横向溢出", width_welcome <= 390 and width_step <= 390, f"欢迎 {width_welcome}px / 表单 {width_step}px")
        check("移动端无 JS 报错", not merrors, "; ".join(merrors[:3]))

        check("页面无 JS 报错", not errors, "; ".join(errors[:3]))
        browser.close()

    if agent_id:
        httpx.delete(f"{BASE}/api/studio/agents/{agent_id}", timeout=30)
        print(f"已清理测试候选人 {agent_id}")
    reset()
    print("已清空工坊草稿")

    failed = [c for c in checks if not c[1]]
    print(f"\n{len(checks) - len(failed)}/{len(checks)} 通过")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
