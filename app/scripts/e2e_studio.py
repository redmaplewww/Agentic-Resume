"""主人模式全流程实测（真实 API）：新建候选人 → 上传 DOCX → AI 整理 → 保存 → 对话验证 → 发布/暂停 → 删除。

用法：py -3.12 scripts/e2e_studio.py [--base http://127.0.0.1:8790]
"""

import argparse
import asyncio
import json
import sys
from pathlib import Path

from docx import Document
from playwright.async_api import async_playwright

OUT = Path(__file__).resolve().parent.parent / "shots"
RESUME = """周晓岚
产品经理，4 年经验，北京
邮箱 zhou.xiaolan@example.com

工作经历
2022.03 – 至今 星野教育 高级产品经理
- 负责 K12 学习 App 的课程模块，DAU 120 万
- 主导 AI 批改功能从 0 到 1，批改效率提升 3 倍
- 带 2 名产品经理，负责需求评审和上线
2020.07 – 2022.02 知行科技 产品经理
- 负责商家后台，接入商家 8000 家
- 把商家入驻流程从 7 步压缩到 3 步，转化率提升 25%

教育背景
2016.09 – 2020.06 北京邮电大学 信息系统与信息管理 本科
"""


def make_docx(path: Path) -> Path:
    doc = Document()
    doc.add_heading("周晓岚 · 简历", 1)
    for block in RESUME.strip().split("\n\n"):
        lines = block.split("\n")
        if lines[0] in ("工作经历", "教育背景"):
            doc.add_heading(lines[0], 2)
            doc.add_paragraph("\n".join(lines[1:]))
        else:
            doc.add_paragraph(block)
    doc.save(str(path))
    return path


async def wait_answer(page, timeout=120_000):
    await page.wait_for_function(
        """() => {
            const msgs = [...document.querySelectorAll('.msg.agent:not([data-id="0"])')];
            const last = msgs[msgs.length - 1];
            return last && !last.querySelector('.caret') && !last.querySelector('.working') && last.querySelector('.rich');
        }""",
        timeout=timeout,
    )
    await page.wait_for_timeout(600)


