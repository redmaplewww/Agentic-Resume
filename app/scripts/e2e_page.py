"""对话页交互实测：停止、清空、角标跳转、刷新恢复、手机端提示。

用法：py -3.12 scripts/e2e_page.py [--base http://127.0.0.1:8790]
"""

import argparse
import asyncio
import sys
from pathlib import Path

from playwright.async_api import async_playwright

OUT = Path(__file__).resolve().parent.parent / "shots"


async def wait_answer(page, timeout=120_000):
    await page.wait_for_function(
        """() => {
            const msgs = [...document.querySelectorAll('.msg.agent:not([data-id="0"])')];
            const last = msgs[msgs.length - 1];
            return last && !last.querySelector('.caret') && !last.querySelector('.working') && last.querySelector('.rich');
        }""",
        timeout=timeout,
    )
    await page.wait_for_timeout(500)


async def run(base: str) -> int:
    failed, errors = [], []

    def check(ok, label):
        print(("  ✓ " if ok else "  ✗ ") + label)
        if not ok:
            failed.append(label)

    async with async_playwright() as p:
        browser = await p.chromium.launch()
        ctx = await browser.new_context(viewport={"width": 1366, "height": 860}, locale="zh-CN")
        page = await ctx.new_page()
        page.on("pageerror", lambda e: errors.append(str(e)))
        await page.goto(f"{base}/a/lin-yizhou", wait_until="networkidle")
        await page.evaluate("localStorage.clear()")
        await page.reload(wait_until="networkidle")
        await page.wait_for_selector(".hero-name")

        # 停止
        await page.click(".chip:nth-child(4)")
        await page.wait_for_timeout(2500)
        await page.click(".send")
        await page.wait_for_timeout(800)
        stopped = await page.evaluate("""() => { const m = [...document.querySelectorAll('.msg.agent')].pop(); return !m.querySelector('.caret') && !m.querySelector('.working'); }""")
        check(stopped, "点停止后回答立刻停下")
        await page.screenshot(path=OUT / "19-stopped.png")

        # 清空
        await page.click(".icon-btn[title='清空对话']")
        await page.wait_for_timeout(400)
        check(await page.locator(".hero").count() == 1 and await page.locator(".msg").count() == 0, "清空后回到名片首屏")

        # 回答 + 角标跳转
        await page.click(".chip:nth-child(1)")
        await wait_answer(page)
        await page.locator(".msg.agent sup.cite").last.click()
        await page.wait_for_timeout(500)
        active = await page.locator(".source.is-active").count()
        shown = await page.locator(".sources:not([hidden])").count()
        check(shown == 1 and active == 1, "点正文角标会展开依据并高亮对应那一条")
        nums_text = await page.evaluate("""() => [...document.querySelectorAll('.msg.agent sup.cite:not(.cite-pending)')].map(e => e.textContent)""")
        nums_src = await page.evaluate("""() => [...document.querySelectorAll('.source .source-n')].map(e => e.textContent)""")
        check(nums_text and all(n in nums_src for n in nums_text), f"正文角标编号都能在依据里找到（正文 {nums_text}，依据 {nums_src}）")
        await page.screenshot(path=OUT / "20-cite-jump.png")
        count = await page.locator(".msg").count()

        # 刷新恢复
        await page.reload(wait_until="networkidle")
        await page.wait_for_timeout(600)
        check(await page.locator(".msg").count() == count, "刷新后对话还在")
        keys = await page.evaluate("""() => { const t = document.querySelector('.composer textarea'); return t && t.tagName; }""")
        check(keys == "TEXTAREA", "刷新后可以继续提问")

        # 手机端
        m = await browser.new_context(viewport={"width": 390, "height": 844}, device_scale_factor=2, is_mobile=True, has_touch=True, locale="zh-CN")
        mp = await m.new_page()
        mp.on("pageerror", lambda e: errors.append(str(e)))
        await mp.goto(f"{base}/a/lin-yizhou", wait_until="networkidle")
        await mp.wait_for_selector(".hero-name")
        check(await mp.locator(".hint-lead").is_visible(), "手机端保留了「留下联系方式」入口")
        await mp.click(".hint-lead")
        await mp.wait_for_timeout(500)
        check(await mp.locator(".lead").count() == 1, "手机端点开后出现联系方式卡片")
        await mp.screenshot(path=OUT / "21-mobile-lead.png")

        # 平板宽度
        t = await browser.new_context(viewport={"width": 820, "height": 1100}, locale="zh-CN")
        tp = await t.new_page()
        await tp.goto(f"{base}/a/lin-yizhou", wait_until="networkidle")
        await tp.wait_for_selector(".hero-name")
        await tp.screenshot(path=OUT / "22-hero-tablet.png")
        await browser.close()

    if errors:
        print("页面报错：", errors)
        failed.append("页面报错")
    print("\n结果：", "全部通过" if not failed else f"{len(failed)} 项失败：{failed}")
    return 0 if not failed else 1


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="http://127.0.0.1:8790")
    args = ap.parse_args()
    sys.exit(asyncio.run(run(args.base)))