async def run(base: str) -> int:
    OUT.mkdir(exist_ok=True)
    docx = make_docx(OUT / "_test-resume.docx")
    errors, failed = [], []

    def check(ok, label):
        print(("  ✓ " if ok else "  ✗ ") + label)
        if not ok:
            failed.append(label)

    async with async_playwright() as p:
        browser = await p.chromium.launch()
        req = await browser.new_context()
        http = req.request

        r = await http.post(f"{base}/api/studio/agents/create", data=json.dumps({"name": "周晓岚"}), headers={"Content-Type": "application/json"})
        agent_id = (await r.json())["id"]
        print(f"新建候选人 {agent_id}")
        try:
            ctx = await browser.new_context(viewport={"width": 1440, "height": 900}, locale="zh-CN")
            page = await ctx.new_page()
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
            page.on("dialog", lambda d: asyncio.ensure_future(d.accept()))

            async def on_resp(r):
                if "/api/" in r.url and r.request.method != "GET" and r.status >= 400:
                    print(f"  ! {r.request.method} {r.url.replace(base, '')} -> {r.status} {(await r.text())[:200]}")
            page.on("response", on_resp)
            await page.goto(f"{base}/studio/{agent_id}", wait_until="networkidle")
            await page.wait_for_selector(".topbar")
            await page.click(".text-btn")
            await page.wait_for_selector(".studio .tabs")

            # 上传 DOCX
            async with page.expect_file_chooser() as fc:
                await page.click("text=上传文件")
            await (await fc.value).set_files(str(docx))
            await page.wait_for_selector(".doc-editor", timeout=30_000)
            text = await page.input_value(".doc-editor textarea")
            check("AI 批改" in text and "工作经历" in text, "上传 DOCX 后读出了简历文字")
            await page.click(".doc-editor >> text=完成")

            # AI 整理
            await page.click("text=用 AI 从简历整理名片")
            await page.wait_for_selector(".ai-result", timeout=120_000)
            await page.wait_for_timeout(400)
            await page.screenshot(path=OUT / "12-studio-ai-result.png")
            md = await page.input_value(".ai-result textarea")
            check("## 工作经历" in md and "周晓岚" in md, "AI 整理出了带标题的 Markdown 简历")
            await page.click("text=填入名片和简历")
            name = await page.input_value(".studio-body input.field")
            check(name == "周晓岚", f"名片姓名已填入（{name}）")

            # 保存
            await page.click(".studio-foot .btn-primary")
            await page.wait_for_selector('.toast:has-text("已保存")', timeout=30_000)
            sec = await page.inner_text(".sec-title >> nth=1")
            check("1 份资料" in sec, f"保存后资料统计更新（{sec.strip()}）")
            await page.screenshot(path=OUT / "13-studio-filled.png")

            # 在主人模式里提问
            await page.fill(".composer textarea", "做过什么 AI 相关的项目？")
            await page.keyboard.press("Enter")
            await wait_answer(page)
            body = await page.inner_text(".msg.agent >> nth=-1")
            check("批改" in body and "[1]" not in body, "新候选人的对话能答出 AI 批改项目，引用已转成角标")
            cites = await page.locator(".msg.agent >> nth=-1 >> sup.cite").count()
            check(cites >= 1, f"回答带 {cites} 个依据角标")
            await page.screenshot(path=OUT / "14-new-agent-chat.png")

            # 发布 → 访客页 → 暂停
            await page.click('.tab[data-tab="share"]')
            await page.click('.studio-body button:text-is("发布")')
            await page.wait_for_selector('.toast:has-text("已发布")', timeout=30_000)
            v = await ctx.new_page()
            await v.goto(f"{base}/a/{agent_id}", wait_until="networkidle")
            check(await v.locator(".hero-name").count() == 1, "发布后访客页面能打开")
            await v.locator(".chip").first.click()
            await wait_answer(v)
            await v.screenshot(path=OUT / "15-new-agent-visitor.png")
            # 留下联系方式
            await v.fill(".lead input[aria-label=联系方式]", "test-hr@example.com")
            await v.click(".lead .btn-primary")
            await v.wait_for_selector(".lead-done", timeout=15_000)
            check("已转达" in await v.inner_text(".lead-done"), "访客提交联系方式成功")
            await page.click('.studio-body button:text-is("暂停分享")')
            await page.wait_for_selector('.toast:has-text("已暂停")', timeout=30_000)
            await v.reload(wait_until="networkidle")
            check("已暂停" in await v.inner_text(".notice h1"), "暂停后访客看到「链接已暂停」")

            # 动态
            await page.click('.tab[data-tab="activity"]')
            await page.wait_for_selector("text=留下的联系方式", timeout=15_000)
            act = await page.inner_text(".studio-body")
            check("test-hr@example.com" in act, "动态里出现了访客的联系方式")
            check("没有计入" in act, "主人模式的测试提问没有计入 HR 提问")
            await page.screenshot(path=OUT / "16-studio-activity-new.png")

            # 示例候选人的动态状态
            await page.goto(f"{base}/studio/lin-yizhou", wait_until="networkidle")
            await page.wait_for_selector(".topbar")
            await page.click(".text-btn")
            await page.click('.tab[data-tab="activity"]')
            await page.wait_for_selector("text=HR 问过的问题", timeout=15_000)
            await page.wait_for_timeout(800)
            act = await page.inner_text(".studio-body")
            check("资料里没有" in act and "不在这里公开" in act, "示例候选人的动态里有「资料里没有」「不在这里公开」标签")
            await page.screenshot(path=OUT / "17-studio-activity-demo.png")
            await page.click('.tab[data-tab="profile"]')
            await page.wait_for_timeout(300)
            await page.screenshot(path=OUT / "18-studio-profile-fixed.png")
        finally:
            await http.delete(f"{base}/api/studio/agents/{agent_id}")
            print("已删除测试候选人")
            await browser.close()

    if errors:
        print("页面报错：")
        for e in errors:
            print("   ", e)
        failed.append("页面报错")
    print("\n结果：", "全部通过" if not failed else f"{len(failed)} 项失败：{failed}")
    return 0 if not failed else 1


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="http://127.0.0.1:8790")
    args = ap.parse_args()
    sys.exit(asyncio.run(run(args.base)))
